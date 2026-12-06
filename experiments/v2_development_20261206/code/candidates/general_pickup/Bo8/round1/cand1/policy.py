import math
import numpy as np


def _words(s):
    s = ''.join(c.lower() if c.isalnum() else ' ' for c in str(s))
    stop = {'a', 'an', 'the', 'of', 'on', 'to', 'up', 'pick', 'lift', 'please', 'object', 'item', 'mesh'}
    return [w for w in s.split() if w not in stop]


def _select(obs, text):
    rows = []
    for obj in obs.get('instances', []):
        pts = np.asarray(obj.get('cloud', []), dtype=float)
        if pts.ndim != 2 or pts.shape[1] < 3:
            continue
        pts = pts[:, :3]
        pts = pts[np.isfinite(pts).all(axis=1)]
        if len(pts) < 3:
            continue
        fields = [_words(obj.get(k, '')) for k in ('name', 'category')]
        rows.append((pts, fields, set(fields[0] + fields[1])))
    if not rows:
        return None
    words = _words(text)
    phrase = ' ' + ' '.join(words) + ' '
    query = set(words)
    best = None
    key = None
    for pts, fields, tokens in rows:
        score = sum(1.0 + math.log((1 + len(rows)) / (1 + sum(w in r[2] for r in rows))) for w in query & tokens)
        score += max([0] + [0.5 * len(f) for f in fields if f and (' ' + ' '.join(f) + ' ') in phrase])
        tie = 0.0
        if 'leftmost' in query or 'rightmost' in query:
            tie = float(np.median(pts[:, 0])) * (-1 if 'leftmost' in query else 1)
        if key is None or (score, tie) > key:
            key, best = (score, tie), pts
    return best


def _span(values):
    return np.percentile(values, [2, 98])


