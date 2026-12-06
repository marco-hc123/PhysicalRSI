import math
import numpy as np


def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()


def select_instance(obs, instruction, last=None):
    query = set(words(instruction))
    best = None
    best_key = None
    for obj in obs.get('instances', []):
        cloud = np.asarray(obj.get('cloud', []), dtype=float)
        if cloud.ndim != 2 or cloud.shape[1] < 3:
            continue
        cloud = cloud[:, :3]
        cloud = cloud[np.isfinite(cloud).all(axis=1)]
        if len(cloud) < 3:
            continue
        name = set(words(obj.get('name', '')))
        cat = set(words(obj.get('category', '')))
        name = {w for w in name if not w.isdigit()}
        p = np.median(cloud, axis=0)
        score = 2 * len((name | cat) & query)
        spatial = 0.0
        if 'leftmost' in query:
            spatial = -p[0]
        elif 'rightmost' in query:
            spatial = p[0]
        if last is not None:
            spatial = -np.linalg.norm(p[:2] - last[:2])
        key = (score, spatial)
        if best_key is None or key > best_key:
            best_key, best = key, cloud
    return best


def geometry(cloud, table, attempt):
    xy = cloud[:, :2]
    origin = np.median(xy, axis=0)
    lo, hi = np.percentile(xy, [1, 99], axis=0)
    core = np.clip(xy, lo, hi) - origin
    vals, axes = np.linalg.eigh(np.cov(core.T))
    uv = (xy - origin) @ axes
    a, b = np.percentile(uv[:, 1], [3, 97])
    length = b - a
    mid = .5 * (a + b)
    ratio = vals[1] / max(vals[0], 1.e-9)
    best = None
    # Prefer a supported, relatively narrow section near the middle, rather
    # than putting the fingers around an entire bounding box.
    fractions = (0., -.16, .16) if attempt == 0 else ((.13, -.18, 0.) if attempt == 1 else (-.16, .16, 0.))
    for order, f in enumerate(fractions):
        v = mid + f * length
        mask = abs(uv[:, 1] - v) <= np.clip(.15 * length, .009, .019)
        if mask.sum() < max(5, .025 * len(xy)):
            continue
        us = np.sort(uv[mask, 0])
        left, right = np.percentile(us, [4, 96])
        width = right - left
        u = .5 * (left + right)
        # If a wide section consists of two separate strips, grasp material
        # rather than aiming into the empty space between them.
        if width > .065 and len(us) >= 12:
            gap = np.diff(us)
            j = int(np.argmax(gap))
            if gap[j] > .028 and us[j] < u < us[j+1] and min(j+1, len(us)-j-1) >= .12 * len(us):
                band = us[:j+1] if j+1 >= len(us)-j-1 else us[j+1:]
                u = float(np.median(band))
        score = max(0., width - .052) + .0035 * order
        if best is None or score < best[0]:
            best = (score, origin + axes @ np.array([u, v]))
    center = origin if best is None else best[1]
    if ratio < 1.35 and attempt == 0 and np.linalg.norm(origin - center) < .015:
        center = origin
    d = np.linalg.norm(xy - center, axis=1)
    near = cloud[d <= .017, 2]
    if len(near) < 10:
        near = cloud[np.argsort(d)[:min(len(cloud), max(10, int(.06 * len(cloud))))], 2]
    h = max(.012, float(np.percentile(near, 88)) - table)
    above = max(.50*h, h - .038) - (.004 if attempt else 0.)
    tcp = np.r_[center, table + max(.015, above)]
    return tcp, axes[:, 0], ratio


def rot(q):
    w, x, y, z = q
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)], [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)], [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def yaw_quat(q, angle):
    c, s = math.cos(angle*.5), math.sin(angle*.5)
    w, x, y, z = q
    r = np.array([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    return r if r[0] >= 0 else -r


def poses(robot, arm, tcp, minor, ratio, attempt):
    q = np.array([.613, -.3593, .6163, .3392] if arm == 'left' else [.3814, -.6197, .3785, .572])
    q /= np.linalg.norm(q)
    finger = rot(q)[:, 1]
    delta = math.atan2(minor[1], minor[0]) - math.atan2(finger[1], finger[0])
    angles = [(0., 0)]
    if ratio >= 1.35 or attempt:
        angles = [(delta, 0), (delta+math.pi, 0), (0., 1)]
    options = []
    for angle, tier in angles:
        quat = yaw_quat(q, angle)
        wrist = tcp - .145 * rot(quat)[:, 0]
        ik = robot.check_ik(arm, wrist.tolist(), quat.tolist(), details=True, kinematic=True)
        if ik['ok']:
            options.append((tier, float(ik['joint_cost']), wrist, quat.tolist()))
    options.sort(key=lambda x: x[:2])
    return options


def policy(robot, memory):
    instruction = robot.instruction()
    obs = robot.observe_3d()
    last = None
    baseline = None
    for attempt in range(3):
        if robot.remaining_steps() < 8:
            return 'budget_low'
        cloud = select_instance(obs, instruction, last)
        if cloud is None:
            obs = robot.observe_3d(reobserve=True)
            cloud = select_instance(obs, instruction, last)
            if cloud is None:
                return 'target_not_detected'
        table = float(obs['z_table'])
        last = np.median(cloud, axis=0)
        if baseline is None:
            baseline = last[2]
        tcp, minor, ratio = geometry(cloud, table, attempt)
        arms = ('left', 'right') if tcp[0] <= 0 else ('right', 'left')
        reached = False
        for arm in arms:
            for _, _, wrist, quat in poses(robot, arm, tcp, minor, ratio, attempt):
                hover = wrist.copy()
                hover[2] = max(table+.255, wrist[2]+.068)
                if not robot.move('approach', arm, hover.tolist(), quat):
                    continue
                robot.gripper(arm, 1)
                if robot.move('contact', arm, wrist.tolist(), quat):
                    reached = True
                    break
            if reached:
                break
        if not reached:
            obs = robot.observe_3d(reobserve=True)
            continue
        robot.preclose_servo(arm, wrist.tolist(), quat, max_steps=7)
        robot.gripper(arm, 0)
        lifted = False
        for dz in (.148, .125, .11):
            goal = wrist.copy()
            goal[2] += dz
            if robot.move('lift', arm, goal.tolist(), quat):
                lifted = True
                break
        if not lifted:
            robot.gripper(arm, 1)
        else:
            obs = robot.observe_3d(reobserve=True)
            seen = select_instance(obs, instruction, last)
            rise = None if seen is None else float(np.median(seen[:, 2]) - baseline)
            if rise is None or rise > .035:
                # Keep a possibly held object closed and add lift margin.
                goal[2] += .048
                robot.move('lift', arm, goal.tolist(), quat, slow=True)
                return 'lift_executed'
            if attempt == 2 or robot.remaining_steps() < 22:
                return 'lift_unconfirmed'
        robot.retreat_home(arm)
        obs = robot.observe_3d(reobserve=True)
    return 'attempts_exhausted'
