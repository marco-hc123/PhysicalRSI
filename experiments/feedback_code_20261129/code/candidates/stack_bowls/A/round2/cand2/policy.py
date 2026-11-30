import math
import numpy as np


def quat(m):
    # Matrix columns are the desired link axes in world coordinates.
    tr = np.trace(m)
    if tr > 0:
        s = 2 * math.sqrt(1 + tr)
        q = [s/4, (m[2,1]-m[1,2])/s, (m[0,2]-m[2,0])/s, (m[1,0]-m[0,1])/s]
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i+1)%3, (i+2)%3
        s = 2 * math.sqrt(max(1.e-12, 1+m[i,i]-m[j,j]-m[k,k]))
        q = np.zeros(4)
        q[0] = (m[k,j]-m[j,k])/s
        q[i+1], q[j+1], q[k+1] = s/4, (m[i,j]+m[j,i])/s, (m[i,k]+m[k,i])/s
    q = np.asarray(q)/np.linalg.norm(q)
    return (q if q[0] >= 0 else -q).tolist()


def rz(a):
    a = math.radians(a)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])


def measure(b, table):
    p = np.asarray(b['p'], dtype=float).reshape(-1)[:3]
    c = p[:2].copy()
    rr = b.get('radius')
    rad = float(rr) if rr is not None and np.size(rr) == 1 else 0.
    prior = .028 <= rad <= .14
    top = p[2]
    pts = np.asarray(b.get('cloud', []), dtype=float).reshape(-1,3)
    pts = pts[np.isfinite(pts).all(axis=1)]
    pts = pts[(pts[:,2] > table+.006) & (pts[:,2] < table+.28)]
    if prior:
        pts = pts[np.linalg.norm(pts[:,:2]-c,axis=1) < 1.38*rad+.008]
    if len(pts) >= 16:
        top = np.percentile(pts[:,2], 97)
        rim = pts[(pts[:,2] >= top-.008) & (pts[:,2] <= top+.006), :2]
        if len(rim) >= 12:
            # Fit only the high band, not the asymmetric visible side of the bowl.
            u = rim-c
            a = np.column_stack((2*u, np.ones(len(u))))
            sol = np.linalg.lstsq(a, (u*u).sum(1), rcond=None)[0]
            offset = sol[:2]
            rfit = np.percentile(np.linalg.norm(u-offset,axis=1), 67)
            residual = np.median(abs(np.linalg.norm(u-offset,axis=1)-rfit))
            if .026 < rfit < .135 and np.linalg.norm(offset) < (.023 if prior else .043) and residual < .006 and (not prior or abs(rad-rfit) < .019):
                c += (.68 if prior else .92)*offset
                rad = .32*rad+.68*rfit if prior else rfit
                prior = True
        if not prior:
            rad = np.percentile(np.linalg.norm(pts[:,:2]-c,axis=1), 94)
    if not np.isfinite(rad) or rad < .023 or rad > .15:
        rad = .055
    if not np.isfinite(top) or top < table+.017:
        top = table+.054
    return {'c':c, 'r':float(np.clip(rad,.025,.14)), 'z':float(top)}


def look(robot, again):
    obs = robot.observe_3d(reobserve=again)
    ins = obs['instances']
    explicit = [b for b in ins if 'bowl' in (str(b.get('category',''))+' '+str(b.get('name',''))).lower()]
    if len(explicit) >= 2:
        ins = explicit
    return [measure(b,obs['z_table']) for b in ins], float(obs['z_table'])


def kin(robot, arm, p, q):
    return robot.check_ik(arm,p.tolist(),q,kinematic=True,details=True)['ok']


def route(robot, arm, p, q, start=None):
    if start is None:
        return robot.check_ik(arm,p.tolist(),q,details=True)
    return robot.check_ik(arm,p.tolist(),q,details=True,start=start)


def go(robot, label, arm, p, q):
    return robot.move(label,arm,p.tolist(),q)


