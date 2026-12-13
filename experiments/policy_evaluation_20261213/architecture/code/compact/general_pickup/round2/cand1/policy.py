import math
import numpy as np


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / max(1e-12, float(np.linalg.norm(v)))


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split())


def target(obs, lex):
    wanted = lex - words('pick up the a an by lift cm 10 object')
    def score(o):
        return 2*len(wanted & words(o.get('name',''))) + len(wanted & words(o.get('category','')))
    for o in sorted(obs.get('instances', []), key=score, reverse=True):
        pts = o.get('cloud')
        if score(o) and pts is not None and len(pts)>=3:
            p = np.asarray(pts, dtype=float)[:,:3]
            p = p[np.isfinite(p).all(axis=1)]
            if len(p)>=3:
                return p
    return None


def component(c):
    cells, inv, counts = np.unique(np.floor(c[:,:2]/.010).astype(int), axis=0, return_inverse=True, return_counts=True)
    todo = {tuple(v): i for i,v in enumerate(cells)}
    best, weight = [], 0
    while todo:
        cell,i = todo.popitem()
        group = [i]
        for k in group:
            x,y = cells[k]
            for key in ((x+a,y+b) for a in (-1,0,1) for b in (-1,0,1)):
                j = todo.pop(key,None)
                if j is not None:
                    group.append(j)
        n = counts[group].sum()
        if n>weight:
            best,weight = group,n
    return c[np.isin(inv.reshape(-1),best)] if weight>=max(20,.30*len(c)) else c


def frame(xy):
    o = xy.mean(axis=0)
    _,v = np.linalg.eigh((xy-o).T @ (xy-o))
    return o,v[:,1],v[:,0]


def grasps(raw, table, lex):
    pan = bool(lex & words('pan skillet saucepan ladle'))
    vessel = bool(lex & words('cup trophy bowl mug goblet glass vase pot bucket pan saucepan skillet'))
    c = raw[(raw[:,2]>=table-.012) & (raw[:,2]<table+.55)]
    c = component(c if len(c)>=15 else raw)
    raised = c[c[:,2]>table+.005]
    if np.percentile(c[:,2],96)>table+.030 and len(raised)>=max(24,.40*len(c)):
        c = component(raised)
    _,ids = np.unique(np.floor(c/[.004,.004,.007]).astype(int),axis=0,return_index=True)
    g = c[ids] if len(c)>=60 and len(ids)>=35 else c
    tall = np.percentile(c[:,2],94)-table
    flat = tall<.013 or (tall<.022 and np.ptp(c[:,2])<.007)
    out = []
    def add(cost,xy,z,n):
        nearby = c[np.linalg.norm(c[:,:2]-xy,axis=1)<.065,2]
        clear = np.percentile(nearby,97) if len(nearby)>=5 else z+.015
        out.append((cost,np.array([xy[0],xy[1],z]),n,clear))
    if not flat:
        med = np.median(raw,axis=0)
        compact = np.linalg.norm(np.ptp(raw[:,:2],axis=0))<.205 and not vessel
        add(-1.0 if compact else .72,med[:2],np.clip(med[2]-.025,table+.020,table+.070),None)

    def sections(points,bias):
        o,L,N = frame(points[:,:2])
        a = (points[:,:2]-o) @ L
        b = (points[:,:2]-o) @ N
        lo,hi = np.percentile(a,[1.5,98.5]); span = hi-lo
        band = np.clip(.09*span,.008,.017)
        def cut(at):
            mask = abs(a-at)<=band
            if mask.sum()<4:
                return None
            l,r = np.percentile(b[mask],[4,96])
            return .5*(l+r),r-l,mask
        for f in (.50,.42,.58,.33,.67,.24,.76,.16,.84,.11,.89):
            at = lo+f*span
            left,mid,right = (cut(at+s) for s in (-band,0.,band))
            if any(v is None for v in (left,mid,right)):
                continue
            m,w,mask = mid
            slope = np.clip((right[0]-left[0])/(2*band),-.75,.75)
            xy = o+at*L+m*N
            near = points[mask,2]
            dist = np.linalg.norm(c[:,:2]-xy,axis=1)
            close = c[dist<np.clip(w*.55,.018,.037),2]
            top = np.percentile(close,89) if len(close)>=7 else np.percentile(near,85)
            top = max(top,np.percentile(near,75)) if bias else top
            z = max(table+.013,top-np.clip(.009+.24*w,.012,.031))
            loss = bias + 6.5*abs(w-(.012 if flat else .026)) + 22*max(0,w-.061) + .32*abs(f-.5)
            loss += 5.5*(abs(w-left[1])+abs(w-right[1])) + .09*abs(slope)
            loss += .09*(min(f,1-f)<.15) + .13*(mask.sum()<8) + 10*max(0,.009-w) + .35*(len(close)<4)
            if flat:
                # A symmetric outline can put the pinch in a hole. Prefer a supported strip,
                # and straddle its sides near the support plane rather than pinching the top.
                loss += 40*dist.min()
                z = max(table+.0005,top-.012)
            add(loss,xy,z,unit(N-slope*L))
    sections(g,0.)
    cap = g[g[:,2]>=np.percentile(g[:,2],97)-.028]
    if tall>.070 and len(g)>60 and len(cap)>=25:
        sections(cap,.17 if pan else .02)
    if vessel:
        lip = c[c[:,2]>=np.percentile(c[:,2],97.5)-.023]
        ctr = np.percentile(lip[:,:2],[4,96],axis=0).mean(axis=0)
        for i in range(12):
            ang = math.pi*i/6
            n = np.array([math.cos(ang),math.sin(ang)]); t = np.array([-n[1],n[0]])
            rad,lat = (lip[:,:2]-ctr) @ n,(lip[:,:2]-ctr) @ t
            front = (abs(lat)<.019) & (rad>.013)
            if front.sum()<4:
                continue
            r = np.percentile(rad[front],84); edge = front & (rad>=r-.009)
            xy = ctr+n*r+t*np.median(lat[edge]); z = np.percentile(lip[edge,2],83)-.019
            loss = (.31 if pan else -.38) + .08*n[1] + .09*(front.sum()<10) + 1.5*abs(r-.05)
            add(loss,xy,max(table+.013,z),n)
    ctr = np.median(c[:,:2],axis=0)
    _,_,n = frame(g[:,:2])
    add(.44,ctr,max(table+(.0005 if flat else .013),np.percentile(c[:,2],83)-.018),n)
    return sorted(out,key=lambda e:e[0]),ctr,flat


