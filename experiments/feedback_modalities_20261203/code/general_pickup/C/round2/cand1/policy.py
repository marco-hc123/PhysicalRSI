import math
import numpy as np


def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()


def get_target(robot, again):
    obs = robot.observe_3d(reobserve=again)
    text = set(words(robot.instruction()))
    best = None
    rank = None
    for inst in obs.get('instances', []):
        cloud = np.asarray(inst.get('cloud', []), dtype=float)
        if cloud.ndim != 2 or cloud.shape[1] < 3:
            continue
        cloud = cloud[:, :3]
        cloud = cloud[np.all(np.isfinite(cloud), axis=1)]
        if len(cloud) < 3:
            continue
        name = set(words(inst.get('name', '')))
        cat = set(words(inst.get('category', '')))
        score = (len(text & (cat | name)), len(name & text))
        if best is None or score > rank:
            rank, best = score, cloud
    return best, float(obs['z_table'])


def thin_site(cloud, table, trial, ctr, major, minor, u, v, lo, length):
    # Score a band, not a single point: edges of cutouts can look like shafts
    # if we only test their transverse span at a single longitudinal station.
    half = float(np.clip(.095 * length, .005, .014))
    stations = []
    for f in np.linspace(.18, .82, 21):
        s = lo + f * length
        mask = np.abs(u - s) < half
        vv = v[mask]
        if len(vv) < 5:
            continue
        low, high = np.percentile(vv, [5, 95])
        w = high - low
        mid = .5 * (low + high)
        adjacent = v[np.abs(u-s) < half * 1.7]
        spread = np.percentile(adjacent, 94) - np.percentile(adjacent, 6)
        fill = np.mean(np.abs(vv-mid) <= max(.002, .29*w))
        cost = max(w, .009) + .55 * max(spread-w, 0.) + .022 * max(.45-fill, 0.)
        cost += .007 * abs(f-.5) + .8 * max(.006-w, 0.)
        stations.append((cost, s, mid))
    s, mid = float(np.median(u)), float(np.median(v))
    if stations:
        stations.sort()
        pick = stations[0]
        if trial % 2:
            alt = [t for t in stations if abs(t[1]-pick[1]) > .11*length]
            if alt:
                pick = alt[0]
        _, s, mid = pick
    site = ctr + s*major + mid*minor
    d = np.linalg.norm(cloud[:, :2] - site, axis=1)
    local = cloud[d <= max(.006, half), 2]
    if len(local) < 4:
        local = cloud[np.argsort(d)[:min(12, len(d))], 2]
    surface = np.percentile(local, 75)
    height = float(np.clip(surface - table - .001, .0045, .011))
    if trial == 1:
        height = max(.003, height-.002)
    return np.r_[site, table + height]


def grasp_site(cloud, table, trial):
    xy = cloud[:, :2]
    ctr = np.median(xy, axis=0)
    _, vec = np.linalg.eigh(np.cov(xy.T))
    major, minor = vec[:, 1], vec[:, 0]
    if major[np.argmax(np.abs(major))] < 0:
        major = -major
    u, v = (xy - ctr) @ major, (xy - ctr) @ minor
    lo, hi = np.percentile(u, [2, 98])
    length = hi - lo
    width = np.percentile(v, 98) - np.percentile(v, 2)
    height = np.percentile(cloud[:, 2], 98) - np.percentile(cloud[:, 2], 2)
    thin = (.03 < length < .19 and length > 1.4*max(width, .006) and height < .011 and np.percentile(cloud[:, 2], 90) < table+.025)
    if thin:
        return thin_site(cloud, table, trial, ctr, major, minor, u, v, lo, length), minor, True, True
    tool = length > 1.6 * max(width, .006) and (height < .075 or length > .19)
    oldz = float(np.clip(np.median(cloud[:, 2]) - .025, .785, .835))
    if not tool and trial == 0:
        return np.r_[ctr, oldz], minor, False, False
    site = ctr.copy()
    if tool:
        half = float(np.clip(.078 * length, .008, .017))
        stations = []
        for f in np.linspace(.13, .87, 23):
            s = lo + f * length
            mask = np.abs(u - s) < half
            if np.count_nonzero(mask) < max(6, min(20, int(.018 * len(u)))):
                continue
            vv = v[mask]
            low, high = np.percentile(vv, [5, 95])
            w = high - low
            mid = .5 * (low + high)
            local_widths = []
            for d in (-half, half):
                nei = v[np.abs(u - (s + d)) < half]
                if len(nei) >= 4:
                    local_widths.append(np.percentile(nei, 95) - np.percentile(nei, 5))
            broad = max([w] + local_widths)
            inside = np.mean(np.abs(vv - mid) <= max(.003, .32 * w))
            cost = max(w, .016) + .6 * max(0., broad - w) + .017 * abs(f - .5)
            cost += .9 * max(0., .012 - w) + .022 * max(0., .45 - inside)
            stations.append((cost, s, mid))
        if stations:
            stations.sort()
            first = stations[0]
            separated = [item for item in stations if abs(item[1] - first[1]) > min(.036, .13 * length)]
            _, s, mid = separated[0] if trial % 2 == 1 and separated else first
            site = ctr + major * s + minor * mid
    else:
        r = np.abs(u - (.5 * (lo + hi) + .19 * length)) < .015
        if r.sum() >= 8:
            site = ctr + np.median(u[r]) * major + np.median(v[r]) * minor
    dist = np.linalg.norm(xy - site, axis=1)
    nearest = cloud[dist <= .016, 2]
    if len(nearest) < 8:
        nearest = cloud[np.argsort(dist)[:min(20, len(dist))], 2]
    z = table + np.clip(.53 * (np.percentile(nearest, 90) - table), .017, .10)
    if trial:
        z -= .002
    return np.r_[site, z], minor, tool, False


