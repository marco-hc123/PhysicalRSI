import math
import numpy as np


def quat(m):
    a,b,c=m[0]; d,e,f=m[1]; g,h,i=m[2]
    k=np.array([[a-e-i,b+d,c+g,h-f],[b+d,e-a-i,f+h,c-g],[c+g,f+h,i-a-e,d-b],[h-f,c-g,d-b,a+e+i]])
    _,v=np.linalg.eigh(k); x,y,z,w=v[:,-1]; s=1 if w>=0 else -1
    return [float(s*t) for t in (w,x,y,z)]


def read(robot,fresh):
    obs=robot.observe_3d(reobserve=fresh); out=[]
    for b in obs['instances']:
        p=np.asarray(b['p'],dtype=float).copy()
        if p.shape!=(3,) or not np.isfinite(p).all(): continue
        pts=np.asarray(b.get('cloud',[]),dtype=float)
        if pts.ndim==2 and pts.shape[1]>=3:
            pts=pts[:,:3]; pts=pts[np.isfinite(pts).all(axis=1)]
        else: pts=np.empty((0,3))
        r=b.get('radius',None)
        if len(pts)>=16:
            if r is None: r=.5*np.mean(np.percentile(pts[:,:2],97,axis=0)-np.percentile(pts[:,:2],3,axis=0))
            p[2]+=np.clip(np.percentile(pts[:,2],90)-p[2],-.004,.013)
        if r is None or not np.isfinite(r): r=.054
        out.append({'p':p,'r':float(np.clip(r,.030,.090)),'pts':pts})
    return out


def pose(c,r,t,tilt,sg,dep):
    n=np.array([math.cos(t),math.sin(t),0.]); u=np.array([0.,0.,1.])
    a=-math.sin(tilt)*n-math.cos(tilt)*u
    b=sg*(math.cos(tilt)*n-math.sin(tilt)*u)
    return c+r*n-dep*u-.145*a,quat(np.column_stack((a,b,np.cross(a,b))))


def dirs(arm):
    deg=[-40,0,-85,35,-135,80,175,130]
    if arm=='left': deg=[180-t for t in deg]
    return [math.radians(t) for t in deg]


def route(robot,arm,x,q,start=None):
    if start is None: return robot.check_ik(arm,x,q,details=True)
    return robot.check_ik(arm,x,q,start=start,details=True)


def kin(robot,arm,x,q): return robot.check_ik(arm,x,q,details=True,kinematic=True)['ok']


def up(z): return np.array([0.,0.,z])


def destinations(robot,pl,goal,start,cache,shift=None,lead=None):
    arm=pl['arm']; t=pl['theta']; r=pl['r']; tilt=pl['tilt']; sg=pl['sg']; dep=pl['dep']
    angles=sorted(dirs(arm),key=lambda d:1-math.cos(d-t))
    if lead is not None: angles=[lead]+[d for d in angles if abs(d-lead)>1.e-5]
    for d in angles:
        p=goal.copy()
        if shift is not None:
            co,si=math.cos(d-t),math.sin(d-t)
            p[:2]-=np.array([co*shift[0]-si*shift[1],si*shift[0]+co*shift[1]])
            p[2]-=shift[2]
        x,q=pose(p,r,d,tilt,sg,dep); key=(round(d,4),tilt,sg,dep,r)
        if key not in cache: cache[key]=kin(robot,arm,x,q)
        if not cache[key]: continue
        for dz in (.038,.020):
            hi=x+up(dz); hk=(key,dz)
            if hk not in cache: cache[hk]=kin(robot,arm,hi,q)
            if not cache[hk]: continue
            h=route(robot,arm,hi,q,start)
            if h['ok'] and robot.check_ik(arm,x,q,start=h['end']):
                yield d,x,q,hi
                break


def plan(robot,bowl,goal,attempt=0,neighbors=()):
    c=bowl['p']; rr=bowl['r']; side='left' if c[0]<0 else 'right'
    r=rr*(.94 if attempt%2==0 else .88); dep=.012 if attempt%2==0 else .016
    for arm in [side,'right' if side=='left' else 'left']:
        angles=dirs(arm); ds={}; tested=0
        if attempt:
            j=attempt%4; angles=angles[j:]+angles[:j]
            def crowded(t):
                lip=c[:2]+(r+.023)*np.array([math.cos(t),math.sin(t)])
                return any(np.linalg.norm(lip-s['p'][:2])<s['r']+.027 for s in neighbors if s is not bowl)
            angles=sorted(angles,key=crowded)
        for ti in (12.,27.,2.):
            tilt=math.radians(ti)
            for t in angles:
                for sg in ((1,-1) if math.cos(t)<0 else (-1,1)):
                    x,q=pose(c,r,t,tilt,sg,dep)
                    if not kin(robot,arm,x,q): continue
                    lift=None
                    for dz in (.081,.060):
                        hi=x+up(dz)
                        if not kin(robot,arm,hi,q): continue
                        h=route(robot,arm,hi,q)
                        if not h['ok']: continue
                        lo=route(robot,arm,x,q,h['end'])
                        if not lo['ok']: continue
                        trial=route(robot,arm,hi,q,lo['end'])
                        if trial['ok']: lift=trial; break
                    if lift is None: continue
                    pl={'arm':arm,'theta':t,'tilt':tilt,'sg':sg,'r':r,'dep':dep,'x':x,'q':q,'hi':hi}
                    land=next(destinations(robot,pl,goal,lift['end'],ds),None)
                    if land is not None: pl['land']=land; return pl
                    tested+=1
                if tested>=20: break
            if tested>=20: break
    return None


