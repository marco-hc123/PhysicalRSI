import math
import numpy as np


def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()


def detect(obs, instruction):
    stop = {'pick','up','the','a','an','by','at','least','lift','cm','centimeters','please','object'}
    query = [w for w in words(instruction) if w not in stop and not w.isdigit()]
    best = None
    best_score = -1
    for obj in obs.get('instances', []):
        arr = np.asarray(obj.get('cloud', []), dtype=float)
        if arr.ndim != 2 or arr.shape[1] < 3:
            continue
        arr = arr[:, :3]
        arr = arr[np.isfinite(arr).all(axis=1)]
        if len(arr) < 3:
            continue
        label = set(words(obj.get('name','')) + words(obj.get('category','')))
        score = sum(1 for w in query if w in label) + (1 if query and query[-1] in label else 0)
        if score > best_score:
            best_score, best = score, arr
    return best


def table_height(obs):
    value = obs.get('z_table', .765)
    return float(value) if value is not None and np.isfinite(value) else .765


def surface_z(cloud, xy, table, attempt):
    d = np.linalg.norm(cloud[:, :2] - xy, axis=1)
    local = cloud[d <= .014, 2]
    if len(local) < 6:
        local = cloud[np.argsort(d)[:min(16, len(d))], 2]
    h = float(np.percentile(local, 85)) - table
    return table + float(np.clip(.53*h - .003*attempt, .009 - .002*min(1,attempt), .082))


def sites(cloud, text, table, attempt, last):
    xy = cloud[:, :2]
    med = np.median(xy, axis=0)
    lo, hi = np.percentile(xy, [1,99], axis=0)
    trimmed = np.clip(xy, lo, hi)
    origin = trimmed.mean(axis=0)
    vals, vec = np.linalg.eigh(np.cov(trimmed.T))
    major, minor = vec[:,1], vec[:,0]
    u = (xy-origin) @ major
    v = (xy-origin) @ minor
    ends = np.percentile(u, [1,99])
    length = float(ends[1]-ends[0])
    tool = any(w in words(text) for w in ('whisk','shovel','opener','spatula','brush','spoon','fork','screwdriver','ladle','hammer','wrench'))
    elongated = vals[1] > 2.8*max(1e-8, vals[0]) and length > .065
    sectional = tool or elongated
    base_z = float(np.clip(np.median(cloud[:,2])-.025, .785, .835))
    center_site = (med, base_z, minor, False)
    candidates = []
    half = float(np.clip(.075*length, .007, .015))
    for frac in (.50,.43,.57,.35,.65,.27,.73,.19,.81,.12,.88):
        a = ends[0] + frac*length
        mask = abs(u-a) <= half
        if mask.sum() < max(4, min(14, int(.006*len(cloud)))):
            continue
        us, vs = u[mask], v[mask]
        low, high = np.percentile(vs, [6,94])
        width = high-low
        mid = .5*(low+high)
        # Use the actual longitudinal support in the band, not an empty bin center.
        along = .5*(a+np.median(us))
        p = origin + along*major + mid*minor
        gap = np.min(np.linalg.norm(xy[mask]-p,axis=1))
        left, right = vs[us < a-.23*half], vs[us > a+.23*half]
        slope = 0.
        if min(len(left),len(right)) >= 4:
            slope = float(np.clip((np.median(right)-np.median(left))/max(.006,1.2*half),-.65,.65))
        close_axis = minor-slope*major
        close_axis = close_axis/np.linalg.norm(close_axis)
        # Within a handle-width band, favor leverage near the middle rather than the very thinnest tip.
        cost = 1.25*max(0.,width-.024) + .3*max(0.,.009-width) + .022*abs(frac-.5) + 1.5*gap
        if last is not None:
            cost += .018*max(0., 1.-np.linalg.norm(p-last)/.034)
        candidates.append((cost, (p,surface_z(cloud,p,table,attempt),close_axis,True)))
    result = []
    if not sectional and attempt == 0:
        result.append(center_site)
    for _, site in sorted(candidates, key=lambda item: item[0]):
        if all(np.linalg.norm(site[0]-s[0]) > max(.008,min(.025,.115*length)) for s in result):
            result.append(site)
            if len(result) >= 4:
                break
    if sectional:
        result.append((med,surface_z(cloud,med,table,attempt),minor,True))
    result.append(center_site)
    return result


def mul(q,r):
    a,b = q[0],q[1:]
    c,d = r[0],r[1:]
    return np.r_[a*c-np.dot(b,d), a*d+c*b+np.cross(b,d)]


def base_q(arm):
    q = np.array([.613,-.3593,.6163,.3392] if arm == 'left' else [.3814,-.6197,.3785,.572])
    return q/np.linalg.norm(q)


