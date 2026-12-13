import math
import numpy as np


def unit(x):
    x = np.asarray(x, dtype=float)
    return x / max(1.e-12, float(np.linalg.norm(x)))


def tokens(s):
    return set(''.join(ch if ch.isalnum() else ' ' for ch in str(s).lower()).split())


def select(instances, lex):
    wanted = lex - set('pick up the a by cm 10 object'.split())
    def score(o):
        return 2*len(wanted & tokens(o.get('name',''))) + len(wanted & tokens(o.get('category','')))
    return max((o for o in instances if o.get('cloud') is not None and len(o['cloud']) >= 3), key=score, default=None)


def component(c):
    cells, inv, counts = np.unique(np.floor(c[:,:2]/.010).astype(int), axis=0, return_inverse=True, return_counts=True)
    ids = {tuple(p):i for i,p in enumerate(cells)}
    seen = set(); best = []; mass = 0
    for i in range(len(cells)):
        if i in seen:
            continue
        group = [i]; seen.add(i)
        for k in group:
            x,y = cells[k]
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    j = ids.get((x+dx,y+dy),-1)
                    if j >= 0 and j not in seen:
                        seen.add(j); group.append(j)
        m = counts[group].sum()
        if m > mass:
            mass,best = m,group
    return c[np.isin(inv,best)] if mass >= max(20,.30*len(c)) else c


def frame(xy):
    o = xy.mean(axis=0); r = xy-o
    _,v = np.linalg.eigh(r.T @ r)
    return o,v[:,1],v[:,0]


def proposals(raw, table, lex):
    pan = bool(lex & set('pan saucepan skillet ladle'.split()))
    vessel = bool(lex & set('cup trophy bowl mug goblet glass vase pot bucket pan saucepan skillet'.split()))
    inside = raw[(raw[:,2]>=table-.012) & (raw[:,2]<table+.55)]
    c = component(inside if len(inside)>=15 else raw)
    raised = c[c[:,2]>table+.005]
    if np.percentile(c[:,2],96)>table+.030 and len(raised)>=max(24,.40*len(c)):
        c = component(raised)
    _,ids = np.unique(np.floor(c/[.004,.004,.007]).astype(int),axis=0,return_index=True)
    g = c[ids] if len(c)>=60 and len(ids)>=35 else c
    o,L,N = frame(g[:,:2]); uv = (g[:,:2]-o) @ np.column_stack((L,N))
    length,width = np.diff(np.percentile(uv,[2,98],axis=0),axis=0)[0]
    tall = np.percentile(c[:,2],94)-table; thin = tall<.013
    med = np.median(raw,axis=0); ctr = np.median(c[:,:2],axis=0); items = []
    def add(loss,xy,z,n,kind):
        around = c[np.linalg.norm(c[:,:2]-xy,axis=1)<.065,2]
        clear = np.percentile(around,97) if len(around)>=5 else z+.015
        items.append((float(loss),np.array([xy[0],xy[1],z]),n,kind,clear))
    # A hand-sized low piece or a compact upright body admits a centered enclosure.
    compact = length<.19 and width<.14 and (tall<.058 or (.55*length<tall<.135 and length<.14))
    central = compact and not vessel and not thin
    def depth(top,w):
        if thin:
            return np.clip(top-.0015,table+.0015,table+.0055)
        return max(table+.013,top-np.clip(.009+.24*w,.012,.031))
    zmed = depth(med[2],width) if thin else np.clip(med[2]-.025,table+.020,table+.070)
    add(-1. if central else .64,med[:2],zmed,None,'center')
    def slices(points,bias,cap):
        origin,along,across = frame(points[:,:2]); r = points[:,:2]-origin
        a = r @ along; b = r @ across; lo,hi = np.percentile(a,[1.5,98.5]); size = hi-lo
        band = np.clip(size*.09,.008,.017)
        def section(at):
            mask = np.abs(a-at)<=band
            if mask.sum()<4:
                return None
            bl,bh = np.percentile(b[mask],[4,96]); return (bl+bh)*.5,bh-bl,mask
        for f in (.50,.42,.58,.33,.67,.24,.76,.16,.84,.11,.89):
            at = lo+f*size
            trio = [section(at+d) for d in (0,-band,band)]
            if any(s is None for s in trio):
                continue
            (mid,w,mask),left,right = trio
            slope = np.clip((right[0]-left[0])/(2*band),-.75,.75)
            xy = origin+at*along+mid*across
            dist = np.linalg.norm(c[:,:2]-xy,axis=1)
            near = c[dist<np.clip(w*.55,.018,.037),2]; heights = points[mask,2]
            top = np.percentile(near,89) if len(near)>=7 else np.percentile(heights,85)
            if cap:
                top = max(top,np.percentile(heights,75))
            target_width = .014 if thin else .026
            loss = bias + 6.5*abs(w-target_width) + 22*max(0,w-.061) + .32*abs(f-.5)
            loss += 5.5*(abs(w-left[1])+abs(w-right[1])) + .09*abs(slope)
            loss += .09*(min(f,1-f)<.15) + .13*(mask.sum()<8) + 10*max(0,.009-w) + .35*(len(near)<4)
            if thin:
                loss += 22*min(.018,float(dist.min())) + 1.4*(xy[1]-ctr[1])
            add(loss,xy,depth(top,w),unit(across-slope*along),'slice')
    slices(g,0.,False)
    cap = g[g[:,2]>=np.percentile(g[:,2],97)-.028]
    if tall>.070 and len(cap)>=25:
        slices(cap,.17 if pan else .02,True)
    lip = c[c[:,2]>=np.percentile(c[:,2],97.5)-.023]
    if vessel and len(lip)>=15:
        center = np.percentile(lip[:,:2],[4,96],axis=0).mean(axis=0); rel = lip[:,:2]-center
        for i in range(12):
            t = i*math.pi/6; n = np.array([math.cos(t),math.sin(t)]); tangent = np.array([-n[1],n[0]])
            radial,lat = rel @ n,rel @ tangent
            front = (abs(lat)<.019) & (radial>.013)
            if front.sum()<4:
                continue
            r = np.percentile(radial[front],84); edge = front & (radial>=r-.009)
            if edge.sum()<2:
                continue
            xy = center+n*r+tangent*np.median(lat[edge]); top = np.percentile(lip[edge,2],83)
            loss = (.31 if pan else -.38) + .08*n[1] + .09*(front.sum()<10) + 1.5*abs(r-.05)
            add(loss,xy,max(table+.013,top-.019),n,'lip')
    middle = np.percentile(c[:,2],83)
    add(.44,ctr,depth(middle,width) if thin else max(table+.013,middle-.018),N,'middle')
    return sorted(items,key=lambda s:s[0]),ctr,thin


