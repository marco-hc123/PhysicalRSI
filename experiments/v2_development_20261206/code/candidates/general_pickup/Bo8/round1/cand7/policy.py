import math
import numpy as np


def words(text):
    s = ''.join(c.lower() if c.isalnum() else ' ' for c in str(text))
    return [w[:-1] if len(w) > 3 and w.endswith('s') and not w.endswith('ss') else w for w in s.split()]


def detect(robot, text, fresh):
    obs = robot.observe_3d(reobserve=fresh)
    table = float(obs.get('z_table', .765))
    query = words(text)
    phr = ' ' + ' '.join(query) + ' '
    qw = set(query)
    skip = {'the', 'a', 'an', 'object', 'item', 'of', 'up', 'pick', 'lift', 'on', 'table', 'and', 'to'}
    found = []
    for i, obj in enumerate(obs.get('instances', [])):
        pts = np.asarray(obj.get('cloud', []), dtype=float)
        if pts.ndim != 2 or pts.shape[1] < 3:
            continue
        pts = pts[:, :3]
        pts = pts[np.isfinite(pts).all(axis=1)]
        if len(pts) < 4:
            continue
        a, b = words(obj.get('name', '')), words(obj.get('category', ''))
        vocab = (set(a) | set(b)) - skip
        score = 2.0 * len(qw & vocab)
        for seq in (a, b):
            if set(seq) - skip and (' ' + ' '.join(seq) + ' ') in phr:
                score += .25 * min(4, len(seq))
        x = float(np.median(pts[:, 0]))
        side = -x if 'leftmost' in qw or 'left' in qw else x if 'rightmost' in qw or 'right' in qw else 0.0
        found.append(((score, side, -i), pts))
    if not found:
        return None, table
    return max(found, key=lambda v: v[0])[1], table


def geometry(pts, table, retry):
    above = pts[pts[:, 2] > table + .002]
    if len(above) >= max(15, .25 * len(pts)):
        pts = above
    xy = pts[:, :2]
    lo, hi = np.percentile(xy, [1, 99], axis=0)
    core = pts[np.all((xy >= lo-.001) & (xy <= hi+.001), axis=1)]
    if len(core) >= 15:
        pts = core
    xy = pts[:, :2]
    origin = xy.mean(axis=0)
    val, axes = np.linalg.eigh(np.cov((xy-origin).T))
    v = (xy-origin) @ axes
    low, high = np.percentile(v, [3, 97], axis=0)
    mid = .5*(low+high)
    ratio = float(val[1]/max(1e-9, val[0]))
    width = high[0]-low[0]
    if ratio > 1.4:
        band = max(.011, min(.023, .20*(high[1]-low[1])))
        choices = []
        for frac in ((0., -.18, .18) if retry else (0.,)):
            u = mid[1] + frac*(high[1]-low[1])
            sub = v[np.abs(v[:, 1]-u) <= band, 0]
            if len(sub) >= max(8, .025*len(v)):
                l, h = np.percentile(sub, [5, 95])
                choices.append((h-l + .012*abs(frac), np.array([.5*(h+l), u])))
        c = min(choices, key=lambda x: x[0])[1] if choices else mid
    else:
        c = .55*mid + .45*np.median(v, axis=0)
    if retry and width > .085 and np.percentile(np.linalg.norm(v-c, axis=1), 5) > .023:
        c = c.copy()
        c[0] = high[0]-.005
    xy0 = origin + axes @ c
    ds = np.linalg.norm(xy-xy0, axis=1)
    radius = max(.015, min(.028, .36*width))
    local = pts[ds <= radius, 2]
    if len(local) < 8:
        local = pts[np.argsort(ds)[:min(len(ds), max(8, len(ds)//15))], 2]
    top = float(np.percentile(local, 90))
    h = max(0., top-table)
    dz = max(.018, .54*h, h-.048)
    if retry:
        dz = max(.016, dz-.006)
    tcp = np.array([xy0[0], xy0[1], table+dz])
    return tcp, axes[:, 0], ratio, float(np.percentile(pts[:, 2], 97))


def yaw_pose(base, yaw):
    w, x, y, z = base
    a, b = math.cos(yaw*.5), math.sin(yaw*.5)
    q = np.array([a*w-b*z, a*x-b*y, a*y+b*x, a*z+b*w])
    q /= np.linalg.norm(q)
    if q[0] < 0:
        q = -q
    w, x, y, z = q
    tool = np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])
    return q.tolist(), tool


def candidates(robot, tcp, minor, ratio, top, table, retry):
    preferred = 'left' if tcp[0] <= 0 else 'right'
    out = []
    for arm in (preferred, 'right' if preferred == 'left' else 'left'):
        base = np.array([.613,-.3593,.6163,.3392] if arm == 'left' else [.3814,-.6197,.3785,.572])
        w,x,y,z = base / np.linalg.norm(base)
        ang = math.atan2(minor[1], minor[0]) - math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z))
        angles = [0., ang, ang+math.pi] if ratio >= 1.35 else ([.58, -.58, 0.] if retry else [0., .65, -.65])
        tried = []
        for yaw in angles:
            if any(math.cos(yaw-old) > .999 for old in tried):
                continue
            tried.append(yaw)
            quat, tool = yaw_pose(base, yaw)
            wrist = tcp-.145*tool
            ap = wrist.copy()
            ap[2] = max(wrist[2]+.064, top-.145*tool[2]+.032, table+.249)
            ik = robot.check_ik(arm, wrist.tolist(), quat, details=True, kinematic=True)
            if not ik['ok']:
                continue
            aik = robot.check_ik(arm, ap.tolist(), quat, details=True, kinematic=True)
            if not aik['ok']:
                ap[2] = max(wrist[2]+.045, top-.145*tool[2]+.02)
                if not robot.check_ik(arm, ap.tolist(), quat, details=True, kinematic=True)['ok']:
                    continue
            lifts = []
            for dz in (.15, .126, .112):
                pos = (wrist + [0,0,dz]).tolist()
                if robot.check_ik(arm, pos, quat, details=True, kinematic=True)['ok']:
                    lifts.append(pos)
            if not lifts:
                continue
            mismatch = math.sin(yaw-ang)**2 if ratio >= 1.35 else (.16 if retry and yaw == 0. else .1*abs(yaw))
            score = 1.7*mismatch + .33*(arm != preferred) + .22*math.atan(float(ik['joint_cost'])) + .15*(len(lifts)<3)
            out.append((score, arm, wrist.tolist(), ap.tolist(), quat, lifts))
    return sorted(out, key=lambda p:p[0])


