import math
import numpy as np


def norm(v):
    return float(np.linalg.norm(v))


def rim(obj, table):
    p = np.asarray(obj['p'], dtype=float).reshape(-1)[:3]
    if p.size != 3 or not np.all(np.isfinite(p)):
        return None
    c = p[:2].copy()
    rad = float(obj.get('radius', 0.) or 0.)
    if not .025 < rad < .16:
        rad = .065
    z = float(p[2])
    cloud = np.asarray(obj.get('cloud', []), dtype=float).reshape(-1, 3)
    cloud = cloud[np.isfinite(cloud).all(axis=1)]
    if len(cloud) > 20:
        # Use the upper surface for a rim estimate. Angular binning prevents
        # the most densely sampled side from dominating the circle fit.
        cut = cloud[(cloud[:, 2] > table + .004) & (cloud[:, 2] < table + .29)]
        if len(cut) >= 20:
            cloud = cut
        z = float(np.percentile(cloud[:, 2], 96.5))
        xy = cloud[cloud[:, 2] >= np.percentile(cloud[:, 2], 56), :2]
        d = xy - c
        rr = np.linalg.norm(d, axis=1)
        bins = np.floor((np.arctan2(d[:, 1], d[:, 0]) + math.pi) * (24 / (2 * math.pi))).astype(int) % 24
        edge = []
        for k in range(24):
            ii = np.where(bins == k)[0]
            if len(ii):
                t = np.percentile(rr[ii], 90)
                edge.append(d[ii[np.argmin(abs(rr[ii] - t))]])
        if len(edge) >= 9:
            e = np.array(edge)
            sol = np.linalg.lstsq(np.column_stack((2 * e, np.ones(len(e)))), np.sum(e * e, axis=1), rcond=None)[0]
            dc = sol[:2]
            rfit = float(np.median(np.linalg.norm(e - dc, axis=1)))
            err = float(np.median(abs(np.linalg.norm(e - dc, axis=1) - rfit)))
            if norm(dc) < .028 and .026 < rfit < .15 and err < .009:
                c += dc * (.93 if len(edge) >= 16 else .68)
                rad = rfit
            elif len(rr) and .027 < np.percentile(rr, 92) < .15:
                rad = .5 * rad + .5 * float(np.percentile(rr, 92))
    return {'c': c, 'r': rad, 'z': z}


def look(robot, again=False):
    obs = robot.observe_3d(reobserve=again)
    table = float(obs.get('z_table', .765))
    items = obs.get('instances', [])
    named = [x for x in items if 'bowl' in (str(x.get('name', '')) + str(x.get('category', ''))).lower()]
    if len(named) >= 3 or (named and len(items) > 3):
        items = named
    out = []
    for x in items:
        m = rim(x, table)
        if m is not None:
            out.append(m)
    return out, table


def frame(arm, angle):
    q = np.array([.613, -.3593, .6163, .3392] if arm == 'left' else [.3814, -.6197, .3785, .572], dtype=float)
    w, x, y, z = q / norm(q)
    h = math.radians(angle) * .5
    a, b = math.cos(h), math.sin(h)
    w, x, y, z = a*w-b*z, a*x-b*y, a*y+b*x, a*z+b*w
    fwd = np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])
    jaw = np.array([2*(x*y-w*z), 1-2*(x*x+z*z)])
    return [w, x, y, z], fwd, jaw / norm(jaw)


