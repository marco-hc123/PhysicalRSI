import math
import numpy as np


ARMS = ('left', 'right')
Q0 = {'left': (.613, -.3593, .6163, .3392), 'right': (.3814, -.6197, .3785, .572)}
UP = np.array([0., 0., 1.])


def yaw(v, a):
    c, s = math.cos(a), math.sin(a)
    return np.array([c*v[0]-s*v[1], s*v[0]+c*v[1], v[2]])


def yaw_quat(q, a):
    c, s = math.cos(a/2), math.sin(a/2)
    w, x, y, z = q
    r = np.array([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    r /= np.linalg.norm(r)
    return (r if r[0] >= 0 else -r).tolist()


def column_x(q):
    w, x, y, z = q
    return np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])


def bowls(obs):
    items = obs.get('instances', [])
    named = [b for b in items if 'bowl' in (str(b.get('category', ''))+' '+str(b.get('name', ''))).lower()]
    if named:
        items = named
    result = []
    for b in items:
        p = np.asarray(b.get('p', []), dtype=float).reshape(-1)
        r = float(b.get('radius') or 0.)
        if p.size != 3 or not np.all(np.isfinite(p)) or not (.012 < r < .20):
            cloud = np.asarray(b.get('cloud', []), dtype=float)
            if cloud.ndim != 2 or cloud.shape[1] < 3:
                continue
            cloud = cloud[np.all(np.isfinite(cloud[:, :3]), axis=1), :3]
            if len(cloud) < 8:
                continue
            top = np.percentile(cloud[:, 2], 94)
            rim = cloud[cloud[:, 2] >= top-.012]
            if len(rim) < 8:
                rim = cloud
            lo, hi = np.percentile(rim[:, :2], [2, 98], axis=0)
            if p.size != 3 or not np.all(np.isfinite(p)):
                p = np.r_[(hi+lo)/2, top]
            if not (.012 < r < .20):
                r = float(np.clip(max(hi-lo)/2, .022, .13))
        result.append({'p': p.copy(), 'r': r})
    return result


def xy_dist(a, b):
    return float(np.linalg.norm(a[:2]-b[:2]))


def aligned(b, c):
    return xy_dist(b['p'], c['p']) < min(.024, .35*min(b['r'], c['r']))


def source_options(robot, b, offsets, lower):
    options = []
    for arm in ARMS:
        base = np.array(Q0[arm]); base /= np.linalg.norm(base)
        w, x, y, z = base
        jaw_yaw = math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z))
        for deg in offsets:
            az = (math.pi if arm == 'left' else 0.) + math.radians(deg)
            radial = np.array([math.cos(az), math.sin(az), 0.])
            tcp = b['p'] + radial*b['r'] - (.009+lower)*UP
            for flip in (0., math.pi):
                q = yaw_quat(base, az-jaw_yaw+flip)
                wrist = tcp-.145*column_x(q)
                kin = robot.check_ik(arm, wrist, q, details=True, kinematic=True)
                if not kin['ok']:
                    continue
                high = wrist.copy(); high[2] = max(1.02, wrist[2]+.08)
                options.append((kin['joint_cost'], arm, wrist, high, q))
    return sorted(options, key=lambda o: o[0])


def delivery(robot, arm, wrist, q, center, dst, start=None, angles=(0, 30, -30, 60, -60, 90, -90, 180)):
    kw = {} if start is None else {'start': start}
    for deg in angles:
        a = math.radians(deg)
        dq = yaw_quat(q, a)
        release = dst + yaw(wrist-center, a)
        if not robot.check_ik(arm, release, dq, details=True, kinematic=True, **kw)['ok']:
            continue
        for h in (.075, .045, .022):
            hover = release+h*UP
            path = robot.check_ik(arm, hover, dq, details=True, **kw)
            if path['ok'] and robot.check_ik(arm, release, dq, start=path['end']):
                return hover, release, dq
    return None


def plan(robot, b, dst, retry=False, wide=True):
    layers = ((35, -35), (0,), (80, -80, 180)) if retry else ((0,), (45, -45), (90, -90, 180))
    for offsets in layers if wide else layers[:2]:
        opts = source_options(robot, b, offsets, .002 if retry else 0.)
        candidates = []
        for cost, arm, wrist, high, q in opts:
            path = robot.check_ik(arm, high, q, details=True)
            if not path['ok']:
                continue
            down = robot.check_ik(arm, wrist, q, details=True, start=path['end'])
            if not down['ok']:
                continue
            candidates.append((path['length']+down['length'], cost, arm, wrist, high, q, down['end']))
        for _, _, arm, wrist, high, q, end in sorted(candidates, key=lambda v: v[:2]):
            lift = robot.check_ik(arm, high, q, details=True, start=end)
            if not lift['ok']:
                continue
            drop = delivery(robot, arm, wrist, q, b['p'], dst, lift['end'])
            if drop is not None:
                return arm, wrist, high, q, drop
    return None