def mul(q, r):
    a,b,c,d = q
    e,f,g,h = r
    return np.array([a*e-b*f-c*g-d*h, a*f+b*e+c*h-d*g, a*g-b*h+c*e+d*f, a*h+b*g-c*f+d*e])


def wrist(tcp, q):
    if q[0] < 0:
        q = -q
    a,b,c,d = q
    axis = np.array([1-2*(c*c+d*d), 2*(b*c+a*d), 2*(b*d-a*c)])
    return tcp - .145*axis, q.tolist()


def pose(arm, tcp, minor, align, extra, tilt):
    q = np.array([.613,-.3593,.6163,.3392] if arm == 'left' else [.3814,-.6197,.3785,.572])
    q /= np.linalg.norm(q)
    a,b,c,d = q
    ang = extra
    if align:
        ang += math.atan2(minor[1], minor[0]) - math.atan2(1-2*(b*b+d*d), 2*(b*c-a*d))
    q = mul([math.cos(ang/2), 0., 0., math.sin(ang/2)], q)
    if tilt:
        h = tcp[:2] - np.array([-.29 if arm == 'left' else .29, -.46])
        h /= max(1e-6, np.linalg.norm(h))
        k = math.sin(tilt/2)
        q = mul([math.cos(tilt/2), h[1]*k, -h[0]*k, 0.], q)
    return wrist(tcp, q)


def flat_pose(arm, tcp, minor, angle, tilt):
    # Rz(yaw) Ry(pitch) gives a horizontal local Y for every pitch.
    yaw = math.atan2(-minor[0], minor[1]) + angle
    head = np.array([math.cos(yaw), math.sin(yaw)])
    away = tcp[:2] - np.array([-.29 if arm == 'left' else .29, -.46])
    pitch = math.pi/2 - (tilt if np.dot(head, away) >= 0 else -tilt)
    q = mul([math.cos(yaw/2), 0., 0., math.sin(yaw/2)], [math.cos(pitch/2), 0., math.sin(pitch/2), 0.])
    return wrist(tcp, q)


def guided_contact(robot, tcp, minor, tool, trial, arms, flat=False):
    pi = math.pi
    align = tool or trial > 0
    fine = [0., pi] if align else [0., pi/2, -pi/2, pi]
    groups = [(fine, [.0, .32]), (fine, [.55, .72]), ([.48, -.48, pi+.48, pi-.48], [.20, .53]), ([pi/2, -pi/2], [.0, .50])]
    if flat:
        groups = [(fine, [0., .26, .41]), ([.22, -.22, pi+.22, pi-.22], [.30, .50]), (fine, [.57, .69]), ([.55, -.55, pi+.55, pi-.55], [.34, .55])]
    fallback = None
    for offsets, tilts in groups:
        candidates = []
        for ia, arm in enumerate(arms):
            for extra in offsets:
                for tilt in tilts:
                    if flat:
                        w, q = flat_pose(arm, tcp, minor, extra, tilt)
                    else:
                        w, q = pose(arm, tcp, minor, align, extra, tilt)
                    app = w.copy()
                    app[2] += (.052 if flat else (.065 if tilt < .5 else .050))
                    con = robot.check_ik(arm, w, q, details=True, kinematic=True)
                    if not con['ok']:
                        continue
                    ap = robot.check_ik(arm, app, q, details=True, kinematic=True)
                    if not ap['ok']:
                        continue
                    cost = .6*con['joint_cost'] + .4*ap['joint_cost'] + .45*ia + (.65 if flat else .28)*tilt
                    candidates.append((cost, arm, app, w, q))
        for _, arm, app, w, q in sorted(candidates, key=lambda t:t[0])[:8]:
            a = robot.check_ik(arm, app, q, details=True)
            if not a['ok']:
                continue
            if fallback is None:
                fallback = (arm, app, w, q)
            if not robot.check_ik(arm, w, q, start=a['end'], details=True)['ok']:
                continue
            if robot.remaining_steps() < 18:
                return None
            if robot.move('approach', arm, app, q):
                robot.gripper(arm, 1)
                if robot.move('contact', arm, w, q, slow=flat):
                    return arm, w, q
                robot.retreat_home(arm)
    if fallback is not None and robot.remaining_steps() >= 25:
        arm, app, w, q = fallback
        if robot.move('approach', arm, app, q):
            robot.gripper(arm, 1)
            if robot.move('contact', arm, w, q, slow=flat):
                return arm, w, q
            robot.retreat_home(arm)
    return None


