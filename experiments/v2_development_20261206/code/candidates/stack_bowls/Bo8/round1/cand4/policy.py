import math
import numpy as np


def _read(robot, refresh=False):
    obs = robot.observe_3d(reobserve=refresh)
    raw = obs.get('instances', []) or []
    labeled = [b for b in raw if 'bowl' in (str(b.get('name', '')) + ' ' + str(b.get('category', ''))).lower()]
    if labeled and (len(labeled) == 3 or len(raw) != 3):
        raw = labeled
    out = []
    for b in raw:
        p = np.asarray(b.get('p', []), dtype=float).reshape(-1)
        if p.size != 3 or not np.all(np.isfinite(p)):
            continue
        r = b.get('radius')
        if r is None or not np.isfinite(r) or r <= 0:
            c = np.asarray(b.get('cloud', []), dtype=float).reshape(-1, 3)
            c = c[np.isfinite(c).all(axis=1)]
            if len(c) >= 8:
                r = np.percentile(np.linalg.norm(c[:, :2] - p[:2], axis=1), 94)
            else:
                r = .065
        out.append({'p': p.copy(), 'r': float(r)})
    return out


def _yaw(q, a):
    w, x, y, z = q
    c, s = math.cos(.5*a), math.sin(.5*a)
    v = np.array([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    v /= np.linalg.norm(v)
    return (v if v[0] >= 0 else -v).tolist()


def _tool_x(q):
    w, x, y, z = q
    return np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])


def _candidates(robot, bowl, retry):
    center, r = bowl['p'], bowl['r']
    tiers = [(0,), (-35, 35), (-75, 75), (145, -145, 180)]
    if retry:
        tiers = [(-30, 30), (0,), (-70, 70), (145, -145, 180)]
    for angles in tiers:
        options = []
        for arm in ('left', 'right'):
            side = -1 if arm == 'left' else 1
            base = np.array([.613,-.3593,.6163,.3392] if side == -1 else [.3814,-.6197,.3785,.572])
            base /= np.linalg.norm(base)
            w,x,y,z = base
            jaw_yaw = math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z))
            for degrees in angles:
                a = math.radians(degrees) + (math.pi if side == -1 else 0.)
                tcp = center + np.array([r*math.cos(a), r*math.sin(a), -.009 if not retry else -.012])
                for flip in (0., math.pi):
                    q = _yaw(base, a-jaw_yaw+flip)
                    wrist = tcp - .145*_tool_x(q)
                    test = robot.check_ik(arm, wrist, q, details=True, kinematic=True)
                    if not test['ok']:
                        continue
                    high = wrist.copy()
                    high[2] = max(1.02, wrist[2]+.085)
                    cost = float(test['joint_cost']) + (0.45 if side*center[0] < -.03 else 0.)
                    options.append((cost, arm, wrist, high, q))
        for _, arm, wrist, high, q in sorted(options, key=lambda it: it[0]):
            path = robot.check_ik(arm, high, q, details=True)
            if path['ok'] and robot.check_ik(arm, wrist, q, start=path['end']):
                yield arm, wrist, high, q, path['end']


def _delivery(robot, arm, center, wrist, q, dest, start=None, first=None):
    # Apply the same yaw to the link offset and the hand. This keeps the
    # predicted held bowl centered even for a grasp on the far side of its rim.
    d = wrist-center
    angles = [0, 30, -30, 60, -60, 90, -90, 135, -135, 180]
    trials = [] if first is None else [first]
    trials.extend((a,h) for a in angles for h in (.070,.040,.020) if (a,h) != first)
    kw = {} if start is None else {'start': start}
    last = None
    for a, h in trials:
        if a != last:
            angle = math.radians(a)
            c,s = math.cos(angle), math.sin(angle)
            pos = dest + [c*d[0]-s*d[1], s*d[0]+c*d[1], d[2]]
            dq = _yaw(q, angle)
            feasible = robot.check_ik(arm, pos, dq, kinematic=True, details=True)['ok']
            last = a
        if not feasible:
            continue
        hover = pos + [0.,0.,h]
        route = robot.check_ik(arm, hover, dq, details=True, **kw)
        if route['ok'] and robot.check_ik(arm, pos, dq, start=route['end']):
            return hover, pos, dq, (a,h)
    return None