def pickup(s, arm, index, attempt):
    # sign selects the wall on the opposite side without requiring a half-turn of the wrist.
    patterns = [(0,1,10),(0,-1,6),(31,1,14),(-32,1,14),(30,-1,10),(-34,-1,10),(0,1,27),(61,1,16),(-64,1,14),(63,-1,13),(-64,-1,18),(0,1,0),(89,-1,15),(-86,1,24)]
    off, sign, tilt = patterns[index]
    yaw = math.radians((149 if arm=='left' else -155)+off)
    finger_y = np.array([math.cos(yaw),math.sin(yaw)])
    polarity = sign*(1 if arm=='left' else -1)
    radial = polarity*finger_y
    tilt = math.radians(tilt)
    x = np.r_[-math.sin(tilt)*radial,-math.cos(tilt)]
    y = np.r_[math.cos(tilt)*finger_y,-polarity*math.sin(tilt)]
    rot = np.column_stack((x,y,np.cross(x,y)))
    dep = [.011,.016,.009,.019][attempt%4]
    inset = [.003,.006,.001,.007][attempt%4]
    tcp = np.r_[s['c']+(s['r']-inset)*radial, s['z']-dep]
    w = tcp-.145*x
    return w, rot, quat(rot)


def delivery(robot, arm, s, tower, table, w, rot, start, omit=()):
    height = np.clip(s['z']-table,.032,.115)
    first_gap = float(np.clip(.58*height,.030,.055))
    offset = w-np.r_[s['c'],s['z']]
    # A shallow hover is useful at the far edge of the workspace. Change yaw
    # about the carried bowl's axis, not about the wrist location.
    for mode in (0,1,2):
        gap = (first_gap,max(.026,first_gap-.009),first_gap+.015)[mode]
        lift = (max(.027,height+.014-gap),max(.018,height+.004-gap),.024)[mode]
        for angle in (0,30,-30,60,-60,90,-90,135,-135,180):
            if (mode,angle) in omit:
                continue
            yaw = rz(angle)
            dq = quat(yaw@rot)
            drop = np.r_[tower['c'],tower['z']+gap]+yaw@offset
            above = drop+[0,0,lift]
            if not kin(robot,arm,above,dq) or not kin(robot,arm,drop,dq):
                continue
            h = route(robot,arm,above,dq,start)
            if h['ok'] and route(robot,arm,drop,dq,h['end'])['ok']:
                return above,drop,dq,(mode,angle)
    return None


def plan(robot,s,tower,table,attempt,used):
    preference = sorted(('left','right'),key=lambda a:(-1 if a=='left' else 1)*(-s['c'][0]-.40*tower['c'][0]))
    h = np.clip(s['z']-table+.019,.058,.10)
    for group in ((0,1,2,3),(4,5,6,7,8),(9,10,11,12,13)):
        for arm in preference:
            for idx in group:
                if (arm,idx) in used:
                    continue
                w,rot,q = pickup(s,arm,idx,attempt)
                if not kin(robot,arm,w,q):
                    continue
                for rise in (h,max(.041,h-.023)):
                    high = w+[0,0,rise]
                    if not kin(robot,arm,high,q):
                        continue
                    a = route(robot,arm,high,q)
                    if not a['ok']:
                        continue
                    b = route(robot,arm,w,q,a['end'])
                    if not b['ok']:
                        continue
                    back = route(robot,arm,high,q,b['end'])
                    if not back['ok']:
                        continue
                    dest = delivery(robot,arm,s,tower,table,w,rot,back['end'])
                    if dest is not None:
                        return arm,idx,w,rot,q,high,dest
                    # Another start altitude won't fix a kinematically unreachable drop.
                    break
    return None


def clear_home(robot,arm,high,q):
    go(robot,'open_clearance',arm,high,q)
    return robot.retreat_home(arm)


