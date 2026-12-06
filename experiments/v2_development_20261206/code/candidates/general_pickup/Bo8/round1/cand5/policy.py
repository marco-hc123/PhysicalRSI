import math
import numpy as np


def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()


def select(obs, instruction, prior=None):
    tokens = words(instruction)
    text = ' ' + ' '.join(tokens) + ' '
    ts = set(tokens)
    candidates = []
    for i, obj in enumerate(obs.get('instances', [])):
        cloud = np.asarray(obj.get('cloud', []), dtype=float)
        if cloud.ndim != 2 or cloud.shape[1] < 3:
            continue
        cloud = cloud[:, :3]
        cloud = cloud[np.isfinite(cloud).all(axis=1)]
        if not len(cloud):
            continue
        score = 0.0
        for key in ('category', 'name'):
            w = words(obj.get(key, ''))
            if not w:
                continue
            if ' ' + ' '.join(w) + ' ' in text:
                score += 5 + min(len(w), 4)
            score += sum(1.25 for t in set(w) & ts if t not in ('object', 'the', 'a'))
        center = np.median(cloud, axis=0)
        if prior is not None:
            name, xy = prior
            if name and obj.get('name') == name:
                score += 2
            proximity = -float(np.linalg.norm(center[:2]-xy))
        elif 'leftmost' in ts or ('left' in ts and 'arm' not in ts and 'right' not in ts):
            proximity = -center[0]
        elif 'rightmost' in ts or ('right' in ts and 'arm' not in ts and 'left' not in ts):
            proximity = center[0]
        else:
            proximity = 0
        candidates.append(((score, proximity, -i), obj, cloud))
    if not candidates:
        return None
    _, obj, cloud = max(candidates, key=lambda a: a[0])
    return obj, cloud


