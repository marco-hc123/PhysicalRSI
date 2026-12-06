import math
import numpy as np


def words(text):
    s = ''.join(ch.lower() if ch.isalnum() else ' ' for ch in str(text))
    stop = {'the', 'a', 'an', 'object', 'item', 'model', 'mesh', 'ycb'}
    return [w for w in s.split() if w not in stop and not w.isdigit()]


def match(label, tokens):
    field = words(label)
    if not field:
        return 0.0
    common = len(set(field).intersection(tokens))
    phrase = ' ' + ' '.join(field) + ' '
    exact = phrase in (' ' + ' '.join(tokens) + ' ')
    return common + 2.0 * common / len(set(field)) + float(exact)


def select(obs, tokens, anchor=None):
    best, result = -float('inf'), None
    for obj in obs.get('instances', []):
        c = np.asarray(obj.get('cloud', []), dtype=float)
        if c.ndim != 2 or c.shape[1] < 3:
            continue
        c = c[:, :3]
        c = c[np.isfinite(c).all(axis=1)]
        if not len(c):
            continue
        name = str(obj.get('name', ''))
        x, y = np.median(c[:, :2], axis=0)
        a, b = match(name, tokens), match(obj.get('category', ''), tokens)
        score = max(a, b) + 0.08 * min(a, b)
        if 'leftmost' in tokens or ('left' in tokens and 'arm' not in tokens and 'hand' not in tokens):
            score -= 0.1 * x
        if 'rightmost' in tokens or ('right' in tokens and 'arm' not in tokens and 'hand' not in tokens):
            score += 0.1 * x
        if anchor is not None:
            score += 0.7 * float(bool(name) and name == anchor[0])
            score -= 0.25 * min(1.0, math.hypot(x-anchor[1], y-anchor[2]))
        if score > best:
            best, result = score, (name, c)
    return result