def mul(a,b):
    w,x,y,z = a; v,i,j,k = b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j-x*k+y*v+z*i,w*k+x*j-y*i+z*v])


def wrist(tcp,q):
    w,x,y,z = q
    return tcp-.145*np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])


def shoulder(arm):
    return np.array([-.32 if arm=='left' else .32,-.48])


def lift_targets(w,arm,center):
    back = unit(shoulder(arm)-w[:2]); targets = []
    for dz,shift in ((.14 if center else .158,0.),(.12 if center else .132,0.),(.112,.040),(.124,.082)):
        xy = w[:2]+shift*back; z = max(1.06,w[2]+dz) if center else w[2]+dz
        targets.append([float(xy[0]),float(xy[1]),float(z)])
    return targets


def distinct(items,thin):
    chosen = []; keys = []
    for item in items:
        _,p,n,_,_ = item; v = np.zeros(2) if n is None else n
        if any(np.linalg.norm(p[:2]-s[:2])<(.010 if thin else .022) and abs(p[2]-s[2])<.018 and min(np.linalg.norm(v-m),np.linalg.norm(v+m))<.47 for s,m in keys):
            continue
        keys.append((p,v)); chosen.append(item)
        if len(chosen)>=7:
            break
    return chosen


def configurations(robot,item,ctr,tilt,loose,tried):
    _,tcp,n,kind,clear = item; options = []
    for side,arm in enumerate(('left','right') if tcp[0]<=0 else ('right','left')):
        base = unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572]); w,x,y,z = base
        yaw = 0. if n is None else math.atan2(n[1],n[0])-math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))
        forward = unit(tcp[:2]-shoulder(arm)); s = math.sin(tilt/2)
        pitch = [math.cos(tilt/2),forward[1]*s,-forward[0]*s,0.]
        angles = (yaw,yaw+math.pi) if not loose else (yaw+.48,yaw+math.pi-.48,0.,math.pi)
        if n is None and tilt==0.:
            angles = (0.,)
        for angle in angles:
            q = unit(mul(pitch,mul([math.cos(angle/2),0.,0.,math.sin(angle/2)],base)))
            if q[0]<0.:
                q = -q
            if any(a==arm and np.linalg.norm(tcp[:2]-ctr-r)<.014 and abs(np.dot(q,b))>.982 for a,r,b in tried):
                continue
            pos = wrist(tcp,q); quat = q.tolist()
            ik = robot.check_ik(arm,pos.tolist(),quat,details=True,kinematic=True)
            if not ik['ok']:
                continue
            goals = lift_targets(pos,arm,kind=='center')
            # A good contact IK alone can strand a closed hand at full extension. Prefer
            # a vertical exit, then one moving toward the shoulder, before committing.
            exit_rank = next((i for i in (1,2,3,0) if robot.check_ik(arm,goals[i],quat,details=True,kinematic=True)['ok']),4)
            hover = pos.copy(); hover[2] += max(.060,clear-tcp[2]+.038)
            if kind=='center' and tilt==0.:
                hover[2] = max(1.02,pos[2]+.060)
            hover[:2] -= forward*min(.035,math.tan(tilt)*(hover[2]-pos[2]))
            rank = (int(exit_rank==4),int(exit_rank in (2,3)),side,ik['joint_cost'])
            options.append((rank,arm,pos,quat,hover,goals))
    return sorted(options,key=lambda row:row[0])


