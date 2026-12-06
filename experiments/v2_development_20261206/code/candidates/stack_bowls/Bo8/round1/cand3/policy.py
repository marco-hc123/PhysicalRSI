import math
import numpy as np


def _bowls(robot, refresh):
    obs = robot.observe_3d(reobserve=refresh)
    instances = obs.get('instances', [])
    tagged = [i for i in instances if 'bowl' in (str(i.get('category', '')) + ' ' + str(i.get('name', ''))).lower()]
    if len(tagged) == 3 or (tagged and len(instances) != 3):
        instances = tagged
    out = []
    for i in instances:
        p = np.asarray(i['p'], dtype=float).reshape(-1)[:3]
        if len(p) != 3 or not np.all(np.isfinite(p)):
            continue
        cloud = np.asarray(i.get('cloud', []), dtype=float)
        radius = i.get('radius')
        top = float(p[2])
        if cloud.ndim == 2 and cloud.shape[1] >= 3:
            cloud = cloud[np.isfinite(cloud[:, :3]).all(axis=1)]
            if len(cloud) >= 12:
                lo, hi = np.percentile(cloud[:, :2], [2, 98], axis=0)
                if radius is None or not (0.02 < float(radius) < 0.16):
                    radius = float(np.max(hi - lo) / 2)
                top = float(np.clip(np.percentile(cloud[:, 2], 96), p[2] - .015, p[2] + .055))
        if radius is None or not (0.02 < float(radius) < 0.16):
            radius = .064
        out.append({'p': p.copy(), 'r': float(radius), 'top': top})
    return out


def _yaw_quat(q, a):
    w, x, y, z = q
    c, s = math.cos(a / 2), math.sin(a / 2)
    v = np.array([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    v /= np.linalg.norm(v)
    return (v if v[0] >= 0 else -v).tolist()


def _yaw_vec(v, a):
    c, s = math.cos(a), math.sin(a)
    return np.array([c*v[0] - s*v[1], s*v[0] + c*v[1], v[2]])


def _grasp(item, arm, bias, flip, retry):
    left = arm == 'left'
    q = np.array([.613, -.3593, .6163, .3392] if left else [.3814, -.6197, .3785, .572])
    q /= np.linalg.norm(q)
    w, x, y, z = q
    # Local y closes across the wall; local x runs from link6 to the tips.
    closing_yaw = math.atan2(1-2*(x*x+z*z), 2*(x*y-z*w))
    tip_axis = np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])
    radial = (math.pi if left else 0.) + math.radians(bias)
    turn = (radial - closing_yaw + math.pi/2) % math.pi - math.pi/2
    if flip:
        turn += math.pi
    r = item['r'] * (.98 if retry else 1.)
    tip = item['p'] + [r*math.cos(radial), r*math.sin(radial), -.013 if retry else -.009]
    return tip - .145*_yaw_vec(tip_axis, turn), _yaw_quat(q, turn)


def _delivery(robot, arm, start, offset, q, goal, wide=False):
    angles = (0, 30, -30, 60, -60, 90, -90, 180) if wide else (0, 35, -35, 80, -80, 180)
    kw = {} if start is None else {'start': start}
    for deg in angles:
        a = math.radians(deg)
        dq = _yaw_quat(q, a)
        release = goal + _yaw_vec(offset, a)
        if not robot.check_ik(arm, release, dq, details=True, kinematic=True)['ok']:
            continue
        for gap in (.072, .043, .022):
            hover = release + [0, 0, gap]
            path = robot.check_ik(arm, hover, dq, details=True, **kw)
            if path['ok'] and robot.check_ik(arm, release, dq, start=path['end']):
                return hover, release, dq
    return None


def _plan(robot, item, goal, retry):
    p = item['p']
    first = 'left' if (.8*p[0] + .2*goal[0]) < 0 else 'right'
    arms = (first, 'right' if first == 'left' else 'left')
    biases = (0, 32, -32, 62, -62) if not retry else (-24, 24, 0, -55, 55)
    for flip in (False, True):
        for bias in biases:
            for arm in arms:
                wrist, q = _grasp(item, arm, bias, flip, retry)
                if not robot.check_ik(arm, wrist, q, details=True, kinematic=True)['ok']:
                    continue
                for z in (max(1.02, wrist[2]+.08), wrist[2]+.06):
                    high = np.array([wrist[0], wrist[1], z])
                    route = robot.check_ik(arm, high, q, details=True)
                    if not route['ok'] or not robot.check_ik(arm, wrist, q, start=route['end']):
                        continue
                    dest = _delivery(robot, arm, route['end'], wrist-p, q, goal)
                    if dest is not None:
                        return arm, wrist, high, q, dest
                    break
    return None