def settle(robot,arm,n):
    for _ in range(n): robot.step_joint_delta(arm,[0.]*6)


def bounded(v,lim): return v*min(1.,lim/max(.00001,np.linalg.norm(v)))


def lift_shift(robot,src,pl):
    p=src['p']; dz=pl['hi'][2]-pl['x'][2]
    cand=[s['p'] for s in read(robot,True) if np.linalg.norm(s['p'][:2]-p[:2])<.048 and .55*dz<s['p'][2]-p[2]<dz+.030]
    if len(cand)!=1: return None
    delta=cand[0]-p-up(dz); delta[:2]=bounded(delta[:2]*.75,.027); delta[2]=np.clip(delta[2]*.5,-.012,.006)
    return delta


def cloud_center(pts,r):
    if len(pts)<24: return None
    lo,hi=np.percentile(pts[:,:2],[3,97],axis=0); span=hi-lo
    if min(span)<1.28*r or max(span)>2.62*r: return None
    return .5*(lo+hi)


def hover_error(robot,b,goal,top):
    # Use only points appreciably above the receiving rim. A merged detection
    # can be useful here, but a small visible crescent cannot localize a center.
    centers=[]; r=b['r']; floor=top['p'][2]+.024
    for s in read(robot,True):
        pts=s['pts']; pts=pts[pts[:,2]>floor]
        pts=pts[np.linalg.norm(pts[:,:2]-goal[:2],axis=1)<r+.067]
        center=cloud_center(pts,r)
        if center is not None and np.linalg.norm(center-goal[:2])<.058: centers.append(center)
    if len(centers)!=1: return None
    bias=np.zeros(2); ref=cloud_center(b['pts'],r)
    if ref is not None: bias=bounded(ref-b['p'][:2],.010)
    error=goal[:2]+bias-centers[0]
    return bounded(.86*error,.035) if np.linalg.norm(error)>.012 else None


def execute(robot,b,pl,goal,top):
    arm=pl['arm']; x=pl['x']; q=pl['q']; hi=pl['hi']
    robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q) or not robot.move('contact',arm,x,q,slow=True):
        return 'retry' if robot.retreat_home(arm) else 'stop'
    robot.preclose_servo(arm,x,q,max_steps=4); robot.gripper(arm,0); robot.steady_close(arm)
    def put_back():
        if not robot.move('recover_source',arm,hi,q): return 'stop'
        if not robot.move('recover_lower',arm,x+up(.008),q,slow=True): return 'stop'
        settle(robot,arm,2); robot.gripper(arm,1); robot.move('source_clear',arm,hi,q)
        return 'retry' if robot.retreat_home(arm) else 'stop'
    if not robot.move('lift',arm,hi,q,slow=True): return put_back()
    settle(robot,arm,2); shift=lift_shift(robot,b,pl); lead=pl['land'][0]
    def choices():
        if shift is not None and np.linalg.norm(shift)>.003:
            adj=next(destinations(robot,pl,goal,None,{},shift,lead),None)
            if adj is not None: yield adj
        yield pl['land']
        for alt in destinations(robot,pl,goal,None,{},None,lead):
            if abs(alt[0]-lead)>.001: yield alt
    moved=False
    for j,(_,dst,dq,hover) in enumerate(choices()):
        if j>4: break
        if not robot.move('stack_hover',arm,hover,dq,slow=True): continue
        settle(robot,arm,3)
        err=hover_error(robot,b,goal,top)
        if err is not None:
            for frac in (1.,.55):
                v=np.array([frac*err[0],frac*err[1],0.]); h=route(robot,arm,hover+v,dq)
                if not h['ok'] or not robot.check_ik(arm,dst+v,dq,start=h['end']): continue
                if robot.move('align_over_rim',arm,hover+v,dq,slow=True):
                    hover=hover+v; dst=dst+v; settle(robot,arm,2); break
        if robot.move('stack_release_position',arm,dst,dq,slow=True): moved=True; break
        if robot.move('stack_short_descent',arm,(dst+hover)*.5,dq,slow=True): moved=True; break
    if not moved: return put_back()
    settle(robot,arm,4); robot.gripper(arm,1); settle(robot,arm,3)
    if not robot.move('stack_clear',arm,hover,dq,slow=True): robot.move('stack_clear_high',arm,hover+up(.018),dq)
    return 'released' if robot.retreat_home(arm) else 'stop'


