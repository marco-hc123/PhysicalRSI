import math
import numpy as np


def _words(value):
    text = ''.join(ch.lower() if ch.isalnum() else ' ' for ch in str(value))
    skip = {'a', 'an', 'the', 'object', 'item', 'pick', 'up', 'lift', 'please', 'and', 'of'}
    return [s for s in text.split() if s not in skip]


def _select(obs, instruction, previous):
    words = _words(instruction)
    sentence = ' ' + ' '.join(words) + ' '
    wordset = set(words)
    best = None
    answer = None
    for index, inst in enumerate(obs.get('instances', [])):
        cloud = np.asarray(inst.get('cloud', []), dtype=float)
        if cloud.ndim != 2 or cloud.shape[1] < 3:
            continue
        cloud = cloud[:, :3]
        cloud = cloud[np.isfinite(cloud).all(axis=1)]
        if len(cloud) == 0:
            continue
        match = 0.0
        for key in ('name', 'category'):
            label = [w for w in _words(inst.get(key, '')) if not w.isdigit()]
            if not label:
                continue
            overlap = len(set(label) & wordset)
            phrase = ' ' + ' '.join(label) + ' '
            match = max(match, overlap + (0.5 if phrase in sentence else 0.0))
        xy = np.median(cloud[:, :2], axis=0)
        continuity = 0.0 if previous is None else -float(np.linalg.norm(xy - previous))
        rank = (match, continuity, -index)
        if best is None or rank > best:
            best, answer = rank, cloud
    return answer


def _geometry(cloud, table, attempt):
    if len(cloud) > 60:
        low, high = np.percentile(cloud, [1, 99], axis=0)
        inner = cloud[np.all((cloud >= low - .004) & (cloud <= high + .004), axis=1)]
        if len(inner) > 30:
            cloud = inner
    xy = cloud[:, :2]
    origin = xy.mean(axis=0)
    centered = xy - origin
    vals, axes = np.linalg.eigh(centered.T @ centered / len(xy))
    uv = centered @ axes
    lo, med, hi = np.percentile(uv[:, 1], [3, 50, 97])
    u = .65 * ((lo + hi) / 2) + .35 * med
    if attempt == 2:
        # Sample a nearby cross-section, towards the more populated half.
        u += (1 if med >= (hi + lo) / 2 else -1) * min(.023, .16 * (hi - lo))
    near = np.abs(uv[:, 1] - u) <= np.clip(.18 * (hi - lo), .012, .026)
    band = uv[near, 0] if near.sum() >= 8 else uv[:, 0]
    v = np.mean(np.percentile(band, [5, 95]))
    center = origin + axes @ np.array([v, u])
    if attempt == 1:
        center = np.median(xy, axis=0)
    dist = np.linalg.norm(xy - center, axis=1)
    local_z = cloud[dist <= .019, 2]
    if len(local_z) < 12:
        local_z = cloud[np.argsort(dist)[:min(40, len(dist))], 2]
    top = float(np.percentile(local_z, 90))
    if attempt == 1:
        z = float(np.clip(np.median(cloud[:, 2]) - .025, table + .017, table + .075))
        z = max(z, top - .055)
    else:
        z = max(table + .017, table + .55 * max(0.0, top - table), top - .045)
        if attempt == 2:
            z = max(table + .014, z - .005)
    return np.r_[center, z], axes[:, 0], vals[1] / max(1.e-9, vals[0])


def _frames(robot, arm, tcp, minor, ratio, attempt):
    q = np.array([.613, -.3593, .6163, .3392] if arm == 'left' else [.3814, -.6197, .3785, .572])
    w, x, y, z = q / np.linalg.norm(q)
    finger_xy = (-2 * (w*z - x*y), 1 - 2 * (x*x + z*z))
    delta = math.atan2(minor[1], minor[0]) - math.atan2(finger_xy[1], finger_xy[0])
    delta = (delta + math.pi/2) % math.pi - math.pi/2
    aligned = [delta, delta + math.pi]
    if ratio >= 1.45 and attempt != 1:
        groups = [aligned, [0.0]]
    elif ratio >= 1.45:
        groups = [[0.0], aligned]
    else:
        groups = [[0.0], [math.pi/2, -math.pi/2]] if attempt != 1 else [[math.pi/2, -math.pi/2], [0.0]]
    seen = []
    for angles in groups:
        options = []
        for a in angles:
            if any(math.cos(a - old) > .9995 for old in seen):
                continue
            seen.append(a)
            c, s = math.cos(a/2), math.sin(a/2)
            qw, qx, qy, qz = c*w - s*z, c*x - s*y, c*y + s*x, c*z + s*w
            quat = np.array([qw, qx, qy, qz])
            if qw < 0:
                quat = -quat
            quat = quat.tolist()
            tool_dir = np.array([1 - 2*(qy*qy + qz*qz), 2*(qx*qy + qw*qz), 2*(qx*qz - qw*qy)])
            wrist = tcp - .145 * tool_dir
            ik = robot.check_ik(arm, wrist.tolist(), quat, details=True, kinematic=True)
            if ik['ok']:
                options.append((float(ik['joint_cost']), wrist, quat))
        for _, wrist, quat in sorted(options, key=lambda item: item[0]):
            yield wrist, quat


def _try_grasp(robot, tcp, minor, ratio, table, attempt):
    arms = ('left', 'right') if tcp[0] <= 0 else ('right', 'left')
    for arm in arms:
        moved = False
        for wrist, quat in _frames(robot, arm, tcp, minor, ratio, attempt):
            if robot.remaining_steps() < 10:
                return 'insufficient_steps', None
            hover = wrist.copy()
            hover[2] = max(table + .255, wrist[2] + .068)
            if not robot.move('approach', arm, hover.tolist(), quat):
                continue
            moved = True
            robot.gripper(arm, 1)
            if not robot.move('contact', arm, wrist.tolist(), quat):
                continue
            robot.preclose_servo(arm, wrist.tolist(), quat, max_steps=8)
            robot.gripper(arm, 0)
            for rise in (.148, .125, .111):
                goal = wrist + np.array([0., 0., rise])
                if robot.move('lift', arm, goal.tolist(), quat):
                    # Native success ends execution. If short of the threshold due
                    # to settling or slip, allow some more vertical travel.
                    if robot.remaining_steps() > 8:
                        robot.steady_close(arm)
                        goal[2] = wrist[2] + .18
                        robot.move('lift', arm, goal.tolist(), quat)
                    return 'program_complete', arm
            return 'lift_plan_rejected', arm
        if moved and robot.remaining_steps() > 15:
            robot.retreat_home(arm)
    return 'grasp_plans_rejected', None


def policy(robot, memory):
    instruction = robot.instruction()
    previous = None
    status = 'target_not_detected'
    for attempt in range(3):
        if attempt and robot.remaining_steps() < 28:
            break
        obs = robot.observe_3d(reobserve=bool(attempt))
        cloud = _select(obs, instruction, previous)
        if cloud is None:
            continue
        table = float(obs.get('z_table', .765))
        if not np.isfinite(table):
            table = .765
        tcp, minor, ratio = _geometry(cloud, table, attempt)
        previous = np.median(cloud[:, :2], axis=0)
        status, arm = _try_grasp(robot, tcp, minor, ratio, table, attempt)
        if arm is not None:
            if attempt == 2 or robot.remaining_steps() < 42:
                break
            robot.gripper(arm, 1)
            robot.retreat_home(arm)
    return status