def obtain_contact(robot, tcp, minor, tool, trial, flat):
    arms = ('left','right') if tcp[0] <= 0 else ('right','left')
    if flat and trial % 2 and abs(tcp[0]) < .16:
        arms = arms[::-1]
    if not tool and trial == 0:
        for arm in arms:
            w, q = pose(arm, tcp, minor, False, 0., 0.)
            app = w.copy()
            app[2] = max(1.02, w[2]+.06)
            if robot.move('approach', arm, app, q):
                robot.gripper(arm, 1)
                if robot.move('contact', arm, w, q):
                    return arm, w, q
                robot.retreat_home(arm)
    return guided_contact(robot, tcp, minor, tool, trial, arms, flat)


def lift(robot, arm, w, q):
    zs = list(dict.fromkeys(round(float(z),4) for z in [max(1.06,w[2]+.14), max(1.06,w[2]+.12), w[2]+.115]))
    inward = np.array([-.29 if arm == 'left' else .29, -.46]) - w[:2]
    inward /= max(.001, np.linalg.norm(inward))
    for back, z in [(0., h) for h in zs] + [(.045, w[2]+.14), (.08, w[2]+.125)]:
        if robot.remaining_steps() < 2:
            break
        xy = w[:2] + inward * back
        if robot.move('lift', arm, [*xy, z], q):
            if robot.opening(arm) > .025 and robot.remaining_steps() > 8:
                robot.move('lift', arm, [*(xy+.035*inward), z+.05], q, slow=True)
            return


def policy(robot, memory):
    for trial in range(3):
        if robot.remaining_steps() < 22:
            break
        cloud, table = get_target(robot, trial > 0)
        if cloud is None:
            if trial == 0:
                continue
            return 'target_not_detected'
        tcp, minor, tool, flat = grasp_site(cloud, table, trial)
        contact = obtain_contact(robot, tcp, minor, tool, trial, flat)
        if contact is None and flat and robot.remaining_steps() > 32:
            tcp = tcp.copy()
            tcp[2] += .004
            contact = obtain_contact(robot, tcp, minor, tool, trial, flat)
        if contact is None:
            continue
        arm, w, q = contact
        robot.preclose_servo(arm, w, q, max_steps=min(12 if flat else 8, max(1, robot.remaining_steps()-8)))
        robot.gripper(arm, 0)
        if flat and robot.opening(arm) < .012 and robot.remaining_steps() >= 35:
            lower = w.copy()
            lower[2] -= min(.005, max(0., tcp[2] - (table+.001)))
            if lower[2] < w[2]-.001 and robot.check_ik(arm, lower, q):
                robot.gripper(arm, 1)
                if robot.move('contact', arm, lower, q, slow=True):
                    w = lower
                    robot.preclose_servo(arm, w, q, max_steps=min(9, max(1, robot.remaining_steps()-8)))
                robot.gripper(arm, 0)
        loaded = not flat or robot.opening(arm) >= .012
        if (tool or trial) and loaded and robot.remaining_steps() > 16:
            robot.steady_close(arm)
        if loaded or trial == 2 or robot.remaining_steps() < 47:
            lift(robot, arm, w, q)
        if trial == 2 or robot.remaining_steps() < 47:
            break
        robot.gripper(arm, 1)
        if not robot.retreat_home(arm):
            break
    return 'attempts_complete'
