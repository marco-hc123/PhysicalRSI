import math
import numpy as np


def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()


def get_target(robot, again):
    obs = robot.observe_3d(reobserve=again)
    text = set(words(robot.instruction()))
    best, rank = None, None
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


def coordinates(cloud):
    xy = cloud[:, :2]
    ctr = np.median(xy, axis=0)
    _, vec = np.linalg.eigh(np.cov(xy.T))
    major, minor = vec[:, 1], vec[:, 0]
    if major[np.argmax(np.abs(major))] < 0:
        major = -major
    u, v = (xy - ctr) @ major, (xy - ctr) @ minor
    return ctr, major, minor, u, v


def grasp_site(cloud, table, trial):
    ctr, major, minor, u, v = coordinates(cloud)
    lo, hi = np.percentile(u, [2, 98])
    length = hi - lo
    width = np.percentile(v, 98) - np.percentile(v, 2)
    height = np.percentile(cloud[:, 2], 98) - np.percentile(cloud[:, 2], 2)
    tool = length > 1.6 * max(width, .006) and (height < .075 or length > .19)
    oldz = float(np.clip(np.median(cloud[:, 2]) - .025, .785, .835))
    if not tool and trial == 0:
        return np.r_[ctr, oldz], minor, False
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
    dist = np.linalg.norm(cloud[:, :2] - site, axis=1)
    nearest = cloud[dist <= .016, 2]
    if len(nearest) < 8:
        nearest = cloud[np.argsort(dist)[:min(20, len(dist))], 2]
    top = float(np.percentile(nearest, 90))
    z = table + np.clip(.53 * (top - table), .017, .10) - (.002 if trial else 0.)
    return np.r_[site, z], minor, tool


def mul(q, r):
    a,b,c,d = q
    e,f,g,h = r
    return np.array([a*e-b*f-c*g-d*h, a*f+b*e+c*h-d*g, a*g-b*h+c*e+d*f, a*h+b*g-c*f+d*e])


def wrist(tcp, q):
    q = np.asarray(q, dtype=float)
    q = q / np.linalg.norm(q)
    if q[0] < 0:
        q = -q
    a,b,c,d = q
    axis = np.array([1-2*(c*c+d*d), 2*(b*c+a*d), 2*(b*d-a*c)])
    return tcp - .145 * axis, q.tolist()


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


def arm_order(tcp):
    return ('left', 'right') if tcp[0] <= 0 else ('right', 'left')


def guided_contact(robot, tcp, minor, tool, trial, arms):
    pi = math.pi
    align = tool or trial > 0
    fine = [0., pi] if align else [0., pi/2, -pi/2, pi]
    groups = [(fine, [.0, .32]), (fine, [.55, .72]), ([.48, -.48, pi+.48, pi-.48], [.20, .53]), ([pi/2, -pi/2], [.0, .50])]
    fallback = None
    for offsets, tilts in groups:
        candidates = []
        for ia, arm in enumerate(arms):
            for extra in offsets:
                for tilt in tilts:
                    w, q = pose(arm, tcp, minor, align, extra, tilt)
                    app = w.copy()
                    app[2] += .065 if tilt < .5 else .050
                    con = robot.check_ik(arm, w, q, details=True, kinematic=True)
                    if not con['ok']:
                        continue
                    ap = robot.check_ik(arm, app, q, details=True, kinematic=True)
                    if ap['ok']:
                        cost = .6*con['joint_cost'] + .4*ap['joint_cost'] + .45*ia + .28*tilt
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
                if robot.move('contact', arm, w, q):
                    return arm, w, q
                robot.retreat_home(arm)
    if fallback is not None and robot.remaining_steps() >= 25:
        arm, app, w, q = fallback
        if robot.move('approach', arm, app, q):
            robot.gripper(arm, 1)
            if robot.move('contact', arm, w, q):
                return arm, w, q
            robot.retreat_home(arm)
    return None


def obtain_contact(robot, tcp, minor, tool, trial):
    arms = arm_order(tcp)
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
    return guided_contact(robot, tcp, minor, tool, trial, arms)


def is_thin(cloud, table):
    low, high = np.percentile(cloud[:, 2], [2, 98])
    extent = np.linalg.norm(np.ptp(cloud[:, :2], axis=0))
    return len(cloud) >= 16 and high-low < .012 and table-.008 <= high <= table+.030 and .025 < extent < .16