def put_back(robot, arm, wrist, high, q):
    if not robot.move('recover_high', arm, high, q):
        return False
    if not robot.move('recover_source', arm, wrist+.006*UP, q, slow=True):
        return False
    robot.gripper(arm, 1)
    if not robot.move('recover_clear', arm, high, q):
        return False
    return robot.retreat_home(arm)


def execute(robot, b, dst, route):
    arm, wrist, high, q, drop = route
    if not robot.move('approach', arm, high, q):
        return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
    robot.gripper(arm, 1)
    if not robot.move('contact', arm, wrist, q):
        return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
    robot.gripper(arm, 0)
    if not robot.move('lift', arm, high, q):
        return 'retry' if put_back(robot, arm, wrist, high, q) else 'recovery_rejected'
    for attempt in range(2):
        if attempt:
            drop = delivery(robot, arm, wrist, q, b['p'], dst, angles=(30, -30, 0, 60, -60, 90, -90, 180))
        if drop is None:
            break
        hover, release, dq = drop
        if not robot.move('stack_hover', arm, hover, dq):
            continue
        if not robot.move('stack_release_position', arm, release, dq, slow=True):
            continue
        robot.step_joint_delta(arm, [0.]*6)
        robot.gripper(arm, 1)
        if not robot.move('stack_clear', arm, hover, dq):
            if not robot.move('stack_clear_vertical', arm, release+.032*UP, dq):
                return 'clearance_rejected'
        return 'placed' if robot.retreat_home(arm) else 'retreat_rejected'
    return 'retry' if put_back(robot, arm, wrist, high, q) else 'recovery_rejected'


def policy(robot, memory):
    objects = bowls(robot.observe_3d())
    if len(objects) != 3:
        objects = bowls(robot.observe_3d(reobserve=True))
    if len(objects) != 3:
        return 'three_rims_not_resolved'
    unequal = max(b['r'] for b in objects) > 1.22*min(b['r'] for b in objects)
    def priority(b):
        neighbors = [c for c in objects if aligned(b, c) and c is not b]
        return (-len(neighbors), b['p'][2] if neighbors else 0., -b['r'] if unequal else 0., abs(b['p'][0]))
    bases = sorted(objects, key=priority)
    jobs = None
    for wide in (False, True):
        for base in bases:
            if any(aligned(c, d) for i, c in enumerate(objects) for d in objects[i+1:]) and not any(aligned(c, base) for c in objects if c is not base):
                continue
            others = [b for b in objects if not aligned(base, b)]
            others.sort(key=lambda b: (-b['r'] if unequal else 0., xy_dist(base['p'], b['p'])))
            pending = []
            for i, b in enumerate(others):
                dst = base['p']+(.060+.013*(2-len(others)+i))*UP
                route = plan(robot, b, dst, wide=wide)
                if route is None:
                    break
                pending.append((b, dst, route))
            if len(pending) == len(others):
                jobs = pending
                break
        if jobs is not None:
            break
    if jobs is None:
        return 'no_complete_layout_plan'
    fresh = []
    for i, (b, dst, route) in enumerate(jobs):
        if robot.remaining_steps() < 115:
            return 'terminal_action_reserve'
        if fresh:
            near = [c for c in fresh if xy_dist(c['p'], b['p']) < .035 and abs(c['p'][2]-b['p'][2]) < .025]
            tops = [c for c in fresh if xy_dist(c['p'], dst) < .030]
            updated = min(near, key=lambda c: xy_dist(c['p'], b['p'])) if near else b
            target = dst.copy()
            if tops:
                top = max(tops, key=lambda c: c['p'][2])
                target[:2] += .8*(top['p'][:2]-target[:2])
            if np.linalg.norm(updated['p']-b['p']) > .003 or xy_dist(target, dst) > .003:
                corrected = plan(robot, updated, target)
                if corrected is not None:
                    b, dst, route = updated, target, corrected
        for attempt in range(2):
            if attempt:
                if robot.remaining_steps() < 130 + 145*(len(jobs)-i-1):
                    return 'terminal_action_reserve'
                route = plan(robot, b, dst, retry=True)
                if route is None:
                    return 'retry_route_rejected'
            status = execute(robot, b, dst, route)
            if status not in ('placed', 'retry'):
                return status
            fresh = bowls(robot.observe_3d(reobserve=True))
            at_source = [c for c in fresh if xy_dist(c['p'], b['p']) < .028 and abs(c['p'][2]-b['p'][2]) < .020 and xy_dist(c['p'], dst) > .045]
            if status == 'placed' and not at_source:
                break
            if attempt:
                return 'source_transfer_unconfirmed'
            if at_source:
                b = min(at_source, key=lambda c: xy_dist(c['p'], b['p']))
    return 'stack_sequence_complete'