def same(a,b,tol):
    _,p,n,_ = a; _,v,m,_ = b
    if np.linalg.norm(p[:2]-v[:2])>tol or abs(p[2]-v[2])>.018:
        return False
    if n is None or m is None:
        return n is m
    return abs(n @ m)>.89


def mul(a,b):
    w,x,y,z = a; v,i,j,k = b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j-x*k+y*v+z*i,w*k+x*j-y*i+z*v])


def shoulder(arm):
    return np.array([-.32 if arm=='left' else .32,-.48])


def wrists(robot,arm,item,mode,flat):
    _,tcp,n,clear = item
    base = unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    if flat:
        base = unit([1.,0.,1.,0.])
    w,x,y,z = base
    angle = math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))
    forward = unit(tcp[:2]-shoulder(arm))
    axis = np.array([forward[1],-forward[0]]) if mode==2 else n
    delta = 0. if axis is None else math.atan2(axis[1],axis[0])-angle
    tilt = (0.,.37,.56,.72)[mode]
    direction = forward
    if axis is not None:
        along = np.array([-axis[1],axis[0]])
        direction = along if along @ forward>=0 else -along
    tip = [math.cos(tilt/2),direction[1]*math.sin(tilt/2),-direction[0]*math.sin(tilt/2),0.]
    simple = n is None and mode==0
    options = []
    for yaw in ([delta] if simple else [delta,delta+math.pi]):
        q = unit(mul(tip,mul([math.cos(yaw/2),0.,0.,math.sin(yaw/2)],base)))
        q = -q if q[0]<0 else q
        w,x,y,z = q
        pos = tcp-.145*np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])
        ik = robot.check_ik(arm,pos.tolist(),q.tolist(),details=True,kinematic=True)
        if ik['ok']:
            h = max(pos[2]+.060,1.02 if simple else clear+pos[2]-tcp[2]+.038)
            options.append((ik['joint_cost'],pos,q,[float(pos[0]),float(pos[1]),float(h)]))
    return sorted(options,key=lambda e:e[0])