def config(arm,site,mode,yaw_id):
    xy,z,n,align = site
    q = base_q(arm)
    w,x,y,k = q
    direction = math.atan2(1-2*(x*x+k*k),2*(x*y-w*k))
    delta = (math.atan2(n[1],n[0])-direction+math.pi/2)%math.pi-math.pi/2 if align else 0.
    tilt = 0.
    if mode == 0:
        yaw = delta + yaw_id*math.pi
    elif mode == 1:
        yaw = (0.,delta+.40,delta-.40,math.pi/2)[yaw_id]
        z += .004 if align else 0.
    else:
        yaw = delta + (math.pi if yaw_id >= 2 else 0.)
        tilt = .28 if yaw_id % 2 == 0 else -.28
        z += .003
    q = mul(np.array([math.cos(yaw/2),0.,0.,math.sin(yaw/2)]),q)
    if tilt:
        q = mul(q,np.array([math.cos(tilt/2),0.,math.sin(tilt/2),0.]))
    q /= np.linalg.norm(q)
    if q[0] < 0:
        q = -q
    w,x,y,k = q
    forward = np.array([1-2*(y*y+k*k),2*(x*y+w*k),2*(x*k-w*y)])
    wrist = np.r_[xy,z]-.145*forward
    pre = wrist.copy()
    pre[2] = max(1.02,wrist[2]+.060) if mode == 0 else wrist[2]+.048
    return wrist.tolist(), q.tolist(), pre.tolist()


def approach(robot,choices):
    backup = None
    failures = 0
    for mode in range(3):
        subset = choices if mode == 0 else choices[:3]
        for site in subset:
            arms = ('left','right') if site[0][0] <= 0 else ('right','left')
            for yaw_id in range(2 if mode == 0 else 4):
                for arm in arms:
                    if robot.remaining_steps() < 13:
                        return None
                    wrist,q,pre = config(arm,site,mode,yaw_id)
                    if not robot.check_ik(arm,wrist,q,kinematic=True,details=True)['ok']:
                        continue
                    route = robot.check_ik(arm,pre,q,details=True)
                    if not route['ok']:
                        continue
                    if backup is None:
                        backup = (arm,wrist,q,pre,site[0])
                    if not robot.check_ik(arm,wrist,q,start=route['end'],details=True)['ok']:
                        continue
                    if robot.move('approach',arm,pre,q):
                        return arm,wrist,q,site[0]
                    failures += 1
                    if failures >= 6:
                        return None
    # Opening at the approach can change whether the descent works.
    if backup is not None and robot.remaining_steps() >= 24:
        arm,wrist,q,pre,p = backup
        if robot.move('approach',arm,pre,q):
            return arm,wrist,q,p
    return None


def policy(robot, memory):
    text = robot.instruction()
    obs = robot.observe_3d()
    cloud = detect(obs,text)
    if cloud is None:
        obs = robot.observe_3d(reobserve=True)
        cloud = detect(obs,text)
    if cloud is None:
        return 'target_not_detected'
    initial_z = float(np.median(cloud[:,2]))
    last = None
    for attempt in range(3):
        table = table_height(obs)
        picked = approach(robot,sites(cloud,text,table,attempt,last))
        if picked is None:
            return 'approach_plans_rejected'
        arm,wrist,q,last = picked
        robot.gripper(arm,1)
        contact = robot.move('contact',arm,wrist,q)
        if contact:
            robot.preclose_servo(arm,wrist,q,max_steps=8)
            robot.gripper(arm,0)
            if robot.remaining_steps() > 35:
                robot.steady_close(arm)
            lifted = False
            for z in (max(1.06,wrist[2]+.151),wrist[2]+.132,wrist[2]+.114):
                if robot.move('lift',arm,[wrist[0],wrist[1],z],q):
                    lifted = True
                    break
            if not lifted:
                return 'lift_plans_rejected'
            # Native success interrupts execution. If still running, distinguish a miss from a partial lift.
            obs = robot.observe_3d(reobserve=True)
            seen = detect(obs,text)
            if seen is None or np.median(seen[:,2]) > initial_z+.035:
                if robot.remaining_steps() > 6:
                    robot.move('lift',arm,[wrist[0],wrist[1],max(z+.045,wrist[2]+.178)],q)
                return 'lift_finished'
        if attempt == 2 or robot.remaining_steps() < 48:
            return 'grasp_unconfirmed' if contact else 'contact_plan_rejected'
        robot.gripper(arm,1)
        if not robot.retreat_home(arm):
            return 'retreat_rejected'
        obs = robot.observe_3d(reobserve=True)
        cloud = detect(obs,text)
        if cloud is None:
            return 'target_not_detected'
    return 'grasp_unconfirmed'
