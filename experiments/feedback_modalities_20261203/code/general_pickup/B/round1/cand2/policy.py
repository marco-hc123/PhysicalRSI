import math
import numpy as np


def words(s):
    return set(''.join(c.lower() if c.isalnum() else ' ' for c in str(s)).split())


def detect(obs, text):
    tokens = words(text)
    best = None
    best_key = None
    for i, item in enumerate(obs.get('instances', [])):
        pts = np.asarray(item.get('cloud', []), dtype=float)
        if pts.ndim != 2 or pts.shape[1] < 3:
            continue
        pts = pts[:, :3]
        pts = pts[np.isfinite(pts).all(axis=1)]
        if len(pts) < 6:
            continue
        name = words(item.get('name', ''))
        cat = words(item.get('category', ''))
        key = (len(name & tokens) + 0.6 * len(cat & tokens), -i)
        if best_key is None or key > best_key:
            best_key, best = key, pts
    return best


def site(pts, table, text, attempt, previous):
    xy = pts[:, :2]
    origin = xy.mean(axis=0)
    val, axes = np.linalg.eigh(np.cov((xy-origin).T))
    minor, major = axes[:, 0], axes[:, 1]
    u = (xy-origin) @ major
    v = (xy-origin) @ minor
    lo, hi = np.percentile(u, [1, 99])
    length = max(hi-lo, 0.001)
    special = bool(words(text) & {'whisk', 'shovel', 'opener'})
    tool = special or (val[1] > 3.6 * max(val[0], 1e-8) and length > 0.065)
    floor = float(table)
    low = np.percentile(pts[:, 2], 3)
    if not np.isfinite(floor) or not low-0.095 < floor < low+0.012:
        floor = min(low, max(0.765, low-0.012))
    center = np.median(xy, axis=0)
    if tool:
        slices = []
        half = np.clip(0.082 * length, 0.008, 0.018)
        for f in np.linspace(0.12, 0.88, 23):
            a = lo + f * length
            sel = np.abs(u-a) <= half
            n = int(sel.sum())
            if n < max(7, 0.004 * len(pts)):
                continue
            v0, v1 = np.percentile(v[sel], [5, 95])
            width = v1-v0
            b = 0.5 * (v0+v1)
            p = origin + a*major + b*minor
            top = float(np.percentile(pts[sel, 2], 85))
            gap = float(np.percentile(np.abs(v[sel]-b), 20))
            cost = max(0., width-0.024) + 0.7*max(0., 0.012-width) + 0.6*gap
            cost += 0.021*abs(f-0.5) - 0.23*np.clip(top-floor, 0., 0.055)
            cost -= 0.003*min(1., n/max(12., 0.055*len(pts)))
            for old in previous:
                cost += 0.045*max(0., 1.-np.linalg.norm(p-old)/min(0.065, 0.25*length))
            slices.append((cost, p, sel))
        if slices:
            _, center, sel = min(slices, key=lambda t:t[0])
            # Follow the local handle direction when the chosen patch is itself elongated.
            zone = np.abs(u-np.dot(center-origin, major)) < 1.7*half
            if zone.sum() > 12:
                lv, la = np.linalg.eigh(np.cov(xy[zone].T))
                if lv[1] > 2.4*max(1e-8, lv[0]) and abs(np.dot(la[:, 1], major)) > 0.82:
                    minor = la[:, 0]
    elif attempt:
        a = np.percentile(u, 32 if attempt % 2 else 68)
        band = np.abs(u-a) <= max(0.008, 0.10*length)
        if band.sum() >= 6:
            center = origin + a*major + np.median(v[band])*minor
    if not tool and not attempt:
        z = np.clip(np.median(pts[:, 2])-0.025, 0.785, 0.835)
    else:
        dist = np.linalg.norm(xy-center, axis=1)
        rad = max(0.014, float(np.partition(dist, min(14, len(dist)-1))[min(14, len(dist)-1)]))
        local = pts[dist <= rad, 2]
        top = float(np.percentile(local, 88))
        z = floor + max(0.006, (0.52 if attempt % 2 == 0 else 0.39)*max(0., top-floor))
        z = min(z, top+0.004, floor+0.095)
    return np.r_[center, z], minor, tool