def shifted(w,arm,dz,slide):
    p = w.copy(); p[:2] += slide*unit(shoulder(arm)-w[:2]); p[2] += dz
    return p.tolist()


def lift_goals(w,arm,central):
    dzs = [max(1.06-w[2],dz) for dz in (.14,.12,.106)] if central else [.158,.132,.109]
    return [shifted(w,arm,d,0.) for d in dzs] + [shifted(w,arm,d,s) for d,s in ((.126,.036),(.141,.065),(.114,.084))]


def plan_grasp(robot,items,ctr,tried,flat):
    for group in (items[:3],items[3:]):
        for mode in range(4):
            for item in group:
                _,tcp,n,_ = item
                offset = tcp.copy(); offset[:2] -= ctr
                central = n is None
                for arm in (('left','right') if tcp[0]<=0 else ('right','left')):
                    for _,w,q,h in wrists(robot,arm,item,mode,flat):
                        if any(a==arm and np.linalg.norm(offset-v)<.017 and abs(q @ u)>.97 for a,v,u in tried):
                            continue
                        ql = q.tolist(); goals = lift_goals(w,arm,central)
                        if not central:
                            pre = robot.check_ik(arm,h,ql,details=True)
                            if not pre['ok']:
                                continue
                            at = robot.check_ik(arm,w.tolist(),ql,start=pre['end'],details=True)
                            if not at['ok']:
                                continue
                            idx = next((i for i,g in enumerate(goals) if robot.check_ik(arm,g,ql,start=at['end'],details=True)['ok']),None)
                            if idx is None:
                                continue
                            goals.insert(0,goals.pop(idx))
                        return arm,w,ql,h,central,goals,(arm,offset,q)
    return None


def lift(robot,arm,w,q,central,goals):
    if not any(robot.move('lift',arm,p,q,slow=not central) for p in goals):
        robot.move('lift',arm,shifted(w,arm,.057,.018),q,slow=True)
    for dz,slide in ((.139,.042),(.182,.065),(.213,.085)):
        if robot.remaining_steps()<5 or robot.opening(arm)<=.008:
            break
        robot.move('lift',arm,shifted(w,arm,dz,slide),q,slow=True)


def policy(robot,memory):
    lex = words(robot.instruction()); tried = []; misses = []; status = 'target_not_detected'
    for attempt in range(4):
        if robot.remaining_steps()<26:
            break
        obs = robot.observe_3d(reobserve=True) if attempt else robot.observe_3d()
        raw = target(obs,lex); table = float(obs['z_table'])
        if raw is None or not np.isfinite(table):
            continue
        proposals,ctr,flat = grasps(raw,table,lex)
        if flat and misses:
            proposals.sort(key=lambda e:e[0]+.45*any(np.linalg.norm(e[1][:2]-ctr-v)<.013 for v in misses))
        items = []
        for item in proposals:
            if not any(same(item,b,.008 if flat else .022) for b in items):
                items.append(item)
            if len(items)>=7:
                break
        plan = plan_grasp(robot,items,ctr,tried,flat)
        if plan is None:
            return 'approach_plans_rejected'
        arm,w,q,h,central,goals,sig = plan; tried.append(sig)
        status = 'approach_rejected'
        if robot.move('approach',arm,h,q):
            robot.gripper(arm,1)
            status = 'contact_plan_rejected'
            if robot.move('contact',arm,w.tolist(),q,slow=not central):
                robot.preclose_servo(arm,w.tolist(),q,max_steps=8)
                robot.gripper(arm,0)
                if flat and robot.opening(arm)<=.001:
                    misses.append(sig[1][:2]); status = 'empty_close'
                else:
                    if not central and robot.remaining_steps()>20:
                        robot.steady_close(arm)
                    lift(robot,arm,w,q,central,goals)
                    status = 'lift_unconfirmed'
        robot.gripper(arm,1)
        if not robot.retreat_home(arm):
            return 'retreat_rejected'
    return status