def rz(v, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([c*v[0]-s*v[1], s*v[0]+c*v[1], v[2]])


def route(robot, arm, pos, quat, start):
    if start is None:
        return robot.check_ik(arm, pos, quat, details=True)
    return robot.check_ik(arm, pos, quat, start=start, details=True)


def delivery(robot, arm, angle, offset, dst, start, broad, preferred=None):
    turns = [0, -angle, 35, -35, 70, -70, 105, -105, 180]
    gaps = [(.036, .060), (.051, .037)]
    if broad:
        turns += [140, -140, 18, -18]
        gaps += [(.064, .022)]
    sequence = [] if preferred is None else [preferred]
    for gap, clear in gaps:
        for turn in turns:
            sequence.append((turn, gap, clear))
    seen = set()
    for turn, gap, clear in sequence:
        key = (turn % 360, gap, clear)
        if key in seen:
            continue
        seen.add(key)
        quat = frame(arm, angle + turn)[0]
        release = np.r_[dst['c'], dst['z'] + gap] + rz(offset, turn)
        high = release + [0., 0., clear]
        if not robot.check_ik(arm, release, quat, details=True, kinematic=True)['ok']:
            continue
        h = route(robot, arm, high, quat, start)
        if h['ok'] and robot.check_ik(arm, release, quat, start=h['end']):
            return (high, release, quat, (turn, gap, clear))
    return None


def plan(robot, src, dst, table, attempt, banned):
    side = 'left' if src['c'][0] < 0 else 'right'
    other = 'right' if side == 'left' else 'left'
    turns = [0, 32, -32, 62, -62, 90, -90, 150, -150, 180]
    if attempt % 3 == 1:
        turns = [-32, 32, 0, -58, 58, 90, -90, 180, -140, 140]
    elif attempt % 3 == 2:
        turns = [58, -58, 18, -18, 0, 95, -95, 180, 130, -130]
    depth = [.013, .019, .009][attempt % 3]
    z = max(table + .012, src['z'] - depth)
    top = np.r_[src['c'], src['z']]
    # Order favors near-neutral wrists but also tries the opposite rim (important
    # if the outward rim is beyond the edge of the arm's workspace).
    candidates = []
    for ai, arm in enumerate((side, other)):
        for ti, angle in enumerate(turns):
            q, forward, jaw = frame(arm, angle)
            out = -1 if arm == 'left' else 1
            s0 = 1 if jaw[0] * out >= 0 else -1
            for si, sign in enumerate((s0, -s0)):
                r = max(.02, src['r'] - [.0025, .005, .001][attempt % 3])
                wrist = np.r_[src['c'] + sign * r * jaw, z] - .145 * forward
                k = (arm, int(angle), int(sign))
                priority = ai * 4.1 + ti + si * 1.6 + (16 if k in banned else 0)
                candidates.append((priority, k, wrist, q))
    candidates.sort(key=lambda it: it[0])
    routed = 0
    for _, key, w, q in candidates:
        arm, angle, _ = key
        if not robot.check_ik(arm, w, q, details=True, kinematic=True)['ok']:
            continue
        for clearance in (.088, .061):
            h = w + [0., 0., clearance]
            hr = route(robot, arm, h, q, None)
            if not hr['ok'] or not robot.check_ik(arm, w, q, start=hr['end']):
                continue
            off = w - top
            goal = delivery(robot, arm, angle, off, dst, hr['end'], False)
            if goal is not None:
                return key, w, h, q, off, goal
            routed += 1
            break
        if routed >= 22:
            break
    return None


def settle(robot, arm, n):
    for i in range(n):
        robot.step_joint_delta(arm, [0.] * 6)


def put_back(robot, arm, w, h, q):
    # Prefer to put the object down at its pickup rather than transport it home.
    if robot.move('return_above_source', arm, h, q):
        robot.move('lower_at_source', arm, w + [0., 0., .010], q, slow=True)
        robot.gripper(arm, 1)
        robot.move('source_clear', arm, h, q)
    else:
        robot.gripper(arm, 1)
    robot.retreat_home(arm)


def transfer(robot, P, src, dst):
    key, w, h, q, off, goal = P
    arm, angle, _ = key
    robot.gripper(arm, 1)
    if not robot.move('above_rim', arm, h, q) or not robot.move('straddle_rim', arm, w, q, slow=True):
        robot.retreat_home(arm)
        return False
    robot.preclose_servo(arm, w, q, max_steps=4)
    robot.gripper(arm, 0)
    robot.steady_close(arm)
    if not robot.move('lift_upright', arm, h, q):
        put_back(robot, arm, w, h, q)
        return False
    # If the lifted rim is visible, use it to compensate for lateral motion
    # during closure. Never infer grasp failure just from a missing instance.
    obs, _ = look(robot, True)
    expect = h - off
    held = [b for b in obs if norm(b['c'] - expect[:2]) < .050 and abs(b['z'] - expect[2]) < .034 and b['z'] > src['z'] + .033]
    if held:
        b = min(held, key=lambda t: norm(t['c'] - expect[:2]) + abs(t['z'] - expect[2]))
        corr = np.r_[expect[:2] - b['c'], expect[2] - b['z']]
        off = off + np.clip(.85 * corr, [-.024, -.024, -.013], [.024, .024, .013])
    pref = goal[3]
    for k in range(3):
        result = delivery(robot, arm, angle, off, dst, None, True, pref)
        if result is None:
            break
        hover, rel, dq, used = result
        if robot.move('center_over_stack', arm, hover, dq) and robot.move('lower_for_nesting', arm, rel, dq, slow=True):
            settle(robot, arm, 2)
            robot.gripper(arm, 1)
            settle(robot, arm, 2)
            if not robot.move('clear_open_fingers', arm, hover, dq):
                robot.move('short_clear', arm, rel + [0., 0., .030], dq)
            robot.retreat_home(arm)
            return True
        pref = (used[0] + (40 if k == 0 else -80), .052, .040)
    put_back(robot, arm, w, h, q)
    return False


def policy(robot, memory):
    objs, table = look(robot)
    if len(objs) != 3:
        objs, table = look(robot, True)
    if len(objs) != 3:
        return 'three_bowls_not_resolved'
    base = min(objs, key=lambda b: abs(b['c'][0]) + .16 * sum(norm(b['c'] - o['c']) for o in objs))
    dst = dict(base)
    tasks = [{'src': b, 'n': 0, 'done': False, 'ban': set()} for b in objs if b is not base]
    confirmed = 0
    while robot.remaining_steps() >= 86:
        live = [t for t in tasks if not t['done'] and t['n'] < 4]
        if not live:
            break
        task = min(live, key=lambda t: (t['n'], norm(t['src']['c'] - dst['c'])))
        src = task['src']
        P = plan(robot, src, dst, table, task['n'], task['ban'])
        task['n'] += 1
        if P is None:
            continue
        task['ban'].add(P[0])
        delivered = transfer(robot, P, src, dst)
        obs, _ = look(robot, True)
        near = [b for b in obs if norm(b['c'] - dst['c']) < max(.041, dst['r'] * .7)]
        loose = [b for b in obs if all(b is not v for v in near)]
        left_at_source = [b for b in loose if norm(b['c'] - src['c']) < max(.087, src['r'] * 1.25)]
        if left_at_source:
            task['src'] = min(left_at_source, key=lambda b: norm(b['c'] - src['c']))
        elif delivered:
            task['done'] = True
            confirmed += 1
        if near:
            foot = min(near, key=lambda b: b['z'])
            dst['c'] = .30 * dst['c'] + .70 * foot['c']
            dst['z'] = max(base['z'] + confirmed * .010, min(base['z'] + .115, max(b['z'] for b in near)))
        else:
            dst['z'] = base['z'] + confirmed * .020
    return 'stack_sequence_complete' if all(t['done'] for t in tasks) else 'open_arm_sequence_finished'
