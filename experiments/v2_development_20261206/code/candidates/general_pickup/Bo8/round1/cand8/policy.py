import math
import numpy as np


def _words(text):
    s = ''.join(c.lower() if c.isalnum() else ' ' for c in str(text))
    return s.split()


def _choose(obs, instruction, prior=None):
    words = _words(instruction)
    phrase = ' ' + ' '.join(words) + ' '
    vocab = set(words)
    best = None
    bestkey = None
    for inst in obs.get('instances', []):
        pts = np.asarray(inst.get('cloud', []), dtype=float)
        if pts.ndim != 2 or pts.shape[1] < 3:
            continue
        pts = pts[:, :3]
        pts = pts[np.isfinite(pts).all(axis=1)]
        if len(pts) < 3:
            continue
        name = str(inst.get('name', ''))
        category = str(inst.get('category', ''))
        score = 0
        tokens = set()
        for label in (name, category):
            ws = [w for w in _words(label) if not w.isdigit()]
            tokens.update(ws)
            if ws and ' ' + ' '.join(ws) + ' ' in phrase:
                score = max(score, 3 + len(ws))
        score += 2 * len((vocab & tokens) - {'the', 'a', 'item', 'object'})
        mid = np.median(pts, axis=0)
        side = 0.
        if 'leftmost' in vocab or ' on the left ' in phrase:
            side = -mid[0]
        elif 'rightmost' in vocab or ' on the right ' in phrase:
            side = mid[0]
        if prior is None:
            key = (score, side)
        else:
            key = (score, int(name == prior[0]) + int(category == prior[1]), -np.linalg.norm(mid[:2]-prior[2][:2]), side)
        if bestkey is None or key > bestkey:
            bestkey, best = key, (pts, (name, category, mid))
    return best


def _matrix(q):
    w,x,y,z = np.array(q)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def _yaw(q, a):
    w,x,y,z = q
    c,s = math.cos(a/2),math.sin(a/2)
    v = np.array([c*w-s*z,c*x-s*y,c*y+s*x,c*z+s*w])
    v /= np.linalg.norm(v)
    return (v if v[0]>=0 else -v).tolist()


def _groups(pts, table, trial, last):
    xy = pts[:,:2]
    lo,hi = np.percentile(xy,[1,99],axis=0)
    keep = ((xy >= lo-.002) & (xy <= hi+.002)).all(axis=1)
    if keep.sum() >= 20:
        pts,xy = pts[keep],xy[keep]
    origin = xy.mean(axis=0)
    d = xy-origin
    vals,axes = np.linalg.eigh(d.T @ d / len(xy))
    u,v = axes[:,1],axes[:,0]
    x,y = d@u,d@v
    xlo,xhi = np.percentile(x,[3,97])
    med = np.median(xy,axis=0)
    sites = []
    for f in (.5,.33,.67,.19,.81):
        cx = xlo+f*(xhi-xlo)
        near = abs(x-cx) < max(.012,min(.023,.17*(xhi-xlo)))
        if near.sum() < 5:
            continue
        cy = np.percentile(y[near],[4,96]).mean()
        sites.append((origin+cx*u+cy*v,abs(f-.5)*.68))
    sites.append((med, .08 if trial==0 else .015))
    bases = {'left':[.613,-.3593,.6163,.3392], 'right':[.3814,-.6197,.3785,.572]}
    groups = []
    for center,offset in sites:
        dist = np.linalg.norm(xy-center,axis=1)
        near = dist <= .021
        if near.sum() < 10:
            near = dist <= max(.028,np.percentile(dist,12))
        top = float(np.percentile(pts[near,2] if near.any() else pts[:,2],90))
        h = max(.008,top-table)
        bite = max(.016,.54*h,h-.041)
        if trial:
            bite = max(.012,bite-(.006 if trial==1 else .003))
        tcp = np.r_[center,table+bite]
        for arm,base in bases.items():
            b = _matrix(base)
            default = math.atan2(b[1,1],b[0,1])
            delta = (math.atan2(v[1],v[0])-default+math.pi/2)%math.pi-math.pi/2
            dirs = [(0.,False)]
            if vals[1] > 1.32*max(vals[0],1e-10) and abs(delta)>.06:
                dirs.append((delta,True))
            elif trial:
                dirs.append((math.pi/2,True))
            for angle,aligned in dirs:
                heading = default+angle
                close = np.array([math.cos(heading),math.sin(heading)])
                along = np.array([-close[1],close[0]])
                rel = xy-center
                strip = abs(rel@along) < .016
                lateral = rel@close
                if strip.sum() >= 8:
                    lateral = lateral[strip]
                low,high = np.percentile(lateral,[3,97])
                width = high-low
                cost = offset + 1.35*width + 20*max(0.,width-.071) + 3*abs(low+high)/2
                if vals[1] > 1.55*max(vals[0],1e-10):
                    cost += .14*abs(float(close@u))
                cost += .10 * ((arm=='left') != (center[0]<=0)) + .012 * aligned
                if last is not None:
                    dist0 = np.linalg.norm(center-last[0])
                    cost += .13 * math.exp(-(dist0/.014)**2) * abs(math.cos(heading-last[1]))**4
                qs = [_yaw(base,angle)]
                if aligned:
                    qs.append(_yaw(base,angle+math.pi))
                groups.append((cost,arm,tcp,qs,heading,top))
    return sorted(groups,key=lambda item:item[0])