def approach(robot,items,ctr,thin,tried):
    tilts = ((0.,False),(.37,False),(.64,False),(.17,True),(.68,True),(.88,False))
    for group in (items[:3],items[3:]):
        for tilt,loose in tilts:
            for item in group:
                for rank,arm,w,q,h,goals in configurations(robot,item,ctr,tilt,loose,tried):
                    if rank[0]:
                        continue
                    if robot.move('approach',arm,h.tolist(),q):
                        return arm,w,q,item,goals
    return None


def lift(robot,arm,w,q,goals,slow):
    for goal in goals:
        if robot.move('lift',arm,goal,q,slow=slow):
            break
    # A small up-and-back waypoint can clear the table and shorten the remaining reach.
    if robot.opening(arm)>.012 and robot.remaining_steps()>8:
        back = unit(shoulder(arm)-w[:2]); xy = w[:2]+.060*back
        goal = [float(xy[0]),float(xy[1]),float(w[2]+.164)]
        if not robot.move('lift',arm,goal,q,slow=True):
            mid = (w+.48*(np.array(goal)-w)).tolist()
            if robot.move('lift',arm,mid,q,slow=True):
                robot.move('lift',arm,goal,q,slow=True)


def policy(robot,memory):
    lex = tokens(robot.instruction()); tried = []; status = 'target_not_detected'
    for attempt in range(4):
        if robot.remaining_steps()<26:
            break
        obs = robot.observe_3d(reobserve=bool(attempt)); obj = select(obs['instances'],lex)
        if obj is None:
            continue
        raw = np.asarray(obj['cloud'],dtype=float)[:,:3]; raw = raw[np.isfinite(raw).all(axis=1)]
        table = float(obs['z_table'])
        if len(raw)<3 or not np.isfinite(table):
            continue
        items,ctr,thin = proposals(raw,table,lex)
        plan = approach(robot,distinct(items,thin),ctr,thin,tried)
        if plan is None:
            return 'approach_plans_rejected'
        arm,w,q,item,goals = plan; tried.append((arm,item[1][:2]-ctr,q))
        slow = item[3]!='center' or thin
        robot.gripper(arm,1)
        if robot.move('contact',arm,w.tolist(),q,slow=slow):
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8)
            robot.gripper(arm,0)
            if slow and robot.remaining_steps()>20:
                robot.steady_close(arm)
            lift(robot,arm,w,q,goals,slow); status = 'lift_unconfirmed'
        else:
            status = 'contact_plan_rejected'
        robot.gripper(arm,1)
        if not robot.retreat_home(arm):
            return 'retreat_rejected'
    return status