def thin_site(cloud, table, trial):
    ctr, major, minor, u, v = coordinates(cloud)
    lo, hi = np.percentile(u, [1, 99])
    length = hi-lo
    half = float(np.clip(.09*length, .004, .009))
    options = []
    for f in np.linspace(.16, .84, 21):
        s = lo + f*length
        mask = np.abs(u-s) < half
        if mask.sum() < 6:
            continue
        vv = v[mask]
        l,r = np.percentile(vv, [4,96])
        mid, width = (l+r)*.5, r-l
        fill = np.mean(np.abs(vv-mid) <= max(.0025,.32*width))
        changes = []
        for shift in (-half, half):
            nb = v[np.abs(u-s-shift) < half]
            if len(nb) >= 4:
                changes.append(abs(np.ptp(np.percentile(nb, [4,96]))-width))
        cost = .7*abs(width-.015) + .45*max([0.] + changes) + .021*max(0., .55-fill) + .006*abs(f-.5)
        options.append((cost, s, mid))
    site = ctr
    if options:
        options.sort()
        first = options[0]
        # Try a different cross-section rather than repeatedly biting at a hole.
        alt = [o for o in options if abs(o[1]-first[1]) > .18*length]
        item = alt[0] if trial == 1 and alt else first
        site = ctr + item[1]*major + item[2]*minor
    ds = np.linalg.norm(cloud[:, :2]-site, axis=1)
    local = cloud[np.argsort(ds)[:max(6, min(24, len(ds)//10))], 2]
    top = np.percentile(local, 85)
    z = table + np.clip(top-table-.001, .0035, .010) - (.002 if trial else 0.)
    return np.r_[site,z], major, minor


def thin_contact(robot, tcp, major, minor, trial):
    yaw0 = math.atan2(major[1], major[0])
    arms = arm_order(tcp)
    if trial == 2:
        arms = arms[::-1]
    # Rx is unnecessary here: Rz(yaw) Ry(pitch) keeps the local y jaw axis level.
    for dz, offsets, tilts in [(0., [0.], [.12,.32,.50]), (0., [-.32,.32], [.32,.56]), (.004, [0.,.25,-.25], [.16,.40,.60])]:
        candidates = []
        target = tcp + np.array([0.,0.,dz])
        for ia, arm in enumerate(arms):
            out = target[:2] - np.array([-.29 if arm=='left' else .29, -.46])
            for delta in offsets:
                for flip in (0., math.pi):
                    yaw = yaw0 + delta + flip
                    cy, sy = math.cos(yaw/2), math.sin(yaw/2)
                    sign = 1. if np.dot(out,[math.cos(yaw),math.sin(yaw)]) >= 0 else -1.
                    for tilt in tilts:
                        p = .5*(math.pi/2 - sign*tilt)
                        cp, sp = math.cos(p), math.sin(p)
                        w, q = wrist(target, [cy*cp, -sy*sp, cy*sp, sy*cp])
                        app = w.copy()
                        app[2] += .052
                        c = robot.check_ik(arm, w, q, kinematic=True, details=True)
                        if not c['ok']:
                            continue
                        a = robot.check_ik(arm, app, q, kinematic=True, details=True)
                        if a['ok']:
                            cost = .65*c['joint_cost'] + .35*a['joint_cost'] + .38*ia + .55*tilt
                            candidates.append((cost,arm,app,w,q))
        for _, arm, app, w, q in sorted(candidates, key=lambda t:t[0])[:10]:
            if robot.remaining_steps() < 20:
                return None
            route = robot.check_ik(arm, app, q, details=True)
            if not route['ok'] or not robot.check_ik(arm, w, q, details=True, start=route['end'])['ok']:
                continue
            if robot.move('approach', arm, app, q):
                robot.gripper(arm, 1)
                if robot.move('contact', arm, w, q, slow=True):
                    return arm,w,q
                robot.retreat_home(arm)
    return guided_contact(robot, tcp + [0.,0.,.003], minor, True, trial, arms)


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


def thin_rebite(robot, arm, w, q, table, cloud, tcp):
    # Back away before opening. Keep this same-arm correction local so that a
    # failed empty pinch doesn't consume a second home-to-contact trajectory.
    a,b,c,d = q
    tipz = w[2] + .145*2*(b*d-a*c)
    lower = min(.006, max(0., tipz-table-.0005))
    new = w.copy()
    new[2] -= lower
    # Aim a few mm toward observed material near the bite if centered on a void.
    xy = cloud[:, :2]
    ds = np.linalg.norm(xy-tcp[:2], axis=1)
    nb = xy[np.argsort(ds)[:min(8,len(ds))]]
    shift = np.median(nb,axis=0)-tcp[:2]
    new[:2] += shift*min(1., .005/max(1e-6,np.linalg.norm(shift)))
    if np.linalg.norm(new-w) < .0015:
        return w
    app = w + np.array([0.,0.,.030])
    route = robot.check_ik(arm,app,q,details=True)
    if not route['ok'] or not robot.check_ik(arm,new,q,details=True,start=route['end'])['ok']:
        return w
    if not robot.move('approach',arm,app,q):
        return w
    robot.gripper(arm,1)
    if not robot.move('contact',arm,new,q,slow=True):
        return None
    robot.preclose_servo(arm,new,q,max_steps=min(10,max(1,robot.remaining_steps()-10)))
    robot.gripper(arm,0)
    return new


def policy(robot, memory):
    for trial in range(3):
        if robot.remaining_steps() < 22:
            break
        cloud, table = get_target(robot, trial > 0)
        if cloud is None:
            if trial == 0:
                continue
            return 'target_not_detected'
        thin = is_thin(cloud,table)
        if thin:
            tcp, major, minor = thin_site(cloud,table,trial)
            tool = True
            contact = thin_contact(robot,tcp,major,minor,trial)
        else:
            tcp, minor, tool = grasp_site(cloud,table,trial)
            contact = obtain_contact(robot,tcp,minor,tool,trial)
        if contact is None:
            continue
        arm, w, q = contact
        robot.preclose_servo(arm,w,q,max_steps=min(12 if thin else 8,max(1,robot.remaining_steps()-8)))
        robot.gripper(arm,0)
        if thin and robot.opening(arm) < .012 and robot.remaining_steps() > 44:
            w = thin_rebite(robot,arm,w,q,table,cloud,tcp)
        if w is not None:
            if (tool or trial) and robot.remaining_steps() > 16:
                robot.steady_close(arm)
            lift(robot,arm,w,q)
        if trial == 2 or robot.remaining_steps() < (37 if thin else 47):
            break
        robot.gripper(arm,1)
        if not robot.retreat_home(arm):
            break
    return 'attempts_complete'