def geometry(c, table, attempt):
    xy = c[:, :2]
    lo, hi = np.percentile(xy, [1, 99], axis=0)
    bounded = np.clip(xy, lo, hi)
    origin = bounded.mean(axis=0)
    centered = bounded-origin
    eig, axes = np.linalg.eigh(centered.T @ centered / max(1, len(c)))
    minor, major = axes[:, 0], axes[:, 1]
    ratio = eig[1] / max(eig[0], 1e-9)
    uv = (xy-origin) @ axes
    low, high = np.percentile(uv, [3, 97], axis=0)
    middle = (low+high)*0.5
    span = high-low
    center = origin + axes @ middle
    if attempt == 1:
        center = np.median(xy, axis=0)
    elif ratio >= 1.45:
        choices = []
        for frac in (0.0, -0.16, 0.16, -0.28, 0.28):
            u = middle[1] + frac*span[1]
            mask = abs(uv[:, 1]-u) <= max(0.012, 0.10*span[1])
            if mask.sum() < max(3, min(16, len(c)//12)):
                continue
            l, h = np.percentile(uv[mask, 0], [4, 96])
            width = h-l
            cost = 1.5*max(0.0, width-0.066) + 0.12*width + 0.35*abs(u-middle[1])
            if attempt >= 2 and abs(frac) < 0.1:
                cost += 0.016
            choices.append((cost, origin + major*u + minor*(l+h)*0.5))
        if choices:
            center = min(choices, key=lambda e:e[0])[1]
    else:
        center = 0.70*center + 0.30*np.median(xy, axis=0)
        if attempt >= 2:
            center = center + minor*min(0.018, 0.18*span[0])
    dist = np.linalg.norm(xy-center, axis=1)
    local = c[dist <= 0.024]
    if len(local) < min(14, len(c)):
        local = c[np.argsort(dist)[:max(14, len(c)//12)]]
    top = float(np.percentile(local[:, 2], 90))
    height = max(0.0, top-table)
    if attempt == 1:
        z = float(np.clip(np.median(c[:, 2])-0.025, 0.785, 0.835))
    else:
        z = max(table+0.014, table+0.54*height, top-0.046)
        if attempt >= 2:
            z = max(table+0.010, z-0.009)
    return np.array([center[0], center[1], z]), minor, ratio, float(np.percentile(c[:, 2], 94))


def rotate_quat(q, yaw):
    w, x, y, z = q / np.linalg.norm(q)
    a, b = math.cos(yaw/2), math.sin(yaw/2)
    r = np.array([a*w-b*z, a*x-b*y, a*y+b*x, a*z+b*w])
    return (r if r[0] >= 0 else -r).tolist()


def make_plans(robot, tcp, minor, ratio, top, table, attempt):
    plans = []
    preferred = 'left' if tcp[0] <= 0 else 'right'
    for arm, raw in [('left', [0.613,-0.3593,0.6163,0.3392]), ('right', [0.3814,-0.6197,0.3785,0.572])]:
        q0 = np.array(raw)
        w, x, y, z = q0/np.linalg.norm(q0)
        jaw_angle = math.atan2(1-2*(x*x+z*z), 2*(x*y-z*w))
        delta = (math.atan2(minor[1],minor[0])-jaw_angle+math.pi/2) % math.pi-math.pi/2
        if ratio >= 1.45:
            angles = [delta, delta+math.pi, 0.0]
        else:
            angles = [0.0, delta, math.pi/2, -math.pi/2]
        used = []
        for angle in angles:
            if any(math.cos(angle-other) > 0.998 for other in used):
                continue
            used.append(angle)
            quat = rotate_quat(q0, angle)
            w, x, y, z = quat
            axis = np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])
            wrist = tcp-0.145*axis
            approach = wrist.copy()
            approach[2] = max(table+0.250, wrist[2]+0.065, top-0.145*axis[2]+0.028)
            lifts = []
            for h in (max(wrist[2]+0.148, table+0.295), wrist[2]+0.128, wrist[2]+0.113):
                lifts.append([float(wrist[0]), float(wrist[1]), float(h)])
            ik = robot.check_ik(arm, wrist.tolist(), quat, kinematic=True, details=True)
            cost = 0.22*(arm != preferred) + 0.10*(1-math.cos(angle))
            if ratio >= 1.45:
                cost += min(2.2, 0.45*ratio)*abs(math.sin(angle-delta))
            if attempt == 1:
                cost += 0.28*(1-math.cos(angle))
            if ik['ok']:
                cost += 0.32*math.log1p(max(0.0, float(ik['joint_cost'])))
            else:
                cost += 20.0
            plans.append((cost, arm, approach.tolist(), wrist.tolist(), quat, lifts))
    plans.sort(key=lambda p:p[0])
    # Prefer a route whose contact and lift are reachable from the predicted preceding joint states.
    ranked = []
    for i, p in enumerate(plans[:5]):
        _, arm, app, contact, quat, lifts = p
        a = robot.check_ik(arm, app, quat, details=True)
        stages = int(bool(a['ok']))
        if stages:
            b = robot.check_ik(arm, contact, quat, details=True, start=a['end'])
            if b['ok']:
                stages += 1
                for j in (0, 1, 2):
                    d = robot.check_ik(arm, lifts[j], quat, details=True, start=b['end'])
                    if d['ok']:
                        lifts.insert(0, lifts.pop(j))
                        stages += 1
                        break
        ranked.append((-stages, i, p))
        if stages == 3:
            break
    checked = len(ranked)
    return [e[2] for e in sorted(ranked, key=lambda e:(e[0],e[1]))] + plans[checked:]


def policy(robot, memory):
    tokens = words(robot.instruction())
    anchor = None
    reason = 'target_not_detected'
    for attempt in range(4):
        if robot.remaining_steps() < 8:
            break
        obs = robot.observe_3d(reobserve=attempt > 0)
        selected = select(obs, tokens, anchor)
        if selected is None:
            obs = robot.observe_3d(reobserve=True)
            selected = select(obs, tokens, anchor)
        if selected is None:
            return 'target_not_detected'
        name, c = selected
        med = np.median(c, axis=0)
        anchor = (name, float(med[0]), float(med[1]))
        table = float(obs.get('z_table', 0.765))
        if not math.isfinite(table):
            table = 0.765
        tcp, minor, ratio, top = geometry(c, table, attempt)
        plans = make_plans(robot, tcp, minor, ratio, top, table, attempt)
        for _, arm, app, wrist, quat, lifts in plans:
            if robot.remaining_steps() < 8:
                return reason
            if not robot.move('approach', arm, app, quat):
                reason = 'approach_plans_rejected'
                continue
            robot.gripper(arm, 1)
            if not robot.move('contact', arm, wrist, quat):
                reason = 'contact_plan_rejected'
                robot.retreat_home(arm)
                continue
            robot.preclose_servo(arm, wrist, quat, max_steps=7)
            robot.gripper(arm, 0)
            robot.steady_close(arm)
            reason = 'lift_plan_rejected'
            for end in lifts:
                if not robot.move('lift', arm, end, quat):
                    continue
                reason = 'lift_unconfirmed'
                after = select(robot.observe_3d(reobserve=True), tokens, anchor)
                if after is None or (name and after[0] != name):
                    return 'program_complete'
                gain = float(np.median(after[1][:, 2])-med[2])
                if gain >= 0.10:
                    return 'program_complete'
                if gain > 0.032:
                    higher = list(end)
                    higher[2] += min(0.075, 0.125-gain)
                    if robot.move('lift', arm, higher, quat):
                        return 'program_complete'
                    return reason
                break
            if robot.remaining_steps() < 18:
                return reason
            robot.gripper(arm, 1)
            robot.retreat_home(arm)
            break
    return reason