def _geometry(pts, table, attempt):
    above = pts[pts[:, 2] > table + 0.0025]
    if len(above) >= max(12, len(pts) // 5):
        pts = above
    bounds = np.percentile(pts, [0.8, 99.2], axis=0)
    core = pts[((pts >= bounds[0]) & (pts <= bounds[1])).all(axis=1)]
    if len(core) >= 16:
        pts = core
    xy = pts[:, :2]
    origin = np.median(xy, axis=0)
    rel = xy - origin
    val, vec = np.linalg.eigh(np.cov(rel.T))
    pca = math.atan2(vec[1, 0], vec[0, 0])
    best = None
    for offset in [0] + [k * math.pi / 24 for k in range(1, 24)]:
        a = pca + offset
        n = np.array([math.cos(a), math.sin(a)])
        width = float(np.diff(_span(rel @ n))[0])
        # Slight preference for the covariance axis on noisy or curved shapes.
        cost = width * (1 + 0.035 * math.sin(offset) ** 2)
        if best is None or cost < best[0]:
            best = (cost, a, width, n)
    _, angle, width, n = best
    long = np.array([-n[1], n[0]])
    u, v = rel @ long, rel @ n
    lo, hi = _span(u)
    mid = 0.75 * (lo + hi) * 0.5 + 0.25 * np.median(u)
    if attempt == 1:
        mid = np.median(u)
    elif attempt >= 2:
        mid = 0.62 * lo + 0.38 * hi
    slab = abs(u - mid) <= max(0.011, min(0.028, 0.17 * (hi - lo)))
    cross = _span(v).mean()
    if hi - lo > 1.2 * width and slab.sum() >= max(8, len(pts) // 45):
        cross = _span(v[slab]).mean()
    center = origin + long * mid + n * cross
    if attempt == 1:
        center = 0.55 * center + 0.45 * origin
    dist = np.linalg.norm(xy - center, axis=1)
    local = pts[dist <= 0.018]
    if len(local) < 12:
        local = pts[dist <= 0.03]
    heights = local[:, 2] if len(local) >= 8 else pts[:, 2]
    h = max(0.0, float(np.percentile(heights, 91)) - table)
    reach = max(0.018, 0.54 * h, h - 0.048)
    if attempt == 1:
        reach = max(0.016, reach - 0.006)
    elif attempt >= 2:
        reach = max(0.019, reach + 0.004)
    return np.array([center[0], center[1], table + reach]), angle, width, rel


def _rotcols(q):
    w, x, y, z = q
    forward = np.array([1 - 2*(y*y + z*z), 2*(x*y + w*z), 2*(x*z - w*y)])
    jaw = np.array([2*(x*y - w*z), 1 - 2*(x*x + z*z)])
    return forward, jaw


def _yaw(q, a):
    c, s = math.cos(0.5*a), math.sin(0.5*a)
    w, x, y, z = q
    r = np.array([c*w - s*z, c*x - s*y, c*y + s*x, c*z + s*w])
    return (r if r[0] >= 0 else -r).tolist()


def _candidates(robot, tcp, angle, width, rel, table, arms):
    backup = []
    for arm in arms:
        q = np.array([0.613, -0.3593, 0.6163, 0.3392] if arm == 'left' else [0.3814, -0.6197, 0.3785, 0.572])
        q /= np.linalg.norm(q)
        _, jaw = _rotcols(q)
        jaw /= np.linalg.norm(jaw)
        delta = angle - math.atan2(jaw[1], jaw[0])
        basewidth = np.diff(_span(rel @ jaw))[0]
        align = basewidth > width * 1.1 + 0.0015
        opts = [(0 if align else 1, delta), (0 if align else 1, delta + math.pi), (1 if align else 0, 0.0), (2, math.pi/2)]
        poses, seen = [], []
        for priority, a in sorted(opts, key=lambda p: p[0]):
            if any(math.cos(a - b) > 0.999 for b in seen):
                continue
            seen.append(a)
            quat = _yaw(q, a)
            wrist = tcp - 0.145 * _rotcols(quat)[0]
            grasp = wrist.tolist()
            app = [grasp[0], grasp[1], max(table + 0.255, grasp[2] + 0.074)]
            ik = robot.check_ik(arm, grasp, quat, details=True, kinematic=True)
            if not ik['ok']:
                continue
            poses.append((priority, float(ik['joint_cost']), (arm, app, grasp, quat)))
        for _, _, pose in sorted(poses, key=lambda p: (p[0], p[1])):
            arm, app, grasp, quat = pose
            route = robot.check_ik(arm, app, quat, details=True)
            if route['ok']:
                down = robot.check_ik(arm, grasp, quat, start=route['end'], details=True)
                if down['ok'] and robot.check_ik(arm, [grasp[0], grasp[1], grasp[2]+0.15], quat, kinematic=True, details=True)['ok']:
                    yield pose
                    continue
            backup.append((0 if route['ok'] else 1, pose))
    for _, pose in sorted(backup, key=lambda p: p[0]):
        yield pose


def policy(robot, memory):
    text = robot.instruction()
    status = 'target_not_detected'
    for attempt in range(3):
        if attempt and robot.remaining_steps() < 22:
            break
        obs = robot.observe_3d(reobserve=bool(attempt))
        pts = _select(obs, text)
        if pts is None:
            if attempt == 0:
                continue
            return status
        table = float(obs['z_table'])
        tcp, angle, width, rel = _geometry(pts, table, attempt)
        arms = ('left', 'right') if tcp[0] <= 0 else ('right', 'left')
        status = 'approach_plans_rejected'
        last_arm = None
        for arm, app, grasp, quat in _candidates(robot, tcp, angle, width, rel, table, arms):
            if robot.remaining_steps() < 5:
                return status
            if last_arm is not None and last_arm != arm:
                robot.retreat_home(last_arm)
                last_arm = None
            if not robot.move('approach', arm, app, quat):
                continue
            last_arm = arm
            robot.gripper(arm, 1)
            if not robot.move('contact', arm, grasp, quat):
                status = 'contact_plan_rejected'
                continue
            robot.preclose_servo(arm, grasp, quat, max_steps=8)
            robot.gripper(arm, 0)
            if robot.remaining_steps() > 20:
                robot.steady_close(arm)
            status = 'lift_plan_rejected'
            for dz in (0.15, 0.133, 0.116):
                if robot.move('lift', arm, [grasp[0], grasp[1], grasp[2] + dz], quat):
                    status = 'program_complete'
                    # If execution continues, allow extra clearance for slip or pose error.
                    if robot.remaining_steps() >= 7:
                        robot.move('lift', arm, [grasp[0], grasp[1], grasp[2] + dz + 0.036], quat)
                    break
            break
        if last_arm is not None and robot.remaining_steps() > 22 and attempt < 2:
            robot.retreat_home(last_arm)
            robot.gripper(last_arm, 1)
    return status
