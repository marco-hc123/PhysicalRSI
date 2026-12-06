import math
from itertools import permutations
from collections import defaultdict
import numpy as np


ARMS = ('left', 'right')


def unit(q):
    q = np.asarray(q, dtype=float)
    return q / max(1e-12, np.linalg.norm(q))


BASE = {'left': unit([.613, -.3593, .6163, .3392]), 'right': unit([.3814, -.6197, .3785, .572])}


def matrix(q):
    w, x, y, z = unit(q)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)], [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)], [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def yaw(q, a):
    c, s = math.cos(a/2), math.sin(a/2)
    w, x, y, z = q
    t = unit([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    return t if t[0] >= 0 else -t


def xy(o):
    return np.asarray(o['p'][:2], dtype=float)


def d2(a, b):
    delta = np.asarray(a) - np.asarray(b)
    return float(delta @ delta)


def points(o):
    p = np.asarray(o.get('cloud', []), dtype=float).reshape(-1, 3)
    return p[np.isfinite(p).all(axis=1)]


def frame(b):
    rot = matrix(b['p'][3:7]) if len(b['p']) >= 7 else np.eye(3)
    axis = unit(rot[:2, 0])
    r = np.array([[axis[0], -axis[1]], [axis[1], axis[0]]])
    dim = np.asarray(b.get('d', []), dtype=float).ravel()[:2]
    if len(dim) != 2 or not np.all(dim > .03):
        c = points(b)
        if len(c) >= 8:
            local = (c[:, :2] - xy(b)) @ r
            dim = np.percentile(local, 99, axis=0) - np.percentile(local, 1, axis=0)
        else:
            dim = np.array([.18, .15])
    return r, np.maximum(dim*.5, .03)


def inside(o, b):
    r, half = frame(b)
    return bool(np.all(abs((xy(o)-xy(b)) @ r) < half-.012))


def track(scene, refs):
    visible = sorted([b for b in scene if b['category'] == 'basket'], key=lambda b: tuple(xy(b)))
    pairs = sorted((d2(xy(b), xy(r)), j, i) for j, b in enumerate(visible) for i, r in enumerate(refs))
    used = set()
    live = {}
    for cost, j, i in pairs:
        if cost > .085**2:
            break
        if j not in used and i not in live:
            used.add(j)
            refs[i] = live[i] = visible[j]
    for j, b in enumerate(visible):
        if j not in used:
            live[len(refs)] = b
            refs.append(b)
    return live


def assign(items, live, mapping):
    free = sorted(set(live)-set(mapping.values()))
    groups = defaultdict(list)
    for o in items:
        if o['category'] not in mapping:
            groups[o['category']].append(o)
    if not free or not groups:
        return
    cost = {}
    for c, group in groups.items():
        for i in free:
            b = live[i]
            ds = [d2(xy(o), xy(b)) for o in group]
            count = sum(inside(o, b) for o in group)
            cost[c, i] = (-count, sum(ds)+.25*max(ds))
    cats = sorted(groups, key=lambda c: (min(cost[c, i][0] for i in free), -len(groups[c]), c))[:len(free)]
    if len(free) <= 7:
        def score(perm):
            terms = [cost[c, i] for c, i in zip(cats, perm)]
            return (sum(v[0] for v in terms), sum(v[1] for v in terms))
        dest = min(permutations(free, len(cats)), key=score)
        mapping.update(zip(cats, dest))
    else:
        for c in cats:
            i = min(free, key=lambda k: cost[c, k])
            free.remove(i)
            mapping[c] = i


def grasp_geometry(o, table, trial):
    cloud = points(o)
    if not len(cloud):
        return None
    p = cloud[:, :2]
    origin = p.mean(axis=0)
    delta = p-origin
    val, vec = np.linalg.eigh(delta.T @ delta / max(1, len(p)-1))
    minor, major = vec[:, 0], vec[:, 1]
    uv = delta @ vec
    mid = np.mean(np.percentile(uv[:, 1], [2, 98]))
    band = abs(uv[:, 1]-mid) <= .015
    bounds_mid = np.percentile(p, [2, 98], axis=0).mean(axis=0)
    center = origin + mid*major + np.median(uv[band, 0])*minor if band.sum() >= 30 else bounds_mid
    if trial >= 1:
        center = center + .4*np.clip(np.median(p, axis=0)-center, -.015, .015)
    radius = np.linalg.norm(p-center, axis=1)
    local = cloud[radius <= .015, 2]
    if len(local) < 15:
        local = cloud[radius <= .025, 2]
    if len(local) < 15:
        z = np.clip(np.median(cloud[:, 2])-.025, table+.020, table+.070)
    else:
        top = float(np.percentile(local, 90))
        h = max(0., top-table)
        if h < .025:
            z = np.clip(table+.50*h, table+.012, max(table+.012, top-.006))
        else:
            z = np.clip(table+.55*h, table+.018, max(table+.018, top-.008))
    if trial:
        z = max(table+.011, z-.004)
    return np.r_[center, z], minor, val[1]/max(val[0], 1e-10)


def drops(arm, b, items, dz):
    center = xy(b)
    side = -1 if arm == 'left' else 1
    if abs(center[0]) < .1:
        offsets = [(.065*side, -.035, .99), (.065*side, -.055, .99), (.040*side, -.010, 1.005), (.020*side, -.035, 1.015)]
    else:
        offsets = [(-.015, -.015, 1.), (-.0175, -.035, 1.01), (.022, -.023, 1.005), (.010, .008, 1.020)]
    offsets += [(0., -.015, 1.035), (.04*side, -.03, 1.03)]
    r, half = frame(b)
    lim = np.maximum(.005, half-.027)
    occupants = [xy(o) for o in items if inside(o, b)]
    opts = []
    for k, (x, y, z) in enumerate(offsets):
        off = r @ np.clip(np.array([x, y]) @ r, -lim, lim)
        pos = center + off
        nearest = min((d2(pos, p) for p in occupants), default=1.)
        opts.append((max(0., .05-math.sqrt(nearest)) + k*.004, [float(pos[0]), float(pos[1]), z+dz]))
    return [p for _, p in sorted(opts, key=lambda t: t[0])]


def ik(robot, arm, p, q):
    return robot.check_ik(arm, p, q, kinematic=True, details=True)


def candidates(robot, arm, geom, dz):
    tcp, minor, elongation = geom
    q0 = BASE[arm]
    angles = [(1, 0.)]
    if elongation >= 1.4:
        axis = matrix(q0)[:2, 1]
        a = math.atan2(minor[1], minor[0])-math.atan2(axis[1], axis[0])
        angles = [(0, a), (0, a+math.pi)] + angles
    else:
        angles += [(2, math.pi/2), (2, -math.pi/2)]
    result = []
    for rank, a in angles:
        q = yaw(q0, a).tolist()
        low = tcp - .145*matrix(q)[:, 0]
        high = low.copy()
        high[2] = max(1.02+dz, low[2]+.08)
        sol = ik(robot, arm, low, q)
        if sol['ok'] and ik(robot, arm, high, q)['ok']:
            result.append((rank, sol['joint_cost'], low, high, q))
    return sorted(result, key=lambda v: v[:2])


def approach(robot, geom, b, items, dz, preferred):
    plans = []
    for arm in [preferred, 'right' if preferred == 'left' else 'left']:
        endq = BASE[arm].tolist()
        ds = drops(arm, b, items, dz)
        reachable = [d for d in ds if ik(robot, arm, d, endq)['ok']]
        for rank, cost, low, high, q in candidates(robot, arm, geom, dz):
            plans.append(((not bool(reachable), rank > 1, arm != preferred, rank, cost), arm, low, high, q, reachable or ds))
    for _, arm, low, high, q, ds in sorted(plans, key=lambda v: v[0]):
        if robot.move('approach', arm, high, q):
            return arm, low, high, q, ds
    return None


def transfer(robot, arm, ds, q, high):
    endq = BASE[arm].tolist()
    for dest in ds[:4]:
        if robot.move('transport', arm, dest, endq):
            robot.gripper(arm, 1)
            return True
    # An aligned grasp sometimes has a viable carry route without wrist reorientation.
    for dest in ds[:2]:
        elevated = [dest[0], dest[1], dest[2]+.025]
        if ik(robot, arm, elevated, q)['ok'] and robot.move('transport', arm, elevated, q):
            robot.gripper(arm, 1)
            return True
    return False


def restore(robot, arm, high, q):
    if robot.opening(arm) < .82:
        ok = robot.move('recover_above_source', arm, high, q)
        if not ok:
            raised = np.asarray(high) + [0., 0., .035]
            ok = robot.move('recover_above_source', arm, raised, q)
        if ok:
            robot.gripper(arm, 1)
        else:
            return False
    robot.retreat_home(arm)
    return True


def policy(robot, memory):
    refs, mapping, history = [], {}, []
    idle = 0
    fresh = False
    for turn in range(20):
        if robot.remaining_steps() <= 30:
            break
        obs = robot.observe_3d(reobserve=fresh)
        scene = obs.get('instances', [])
        live = track(scene, refs)
        items = [o for o in scene if o['category'] != 'basket']
        assign(items, live, mapping)
        options = []
        for o in items:
            c = o['category']
            i = mapping.get(c)
            if i not in live or inside(o, live[i]):
                continue
            p = xy(o)
            past = [h for h in history if h['cat'] == c and d2(h['xy'], p) < .033**2]
            if len(past) >= 3:
                continue
            options.append(((len(past), d2(p, xy(live[i]))), o, live[i], past))
        if not options:
            if idle >= 1:
                break
            idle += 1
            fresh = True
            continue
        idle = 0
        _, o, b, past = min(options, key=lambda t: t[0])
        table = float(obs.get('z_table', .765))
        if not .735 <= table <= .795:
            table = .765
        dz = table-.765
        preferred = 'left' if xy(o)[0]+xy(b)[0] < 0 else 'right'
        if past and past[-1]['bad_route'] and past[-1]['arm']:
            preferred = 'right' if past[-1]['arm'] == 'left' else 'left'
        fresh = True
        for rep in range(2 if not past else 1):
            record = {'cat': o['category'], 'xy': xy(o).copy(), 'arm': None, 'bad_route': False}
            history.append(record)
            geom = grasp_geometry(o, table, len(past)+rep)
            plan = None if geom is None else approach(robot, geom, b, items, dz, preferred)
            if plan is None:
                if rep:
                    robot.retreat_home(preferred)
                break
            arm, low, high, q, ds = plan
            record['arm'] = arm
            robot.gripper(arm, 1)
            if robot.move('contact', arm, low, q):
                robot.preclose_servo(arm, low, q, max_steps=8)
                robot.steady_close(arm)
                lifted = robot.move('lift', arm, low + [0., 0., .03], q, slow=True) and robot.move('lift', arm, high, q)
                if lifted and robot.opening(arm) < .012:
                    robot.gripper(arm, 1)
                    if not rep and not past and robot.remaining_steps() > 80:
                        preferred = arm
                        continue
                    robot.retreat_home(arm)
                    break
                if lifted:
                    if transfer(robot, arm, ds, q, high):
                        robot.retreat_home(arm)
                        break
                    record['bad_route'] = True
            else:
                record['bad_route'] = True
            if not restore(robot, arm, high, q):
                return 'program_complete'
            break
    for arm in ARMS:
        if robot.opening(arm) < .82:
            robot.gripper(arm, 1)
        st = robot.observe_3d()['state']
        if max(abs(np.asarray(st[arm+'_arm_joint_state'])-np.asarray(st['initial'][arm]))) > .08:
            robot.retreat_home(arm)
    return 'program_complete'
