import math
import numpy as np


def _unitrot(q):
    w,x,y,z = np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def _quat(r):
    # Take the component with the largest magnitude as pivot.
    d = np.diag(r)
    v = np.array([1+d.sum(),1+d[0]-d[1]-d[2],1-d[0]+d[1]-d[2],1-d[0]-d[1]+d[2]])
    i = int(np.argmax(v))
    a = 0.5*math.sqrt(max(1.e-12,v[i])); f = 0.25/a
    if i==0: q = [a,(r[2,1]-r[1,2])*f,(r[0,2]-r[2,0])*f,(r[1,0]-r[0,1])*f]
    elif i==1: q = [(r[2,1]-r[1,2])*f,a,(r[0,1]+r[1,0])*f,(r[0,2]+r[2,0])*f]
    elif i==2: q = [(r[0,2]-r[2,0])*f,(r[0,1]+r[1,0])*f,a,(r[1,2]+r[2,1])*f]
    else: q = [(r[1,0]-r[0,1])*f,(r[0,2]+r[2,0])*f,(r[1,2]+r[2,1])*f,a]
    q = np.array(q)/np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def _yaw(a):
    c,s = math.cos(a), math.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])


def _bowls(obs):
    tab = float(obs['z_table']); out = []
    for b in obs['instances']:
        p = np.asarray(b['p'],dtype=float).reshape(-1)[:3]
        if p.size!=3 or not np.all(np.isfinite(p)): continue
        cl = np.asarray(b.get('cloud',[]),dtype=float).reshape(-1,3)
        cl = cl[np.all(np.isfinite(cl),axis=1)]
        cl = cl[(cl[:,2]>tab-.007)&(cl[:,2]<tab+.32)]
        xy = p[:2].copy(); r = b.get('radius')
        if r is None or not np.isfinite(r) or r<=0:
            r = np.percentile(np.linalg.norm(cl[:,:2]-xy,axis=1),94) if len(cl)>12 else .05
        r = float(np.clip(r,.025,.12))
        cl = cl[np.linalg.norm(cl[:,:2]-xy,axis=1)<1.32*r]
        lip = float(max(tab+.022,p[2]))
        if len(cl)>=16:
            lip = float(np.clip(np.percentile(cl[:,2],95),max(tab+.018,p[2]-.018),max(tab+.024,p[2]+.055)))
            top = cl[cl[:,2]>lip-.014,:2]
            if len(top)>20:
                lo,hi = np.percentile(top,[3,97],axis=0)
                if np.min(hi-lo)>1.46*r:
                    xy += .45*np.clip(.5*(lo+hi)-xy,-.010,.010)
        h = float(np.clip(lip-tab,.023,.083))
        pinch = float(np.clip(p[2]-.009,lip-min(.021,.46*h),lip-min(.011,.26*h)))
        out.append(dict(xy=xy,r=r,lip=lip,h=h,g=pinch))
    return out


def _dist(a,b):
    return float(np.linalg.norm(a['xy']-b['xy']))


def _angles(variant):
    if variant%3==1: return [45,-45,0,90,-90,180,135,-135]
    if variant%3==2: return [-45,90,-90,45,0,135,-135,180]
    return [0,-45,45,-90,90,180,-135,135]


def _pose(arm,k,sign,tilt):
    home = _unitrot([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    a = (math.pi if arm=='left' else 0.)+math.radians(k)
    zrot = a-math.atan2(home[1,1],home[0,1])-(math.pi if sign<0 else 0.)
    c,s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))*sign
    rot = _yaw(zrot) @ home @ np.array([[c,s,0.],[-s,c,0.],[0.,0.,1.]])
    return np.array([math.cos(a),math.sin(a)]),rot,_quat(rot)


def _route(robot,arm,p,q,start=None):
    if start is None: res = robot.check_ik(arm,p.tolist(),q,details=True)
    else: res = robot.check_ik(arm,p.tolist(),q,details=True,start=start)
    return res['end'] if res['ok'] else None


def _kin(robot,arm,p,q):
    return robot.check_ik(arm,p.tolist(),q,details=True,kinematic=True)['ok']