def policy(robot, memory):
    text = robot.instruction()
    pts, table = detect(robot, text, False)
    if pts is None:
        pts, table = detect(robot, text, True)
    if pts is None:
        return 'target_not_detected'
    z0 = float(np.median(pts[:, 2]))
    status = 'no_feasible_grasp'
    for attempt in range(2):
        if attempt and robot.remaining_steps() < 25:
            break
        tcp, minor, ratio, top = geometry(pts, table, attempt)
        poses = candidates(robot, tcp, minor, ratio, top, table, attempt)
        for _, arm, wrist, ap, quat, lifts in poses:
            if robot.remaining_steps() < 10:
                return status
            if not robot.move('approach', arm, ap, quat):
                status = 'approach_plan_rejected'
                continue
            robot.gripper(arm, 1)
            if not robot.move('contact', arm, wrist, quat):
                status = 'contact_plan_rejected'
                continue
            robot.preclose_servo(arm, wrist, quat, max_steps=8)
            robot.gripper(arm, 0)
            for lift in lifts:
                if robot.move('lift', arm, lift, quat):
                    break
            else:
                status = 'lift_plan_rejected'
                robot.gripper(arm, 1)
                break
            # If native success has not terminated execution, check for a partial lift or miss.
            seen, new_table = detect(robot, text, True)
            gain = None if seen is None else float(np.median(seen[:, 2])) - z0
            if gain is not None and gain >= .10:
                return 'program_complete'
            if gain is None or gain > .032:
                extra = [lift[0], lift[1], lift[2]+.048]
                if robot.remaining_steps() >= 6:
                    robot.move('lift', arm, extra, quat)
                return 'lift_attempt_complete'
            status = 'lift_not_verified'
            if attempt or robot.remaining_steps() < 25:
                return status
            robot.gripper(arm, 1)
            pts, table = seen, new_table
            break
        else:
            if attempt:
                return status
        if attempt == 0:
            seen, new_table = detect(robot, text, True)
            if seen is not None:
                pts, table = seen, new_table
    return status