def _put_back(robot, arm, high, wrist, q):
    if not robot.move('recover_source', arm, high, q):
        return False
    near = wrist + [0.,0.,.008]
    robot.move('recover_lower', arm, near, q)
    robot.gripper(arm, 1)
    robot.move('recover_clear', arm, high, q)
    return robot.retreat_home(arm)


def _transfer(robot, bowl, support, retry):
    center = bowl['p']
    dest = support + [0.,0.,.060]
    for arm, wrist, high, q, end in _candidates(robot, bowl, retry):
        if robot.remaining_steps() < 115:
            return 'reserve'
        preview = _delivery(robot, arm, center, wrist, q, dest, start=end)
        if preview is None:
            continue
        robot.gripper(arm, 1)
        if not robot.move('approach', arm, high, q):
            if not robot.retreat_home(arm):
                return 'retreat_failed'
            continue
        if not robot.move('contact', arm, wrist, q):
            if not robot.retreat_home(arm):
                return 'retreat_failed'
            continue
        robot.gripper(arm, 0)
        if not robot.move('lift', arm, high, q):
            if not _put_back(robot, arm, high, wrist, q):
                return 'recovery_failed'
            return 'retry'
        plan = _delivery(robot, arm, center, wrist, q, dest, first=preview[3])
        if plan is not None:
            hover, pos, dq, _ = plan
            if robot.move('stack_hover', arm, hover, dq) and robot.move('stack_release_position', arm, pos, dq):
                robot.step_joint_delta(arm, [0.]*6)
                robot.gripper(arm, 1)
                if not robot.move('stack_clear', arm, hover, dq):
                    robot.move('stack_clear', arm, pos+[0.,0.,.035], dq)
                if not robot.retreat_home(arm):
                    return 'retreat_failed'
                return 'placed'
        if not _put_back(robot, arm, high, wrist, q):
            return 'recovery_failed'
        return 'retry'
    return 'no_route'


def _dist(p, q):
    return float(np.linalg.norm(p[:2]-q[:2]))


def policy(robot, memory):
    bowls = _read(robot)
    if len(bowls) != 3:
        bowls = _read(robot, True)
    if len(bowls) != 3:
        return 'three_rims_not_resolved'
    base = min(bowls, key=lambda b: abs(b['p'][0]))
    pending = sorted((b for b in bowls if b is not base), key=lambda b: _dist(base['p'], b['p']))
    support = base['p'].copy()
    latest = bowls
    for initial in pending:
        bowl = initial
        nearby = [b for b in latest if _dist(b['p'], initial['p']) < .045 and _dist(b['p'], support) > base['r']*.9]
        if nearby:
            bowl = min(nearby, key=lambda b: _dist(b['p'], initial['p']))
        for attempt in range(2):
            status = _transfer(robot, bowl, support, attempt != 0)
            if status not in ('placed','retry'):
                return status
            latest = _read(robot, True)
            still_there = [b for b in latest if _dist(b['p'], bowl['p']) < .042 and _dist(b['p'], support) > base['r'] and abs(b['p'][2]-bowl['p'][2]) < .035]
            if status == 'placed' and not still_there:
                break
            if attempt or robot.remaining_steps() < 175:
                return 'source_not_transferred'
            if still_there:
                bowl = min(still_there, key=lambda b: _dist(b['p'], bowl['p']))
        # Reacquire the highest reported rim in the support neighborhood.
        # Merged detections sometimes report just the old support height.
        near_stack = [b['p'] for b in latest if _dist(b['p'], support) < min(.060,.8*base['r']) and -.025 < b['p'][2]-support[2] < .090]
        nominal = support + [0.,0.,.015]
        if near_stack:
            top = max(near_stack, key=lambda p: p[2])
            nominal[:2] = top[:2]
            nominal[2] = max(support[2]+.010, top[2])
        support = nominal
    return 'stack_sequence_complete'