def _destinations(robot,src,dst,arm,sign,tilt,variant):
    # The bowl and hand undergo a common rotation about the vertical.  The
    # offset is that of the held bowl, not the radius of the receiving one.
    rr = src['r']*.945
    gap = float(np.clip(.80*src['h'],.032,.059))
    z = src['g']+dst['lip']-src['lip']+gap
    out = []
    for k in _angles(variant):
        n,r,q = _pose(arm,k,sign,tilt)
        rel = np.r_[dst['xy']+n*rr,z]-.145*r[:,0]
        if not _kin(robot,arm,rel,q): continue
        hs = []
        for dz in (.031,.016):
            h = rel+[0,0,dz]
            if _kin(robot,arm,h,q): hs.append(h)
        if hs: out.append((k,rel,q,hs))
    return out


def _delivery(robot,arm,k,opts,start,skip=None,delta=None):
    def turn(v): return abs((v[0]-k+180)%360-180)
    for j,rel,q,hs in sorted(opts,key=turn):
        shift = np.zeros(3) if delta is None else -_yaw(math.radians(j-k))@delta
        for high in hs:
            if skip is not None and j==skip[0] and abs(high[2]-skip[1])<.005: continue
            h = high+shift; w = rel+shift
            e = _route(robot,arm,h,q,start)
            if e is not None and _route(robot,arm,w,q,e) is not None:
                return (j,h,w,q)
    return None


def _plan(robot,src,dst,variant=0,extended=False):
    arms = sorted(('left','right'),key=lambda a: (1 if a=='left' else -1)*(src['xy'][0]+.26*dst['xy'][0]))
    modes = [(1,0)]
    if extended: modes += [(1,18),(-1,0),(-1,18)]
    for flip,tilt in modes:
        for arm in arms:
            sign = flip*(1 if arm=='left' else -1)
            opts = _destinations(robot,src,dst,arm,sign,tilt,variant)
            if not opts: continue
            for k in _angles(variant):
                n,r,q = _pose(arm,k,sign,tilt)
                w = np.r_[src['xy']+.945*src['r']*n,src['g']]-.145*r[:,0]
                if not _kin(robot,arm,w,q): continue
                for rise in (.079,.056):
                    h = w+[0,0,rise]
                    if not _kin(robot,arm,h,q): continue
                    e = _route(robot,arm,h,q)
                    if e is None: continue
                    f = _route(robot,arm,w,q,e)
                    if f is None: continue
                    l = _route(robot,arm,h,q,f)
                    if l is None: continue
                    d = _delivery(robot,arm,k,opts,l)
                    if d is not None:
                        return dict(arm=arm,w=w,q=q,h=h,k=k,opts=opts,d=d)
    return None


def _move(robot,phase,arm,p,q,slow=True):
    return robot.move(phase,arm,p.tolist(),q,slow=slow)


def _wait(robot,arm,n):
    for _ in range(n): robot.step_joint_delta(arm,[0.]*6)


def _home(robot,arm):
    if robot.retreat_home(arm): return True
    return bool(robot.retreat_home(arm))


def _recovery(robot,pl):
    a,h,q,w = pl['arm'],pl['h'],pl['q'],pl['w']
    if _move(robot,'return_above_source',a,h,q):
        _move(robot,'return_to_source',a,w,q)
        robot.gripper(a,1)
        _move(robot,'source_clear',a,h,q)
    else:
        # Retry a lower approach to the original footprint.
        h2 = w+[0.,0.,.04]
        if _move(robot,'lower_source_return',a,h2,q): _move(robot,'lower_source_setdown',a,w,q)
        robot.gripper(a,1)
    return _home(robot,a)


def _transfer(robot,pl,src):
    a,w,q,h = pl['arm'],pl['w'],pl['q'],pl['h']
    if not _move(robot,'approach',a,h,q,False): return False,_home(robot,a)
    if not _move(robot,'contact',a,w,q): return False,_home(robot,a)
    robot.preclose_servo(a,w.tolist(),q,max_steps=4)
    robot.gripper(a,0)
    robot.steady_close(a)
    if not _move(robot,'lift',a,h,q): return False,_recovery(robot,pl)
    _wait(robot,a,2)
    d = pl['d']
    # Only use a lifted-center residual when an elevated rim is actually
    # resolved. An occluded or stale detection must not drag the target away.
    obs = _bowls(robot.observe_3d(reobserve=True))
    rise = h[2]-w[2]
    matches = [b for b in obs if _dist(b,src)<.68*src['r'] and .73*src['r']<b['r']<1.28*src['r'] and abs(b['lip']-src['lip']-rise)<.023]
    if len(matches)==1:
        b = matches[0]; delta = np.r_[.65*np.clip(b['xy']-src['xy'],-.022,.022),.40*np.clip(b['lip']-src['lip']-rise,-.016,.016)]
        j,hi,rel,dq = d
        shift = -_yaw(math.radians(j-pl['k']))@delta
        end = _route(robot,a,hi+shift,dq)
        if end is not None and _route(robot,a,rel+shift,dq,end) is not None: d = j,hi+shift,rel+shift,dq
    for attempt in range(2):
        j,hi,rel,dq = d
        if _move(robot,'stack_hover',a,hi,dq):
            _wait(robot,a,2)
            if _move(robot,'stack_release_position',a,rel,dq):
                _wait(robot,a,3)
                robot.gripper(a,1)
                _wait(robot,a,3)
                if not _move(robot,'stack_clear',a,hi,dq):
                    _move(robot,'vertical_clear',a,rel+[0,0,.049],dq)
                return True,_home(robot,a)
        if attempt==0:
            d = _delivery(robot,a,pl['k'],pl['opts'],None,(j,hi[2]))
            if d is None: break
    return False,_recovery(robot,pl)