def geometry(cloud, table, retry, label):
    # Trim remote returns for the horizontal principal axes, then measure the
    # actual width in a slice instead of grasping a bounding-box corner.
    xy = cloud[:, :2]
    lo, hi = np.percentile(xy, [1, 99], axis=0)
    use = xy[np.all((xy >= lo) & (xy <= hi), axis=1)]
    if len(use) < 8:
        use = xy
    origin = np.mean(use, axis=0)
    cov = (use-origin).T @ (use-origin) / max(1, len(use))
    val, vec = np.linalg.eigh(cov)
    uv = (xy-origin) @ vec
    low, high = np.percentile(uv, [2, 98], axis=0)
    middle = (low + high) / 2
    length = high[1]-low[1]
    ratio = val[1]/max(val[0], 1e-9)
    choices = []
    for frac in (0, -.22, .22, -.32, .32):
        v = middle[1]+frac*length
        band = np.abs(uv[:, 1]-v) <= np.clip(length*.14, .009, .019)
        if band.sum() < min(12, max(1, len(xy)//12)):
            continue
        a, b = np.percentile(uv[band, 0], [4, 96])
        u = (a+b)*.5
        cost = 2*max(0., b-a-.076) + .055*abs(frac)
        if retry and length > .065:
            cost += .023 if frac == 0 else 0
        choices.append((cost, u, v, b-a))
    if choices:
        _, u, v, width = min(choices, key=lambda x:x[0])
    else:
        u, v = middle
        width = high[0]-low[0]
    rim = retry and width > .064 and any(w in label for w in ('bowl','mug','cup','tray','plate','basket','pot'))
    if rim:
        u += width*.45
    center = origin + vec @ np.array([u,v])
    if ratio < 1.35 and not retry and width < .076:
        center = .5*center + .5*np.median(xy, axis=0)
    d = np.linalg.norm(xy-center, axis=1)
    local = cloud[d <= .018, 2]
    if len(local) < 10:
        local = cloud[np.argsort(d)[:min(len(cloud), max(12, len(cloud)//20))], 2]
    top = float(np.percentile(local, 90))
    h = max(0., top-table)
    # Do not bury the palm in a tall object. On thin objects protect the
    # fingertips from the table, as in the parent's depth clamp.
    inset = np.clip(.48*h, .012, .047)
    if retry:
        inset = .022 if rim else min(.055, inset+.007)
    z = max(table + (.015 if retry else .018), top-inset)
    return np.r_[center, z], vec[:,0], ratio >= 1.4 or rim


def quat_yaw(base, a):
    w,x,y,z = base
    c,s = math.cos(a/2), math.sin(a/2)
    q = np.array([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    q /= np.linalg.norm(q)
    return (q if q[0] >= 0 else -q).tolist()


def poses(robot, arm, tcp, minor, align, retry):
    base = np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    base /= np.linalg.norm(base)
    w,x,y,z = base
    closing = math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z))
    delta = (math.atan2(minor[1],minor[0])-closing+math.pi/2)%math.pi-math.pi/2
    if align:
        angles = [(delta,0), (delta+math.pi,0), (.55*delta,1), (0.,2)]
    elif retry:
        angles = [(math.pi/2,0), (-math.pi/2,0), (0.,1)]
    else:
        angles = [(0.,0), (math.pi/2,1), (-math.pi/2,1)]
    result = []
    seen = set()
    for angle,rank in angles:
        q = quat_yaw(base,angle)
        ident = tuple(round(t,3) for t in q)
        if ident in seen:
            continue
        seen.add(ident)
        w,x,y,z = q
        approach_axis = np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])
        link = tcp-.145*approach_axis
        hover = link.copy(); hover[2] = max(1.02, link[2]+.066)
        ik = robot.check_ik(arm, link.tolist(), q, kinematic=True, details=True)
        if not ik['ok']:
            continue
        heights = []
        for h in (max(1.06,link[2]+.154), link[2]+.132, link[2]+.114):
            goal = [float(link[0]), float(link[1]), float(h)]
            if robot.check_ik(arm, goal, q, details=True, kinematic=True)['ok']:
                heights.append(goal)
        if heights:
            result.append((rank, float(ik['joint_cost']), arm, link.tolist(), hover.tolist(), q, heights))
    return sorted(result, key=lambda a:(a[0], a[1]))


def plans(robot, tcp, minor, align, retry):
    arms = ('left','right') if tcp[0] <= 0 else ('right','left')
    backup = []
    for arm in arms:
        for entry in poses(robot, arm, tcp, minor, align, retry):
            _, _, _, link, hover, q, _ = entry
            approach = robot.check_ik(arm, hover, q, details=True)
            if approach['ok']:
                contact = robot.check_ik(arm, link, q, start=approach['end'], details=True)
                if contact['ok']:
                    yield entry
                else:
                    backup.append(entry)
    # Runtime planning may find a route from the reached hover configuration
    # even if chaining the two hypothetical routes failed.
    yield from backup


def policy(robot, memory):
    instruction = robot.instruction()
    obs = robot.observe_3d()
    selected = select(obs, instruction)
    if selected is None:
        obs = robot.observe_3d(reobserve=True)
        selected = select(obs, instruction)
    if selected is None:
        return 'target_not_detected'
    obj, cloud = selected
    initial = np.median(cloud,axis=0)
    prior = (obj.get('name',''), initial[:2])
    for attempt in range(2):
        table = float(obs.get('z_table',.765))
        label = (str(obj.get('category',''))+' '+str(obj.get('name',''))).lower()
        tcp,minor,align = geometry(cloud,table,attempt != 0,label)
        reached = 0
        for _,_,arm,link,hover,q,heights in plans(robot,tcp,minor,align,attempt != 0):
            if robot.remaining_steps() < 12:
                return 'budget_low'
            if not robot.move('approach',arm,hover,q):
                continue
            robot.gripper(arm,1)
            reached += 1
            if robot.move('contact',arm,link,q):
                break
            if reached >= 3:
                return 'contact_plan_rejected'
        else:
            return 'no_reachable_grasp'
        robot.preclose_servo(arm,link,q,max_steps=8)
        robot.gripper(arm,0)
        if attempt and robot.remaining_steps() > 24:
            robot.steady_close(arm)
        for goal in heights:
            if robot.move('lift',arm,goal,q):
                break
        else:
            # Divide the lift if a single route was rejected.
            via = [link[0],link[1],link[2]+.055]
            if not robot.move('lift',arm,via,q) or not any(robot.move('lift',arm,g,q) for g in heights):
                return 'lift_plan_rejected'
        if attempt or robot.remaining_steps() < 40:
            return 'program_complete'
        obs = robot.observe_3d(reobserve=True)
        found = select(obs,instruction,prior)
        if found is None:
            return 'program_complete'
        obj, cloud = found
        change = np.median(cloud[:,2])-initial[2]
        if change > .04:
            if change < .105:
                extra = [link[0],link[1],heights[0][2]+.052]
                robot.move('lift',arm,extra,q)
            return 'program_complete'
        if prior[0] and obj.get('name') != prior[0]:
            return 'program_complete'
    return 'program_complete'