def yaw_pose(arm, angle):
    q = np.array([0.613, -0.3593, 0.6163, 0.3392] if arm == 'left' else [0.3814, -0.6197, 0.3785, 0.572])
    w,x,y,z = q/np.linalg.norm(q)
    c,s = math.cos(angle/2), math.sin(angle/2)
    w,x,y,z = c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w
    axis = np.array([1-2*(y*y+z*z), 2*(x*y+z*w), 2*(x*z-y*w)])
    jaw_yaw = math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z))
    return [w,x,y,z], axis, jaw_yaw


def variants(robot, tcp, minor, aligned, attempt):
    pref = 'left' if tcp[0] <= 0 else 'right'
    arms = (pref, 'right' if pref == 'left' else 'left')
    direction = math.atan2(minor[1], minor[0])
    if aligned:
        groups = [(0., math.pi), (0.32, -0.32, math.pi+0.32, math.pi-0.32), (0.77, -0.77, math.pi/2, -math.pi/2)]
    else:
        groups = [(0.,), (0.55, -0.55), (math.pi/2, -math.pi/2, math.pi)]
    for gi, group in enumerate(groups):
        choices = []
        for ai, arm in enumerate(arms):
            delta = direction-yaw_pose(arm, 0.)[2] if aligned else 0.
            for da in group:
                q, axis, _ = yaw_pose(arm, delta+da)
                link = tcp-0.145*axis
                ik = robot.check_ik(arm, link.tolist(), q, details=True, kinematic=True)
                if ik['ok']:
                    priority = float(ik['joint_cost'])+0.35*ai if aligned or gi else ai
                    choices.append((priority, arm, link, q))
        choices.sort(key=lambda t:t[0])
        for mode in range(2):
            for _, arm, link, q in choices:
                z = max(1.02, link[2]+0.06) if mode == 0 else link[2]+0.045
                yield arm, link, q, [float(link[0]), float(link[1]), float(z)]


def policy(robot, memory):
    text = robot.instruction()
    history = []
    for attempt in range(4):
        if attempt and robot.remaining_steps() < 31:
            break
        obs = robot.observe_3d(reobserve=bool(attempt))
        cloud = detect(obs, text)
        if cloud is None:
            obs = robot.observe_3d(reobserve=True)
            cloud = detect(obs, text)
        if cloud is None:
            return 'target_not_detected'
        tcp, minor, tool = site(cloud, obs.get('z_table', 0.765), text, attempt, history)
        history.append(tcp[:2].copy())
        aligned = tool or attempt > 0
        contacted = False
        for arm, link, quat, approach in variants(robot, tcp, minor, aligned, attempt):
            if robot.remaining_steps() < 16:
                return 'budget_low'
            if not robot.check_ik(arm, approach, quat):
                continue
            if not robot.move('approach', arm, approach, quat):
                continue
            robot.gripper(arm, 1)
            if robot.move('contact', arm, link.tolist(), quat):
                contacted = True
                break
        if not contacted:
            continue
        robot.preclose_servo(arm, link.tolist(), quat, max_steps=8)
        robot.gripper(arm, 0)
        if tool and robot.remaining_steps() > 24:
            robot.steady_close(arm)
        lifted = False
        for dz in ([0.165, 0.14, 0.117] if aligned else [0.14, 0.16, 0.12]):
            goal = [float(link[0]), float(link[1]), float(max(1.06, link[2]+dz))]
            if robot.move('lift', arm, goal, quat, slow=tool):
                lifted = True
                break
        if lifted and robot.opening(arm) > 0.055:
            if robot.remaining_steps() >= 7:
                robot.move('lift', arm, [goal[0], goal[1], goal[2]+0.045], quat, slow=True)
            if robot.opening(arm) > 0.055:
                return 'holding_after_lift'
        if robot.remaining_steps() < 38:
            return 'attempt_finished'
        robot.gripper(arm, 1)
        robot.retreat_home(arm)
    return 'attempts_finished'