def _initial_plan(robot,bs):
    xs = [b['xy'][0] for b in bs]; med = np.median(xs)
    order = sorted(range(3),key=lambda i: abs(xs[i]-med)+.65*abs(xs[i])+.25*sum(_dist(bs[i],b) for b in bs)-.20*bs[i]['r'])
    partial = None
    for ext in (False,True):
        for i in order:
            dst = bs[i]
            ids = sorted([j for j in range(3) if j!=i],key=lambda j:_dist(bs[j],dst))
            # Usually do the shorter carry first. Also check that the other
            # bowl has a route to this footprint at the next tier height.
            a,b = ids
            p = _plan(robot,bs[a],dst,extended=ext)
            if p is None:
                if partial is None:
                    pb = _plan(robot,bs[b],dst,extended=ext)
                    if pb is not None: partial = (dst,[bs[b],bs[a]],pb)
                continue
            if partial is None: partial = (dst,[bs[a],bs[b]],p)
            nxt = dict(dst); nxt['lip'] += .014
            if _plan(robot,bs[b],nxt,extended=ext) is not None:
                return dst,[bs[a],bs[b]],p
    return partial


def policy(robot,memory):
    bs = _bowls(robot.observe_3d())
    if len(bs)!=3: bs = _bowls(robot.observe_3d(reobserve=True))
    if len(bs)!=3: return 'three_bowls_not_resolved'
    for a in ('left','right'): robot.gripper(a,1)
    init = _initial_plan(robot,bs)
    if init is None: return 'no_connected_transfer'
    dst,queue,plan = init; dst = dict(dst); anchor = dst['xy'].copy()
    initial_lip = dst['lip']; failures = 0
    for attempt in range(5):
        if not queue: return 'stack_sequence_complete'
        if robot.remaining_steps()<100: return 'home_with_action_reserve'
        src = queue.pop(0)
        if plan is None: plan = _plan(robot,src,dst,variant=failures,extended=True)
        if plan is None:
            failures += 1; queue.append(src); continue
        released,home = _transfer(robot,plan,src); plan = None
        if not home: return 'open_retreat_incomplete'
        fresh = _bowls(robot.observe_3d(reobserve=True))
        near = [b for b in fresh if np.linalg.norm(b['xy']-anchor)<max(.025,.73*dst['r'])]
        away = [b for b in fresh if all(b is not c for c in near)]
        # Refresh previously untouched bowls first. Leftover separated rims
        # are candidates for a missed pick or a bowl that slid at setdown.
        pending = []
        for old in queue:
            ix = min(range(len(away)),key=lambda j:_dist(old,away[j])) if away else None
            if ix is not None and _dist(old,away[ix])<max(.055,1.5*old['r']): pending.append(away.pop(ix))
            else: pending.append(old)
        if away:
            pending.append(min(away,key=lambda b:min(_dist(b,src),_dist(b,dst))))
            failures += 1
        elif not released:
            pending.append(src); failures += 1
        if near:
            top = max(near,key=lambda b:b['lip'])
            dst['xy'] = anchor+np.clip(top['xy']-anchor,-.012,.012)
            dst['lip'] = float(np.clip(top['lip'],initial_lip,initial_lip+.075))
            if released and not away: dst['lip'] = max(dst['lip'],initial_lip+.010)
        elif released and not away: dst['lip'] += .015
        queue = pending
    return 'stack_sequence_complete' if not queue else 'retry_limit_open_at_home'