def _restore(robot, arm, wrist, high, q, at_source):
    # A closed gripper returns via the source, not via home or an aerial drop.
    if not at_source and not robot.move('recover_source', arm, high, q):
        return False
    if not robot.move('recover_contact', arm, wrist, q):
        return False
    robot.gripper(arm, 1)
    robot.move('recover_clear', arm, high, q)
    return robot.retreat_home(arm)


def _transfer(robot, item, goal, retry):
    plan = _plan(robot, item, goal, retry)
    if plan is None:
        return 'retry'
    arm, wrist, high, q, dest = plan
    if not robot.move('approach', arm, high, q):
        return 'retry' if robot.retreat_home(arm) else 'stop'
    if not robot.move('contact', arm, wrist, q):
        robot.move('source_clear', arm, high, q)
        return 'retry' if robot.retreat_home(arm) else 'stop'
    robot.gripper(arm, 0)
    if not robot.move('lift', arm, high, q):
        return 'retry' if _restore(robot, arm, wrist, high, q, True) else 'stop'
    for attempt in range(2):
        if dest is None:
            break
        hover, release, dq = dest
        if robot.move('stack_hover', arm, hover, dq) and robot.move('stack_release_position', arm, release, dq, slow=True):
            robot.step_joint_delta(arm, [0.]*6)
            robot.gripper(arm, 1)
            if not robot.move('stack_clear', arm, hover, dq):
                robot.move('stack_clear_short', arm, release+[0, 0, .027], dq)
            return 'placed' if robot.retreat_home(arm) else 'stop'
        if attempt == 0:
            dest = _delivery(robot, arm, None, wrist-item['p'], q, goal, wide=True)
    return 'retry' if _restore(robot, arm, wrist, high, q, False) else 'stop'


def _source_match(item, seen, root):
    p = item['p']
    choices = [b for b in seen if np.linalg.norm(b['p'][:2]-p[:2]) < .045 and abs(b['p'][2]-p[2]) < .023 and np.linalg.norm(b['p'][:2]-root['p'][:2]) > max(.080, 1.35*root['r'])]
    return min(choices, key=lambda b: np.linalg.norm(b['p']-p)) if choices else None


def _stack_reference(root, seen, n):
    p = root['p'].copy()
    if n == 0:
        return p
    near = [b for b in seen if np.linalg.norm(b['p'][:2]-p[:2]) < min(.053, .8*root['r'])]
    rise = .033
    if near:
        b = max(near, key=lambda b: b['top'])
        measured = max(b['top']-root['top'], b['p'][2]-p[2])
        if .005 < measured < .090:
            rise = measured
        delta = b['p'][:2]-p[:2]
        p[:2] += delta*min(.55, .012/max(1.e-6, np.linalg.norm(delta)))
    p[2] += rise
    return p


def policy(robot, memory):
    bowls = _bowls(robot, False)
    if len(bowls) != 3:
        bowls = _bowls(robot, True)
    if len(bowls) != 3:
        return 'three_rims_not_resolved'
    root = min(bowls, key=lambda b: abs(b['p'][0]))
    items = sorted((b for b in bowls if b is not root), key=lambda b: np.linalg.norm(b['p'][:2]-root['p'][:2]))
    for arm in ('left', 'right'):
        robot.gripper(arm, 1)
    seen = bowls
    pending = [(i, False) for i in range(2)]
    placed = set()
    while pending:
        i, retry = pending.pop(0)
        if robot.remaining_steps() < (140 if retry else 100):
            return 'terminal_action_reserve'
        item = _source_match(items[i], seen, root) or items[i]
        goal = _stack_reference(root, seen, len(placed)) + [0, 0, .065]
        status = _transfer(robot, item, goal, retry)
        if status == 'stop':
            return 'return_path_rejected'
        seen = _bowls(robot, True)
        if status == 'placed' and _source_match(item, seen, root) is None:
            placed.add(i)
        elif not retry:
            pending.append((i, True))
    return 'stack_sequence_complete' if len(placed) == 2 else 'stack_not_confirmed'