def execute(robot,s,tower,table,pr):
    arm,idx,w,rot,q,high,dest = pr
    robot.gripper(arm,1)
    if not go(robot,'rim_hover',arm,high,q) or not go(robot,'rim_contact',arm,w,q):
        return 'miss' if robot.retreat_home(arm) else 'stop'
    robot.gripper(arm,0)
    robot.step_joint_delta(arm,[0]*6)
    if not go(robot,'upright_lift',arm,high,q):
        if not go(robot,'lower_at_source',arm,w,q):
            return 'stop'
        robot.gripper(arm,1)
        return 'miss' if clear_home(robot,arm,high,q) else 'stop'
    omit = set()
    for trial in range(4):
        hover,drop,dq,key = dest
        if go(robot,'tower_hover',arm,hover,dq) and go(robot,'tower_lower',arm,drop,dq):
            robot.step_joint_delta(arm,[0]*6)
            robot.gripper(arm,1)
            robot.step_joint_delta(arm,[0]*6)
            return 'placed' if clear_home(robot,arm,hover,dq) else 'stop'
        omit.add(key)
        if robot.remaining_steps() < 85:
            break
        dest = delivery(robot,arm,s,tower,table,w,rot,None,omit)
        if dest is None:
            break
    if go(robot,'return_over_source',arm,high,q) and go(robot,'replace_at_source',arm,w,q):
        robot.gripper(arm,1)
        return 'miss' if clear_home(robot,arm,high,q) else 'stop'
    return 'stop'


def dist(a,b):
    return float(np.linalg.norm(a['c']-b['c']))


def policy(robot,memory):
    objs,table = look(robot,False)
    if len(objs)!=3:
        fresh,t = look(robot,True)
        if len(fresh)>=len(objs):
            objs,table = fresh,t
    if len(objs)<2:
        return 'insufficient_visible_rims'
    if len(objs)>3:
        objs = sorted(objs,key=lambda b:abs(b['r']-.058))[:3]
    maxr = max(o['r'] for o in objs)
    order = sorted(range(len(objs)),key=lambda i:abs(objs[i]['c'][0])+.30*max(dist(objs[i],o) for o in objs)+3.5*max(0,maxr-objs[i]['r']-.007))
    for base in order:
        tower = dict(objs[base])
        anchor = tower['c'].copy()
        pending = [i for i in range(len(objs)) if i!=base and dist(tower,objs[i])>.035]
        pending.sort(key=lambda i:(-round(objs[i]['r']/.014), dist(tower,objs[i])))
        used = {i:set() for i in pending}
        attempts = {i:0 for i in pending}
        committed = False
        while pending and robot.remaining_steps()>=105:
            choice = None
            for i in pending:
                if attempts[i]>=4:
                    continue
                pr = plan(robot,objs[i],tower,table,attempts[i],used[i])
                if pr is not None:
                    choice = i,pr
                    break
            if choice is None:
                break
            i,pr = choice
            s = objs[i]
            used[i].add((pr[0],pr[1]))
            attempts[i] += 1
            result = execute(robot,s,tower,table,pr)
            if result=='stop':
                return 'motion_recovery_limited'
            fresh,_ = look(robot,True)
            near = [o for o in fresh if np.linalg.norm(o['c']-anchor)<max(.043,.65*tower['r'])]
            away = [o for o in fresh if not any(o is n for n in near)]
            # Reserve detections belonging to untouched bowls before looking for a miss.
            for j in pending:
                if j==i or not away:
                    continue
                k = min(range(len(away)),key=lambda k:dist(away[k],objs[j]))
                if dist(away[k],objs[j])<.065:
                    objs[j] = away.pop(k)
            rem = min(away,key=lambda o:dist(o,s)) if away else None
            if rem is not None and (dist(rem,s)<.11 or (len(away)==1 and len(near)>0)):
                objs[i] = rem
            elif result=='placed':
                pending.remove(i)
                committed = True
                if near:
                    n = max(near,key=lambda o:o['z'])
                    tower['z'] = max(tower['z']+.005,n['z'])
                    delta = n['c']-anchor
                    tower['c'] = anchor+delta*min(.75,.012/max(1.e-8,np.linalg.norm(delta)))
                else:
                    tower['z'] += .018
            if i in pending:
                pending.remove(i)
                pending.append(i)
        if not pending:
            return 'stack_transfers_complete'
        if committed or robot.remaining_steps()<105:
            break
    return 'no_further_planned_transfer'