def dist(a,b): return float(np.linalg.norm(a['p'][:2]-b['p'][:2]))


def layout(robot,bowls,attempt=0):
    rank=sorted(range(3),key=lambda i:sum(dist(bowls[i],b) for b in bowls)+.72*abs(bowls[i]['p'][0])+.35*bowls[i]['p'][1])
    backup=None
    for i in rank:
        base=bowls[i]; others=sorted([b for j,b in enumerate(bowls) if j!=i],key=lambda b:dist(base,b),reverse=(attempt==0))
        for seq in [others,others[::-1]]:
            first=plan(robot,seq[0],base['p']+up(.038),attempt,bowls)
            if first is None: continue
            if backup is None: backup=(base,seq,first)
            if plan(robot,seq[1],base['p']+up(.055)) is not None: return base,seq,first
    return backup


def track(s): return {'p':s['p'].copy(),'r':s['r']}


def tower_obs(s,z):
    t=track(s); t['p'][2]=float(np.clip(t['p'][2],z-.008,z+.018)); return t


def policy(robot,memory):
    bowls=read(robot,False)
    if len(bowls)!=3: bowls=read(robot,True)
    if len(bowls)!=3: return 'three_bowls_not_resolved'
    design=layout(robot,bowls)
    if design is None: return 'no_connected_transfer'
    base,pending,ready=design; pending=list(pending); top=track(base); z0=base['p'][2]
    fails=0; tries=0
    while pending and tries<7 and robot.remaining_steps()>90:
        b=pending[0]; goal=top['p']+up(.038); pl=ready; ready=None
        if pl is None: pl=plan(robot,b,goal,fails,[top]+pending)
        if pl is None:
            goal=top['p']+up(.028); pl=plan(robot,b,goal,fails+1,[top]+pending)
        if pl is None: return 'no_connected_transfer'
        tries+=1; result=execute(robot,b,pl,goal,top)
        if result=='stop': return 'return_path_rejected'
        seen=read(robot,True)
        if not seen: seen=read(robot,True)
        if result=='retry':
            fails+=1
            if seen:
                s=min(seen,key=lambda s:dist(s,b))
                if dist(s,b)<.07 and dist(s,top)>.72*top['r']: pending[0]=s
            continue
        gate=max(.030,.72*top['r'])
        if len(seen)==3:
            i,j=min([(0,1),(0,2),(1,2)],key=lambda ij:dist(seen[ij[0]],seen[ij[1]]))
            a=seen[i]; c=seen[j]; single=seen[3-i-j]
            if dist(a,c)>max(.030,.72*min(a['r'],c['r'])):
                # No pair: even the receiving bowl may have slid. Rebuild the
                # whole transfer graph, including the choice of base and arm.
                fails+=1
                if robot.remaining_steps()<=90: break
                design=layout(robot,seen,fails)
                if design is None: return 'no_connected_transfer'
                base,pending,ready=design; pending=list(pending); top=track(base); z0=base['p'][2]; continue
            low,high=sorted([a,c],key=lambda s:s['p'][2]); top=tower_obs(high,z0+.017)
            if dist(single,high)<gate and dist(single,low)<gate: pending=[]; break
            fails=fails+1 if len(pending)==1 else 0
            pending=[single]; continue
        if len(pending)==2:
            # A nested pair is commonly reported as one instance. Reserve the
            # untouched source before associating the tower observation.
            rest=list(seen); other=pending[1]
            if rest:
                j=min(range(len(rest)),key=lambda k:dist(rest[k],other))
                if dist(rest[j],other)<.115 and dist(rest[j],top)>gate: other=rest.pop(j)
            if rest:
                s=min(rest,key=lambda s:dist(s,top))
                if dist(s,top)<.11: top=tower_obs(s,z0+.017)
                else: top['p'][2]=z0+.017
            else: top['p'][2]=z0+.017
            pending=[other]; fails=0; continue
        if len(seen)==2 and dist(seen[0],seen[1])>gate:
            # Keep following a displaced two-bowl stack rather than repeatedly
            # releasing at its former coordinates.
            j=min(range(2),key=lambda j:dist(seen[j],top)-.30*np.clip(seen[j]['p'][2]-z0,0,.040))
            top=tower_obs(seen[j],z0+.017); pending=[seen[1-j]]; fails+=1; continue
        if len(seen)==1 and dist(seen[0],top)>.12:
            pending=[seen[0]]; fails+=1; continue
        pending=[]
    return 'stack_sequence_complete' if not pending else 'transfer_budget_reached'