def _poses(robot, groups, table):
    backup = []
    tested = set()
    checked = 0
    for cost,arm,tcp,quats,heading,top in groups:
        key = (arm,tuple(np.round(tcp/.004).astype(int)),round(heading,2))
        if key in tested:
            continue
        tested.add(key)
        options = []
        for quat in quats:
            wrist = tcp-.145*_matrix(quat)[:,0]
            kin = robot.check_ik(arm,wrist.tolist(),quat,kinematic=True,details=True)
            if kin['ok']:
                options.append((kin['joint_cost'],wrist,quat))
        for _,wrist,quat in sorted(options,key=lambda opt:opt[0]):
            w = wrist.tolist()
            above = [*w[:2],max(table+.255,w[2]+.065,top+.158)]
            zs = list(dict.fromkeys(round(z,4) for z in (max(table+.295,w[2]+.153),w[2]+.133,w[2]+.115)))
            lifts = [[*w[:2],z] for z in zs if robot.check_ik(arm,[*w[:2],z],quat,kinematic=True,details=True)['ok']]
            if not lifts:
                continue
            pose = (arm,w,quat,above,lifts,tcp[:2],heading)
            checked += 1
            app = robot.check_ik(arm,above,quat,details=True)
            if app['ok']:
                con = robot.check_ik(arm,w,quat,start=app['end'],details=True)
                if con['ok']:
                    for j,lift in enumerate(lifts):
                        if robot.check_ik(arm,lift,quat,start=con['end'],details=True)['ok']:
                            lifts.insert(0,lifts.pop(j))
                            yield pose
                            break
                    else:
                        backup.append(pose)
                else:
                    backup.append(pose)
            if checked>=12 and backup:
                yield backup.pop(0)
                checked = 0
    for pose in backup:
        yield pose


def policy(robot, memory):
    instruction = robot.instruction()
    obs = robot.observe_3d()
    selected = _choose(obs,instruction)
    if selected is None:
        obs = robot.observe_3d(reobserve=True)
        selected = _choose(obs,instruction)
    if selected is None:
        return 'target_not_detected'
    initial = selected[1]
    last = None
    for trial in range(3):
        pts,ident = selected
        table = float(obs.get('z_table',.765))
        if not np.isfinite(table):
            table = .765
        used = 0
        contacted = False
        for arm,w,q,above,lifts,center,heading in _poses(robot,_groups(pts,table,trial,last),table):
            if used>=5 or robot.remaining_steps()<4:
                break
            used += 1
            if not robot.move('approach',arm,above,q):
                continue
            robot.gripper(arm,1)
            if not robot.move('contact',arm,w,q):
                robot.retreat_home(arm)
                continue
            contacted = True
            robot.preclose_servo(arm,w,q,max_steps=8)
            robot.gripper(arm,0)
            last = (center,heading)
            for lift in lifts:
                if robot.move('lift',arm,lift,q):
                    break
            else:
                return 'lift_plans_rejected'
            break
        if not contacted:
            return 'no_reachable_grasp'
        if trial==2 or robot.remaining_steps()<24:
            return 'program_complete'
        obs = robot.observe_3d(reobserve=True)
        selected = _choose(obs,instruction,ident)
        if selected is None or selected[1][:2] != ident[:2]:
            return 'program_complete'
        now = selected[1][2]
        if now[2] > initial[2][2]+.035:
            if now[2] < initial[2][2]+.104:
                higher = [lift[0],lift[1],lift[2]+.065]
                if robot.check_ik(arm,higher,q):
                    robot.move('lift',arm,higher,q)
            return 'program_complete'
        if np.linalg.norm(now[:2]-ident[2][:2])>.15:
            return 'program_complete'
        robot.gripper(arm,1)
        if not robot.retreat_home(arm):
            return 'retreat_plan_rejected'
        obs = robot.observe_3d(reobserve=True)
        selected = _choose(obs,instruction,selected[1])
        if selected is None or selected[1][:2]!=ident[:2]:
            return 'target_not_detected'
    return 'program_complete'
