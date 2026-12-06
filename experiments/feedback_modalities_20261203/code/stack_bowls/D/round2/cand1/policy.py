import math
import numpy as np


def unitquat(m):
    a,b,c=m[0]; d,e,f=m[1]; g,h,i=m[2]
    k=np.array([[a-e-i,b+d,c+g,h-f],[b+d,e-a-i,f+h,c-g],[c+g,f+h,i-a-e,d-b],[h-f,c-g,d-b,a+e+i]])
    _,v=np.linalg.eigh(k); x,y,z,w=v[:,-1]
    s=1 if w>=0 else -1
    return [float(s*t) for t in (w,x,y,z)]


def read_bowls(robot,fresh):
    obs=robot.observe_3d(reobserve=fresh); out=[]
    for b in obs['instances']:
        p=np.asarray(b['p'],dtype=float).copy()
        if p.shape!=(3,) or not np.isfinite(p).all(): continue
        pts=np.asarray(b.get('cloud',[]),dtype=float); r=b.get('radius',None)
        if pts.ndim==2 and pts.shape[1]>=3:
            pts=pts[:,:3]; pts=pts[np.isfinite(pts).all(axis=1)]
        else: pts=np.empty((0,3))
        if len(pts)>=16:
            if r is None:
                r=.5*np.mean(np.percentile(pts[:,:2],97,axis=0)-np.percentile(pts[:,:2],3,axis=0))
            p[2]+=np.clip(np.percentile(pts[:,2],90)-p[2],-.004,.013)
        if r is None or not np.isfinite(r): r=.054
        out.append({'p':p,'r':float(np.clip(r,.030,.090)),'pts':pts})
    return out


def rim_sample(pts,r):
    if len(pts)<28: return None
    z=np.percentile(pts[:,2],90)
    band=pts[(pts[:,2]>=z-.017)&(pts[:,2]<=z+.012)]
    if len(band)<20: return None
    lo,hi=np.percentile(band[:,:2],[3,97],axis=0); span=hi-lo
    if np.any(span<1.45*r) or np.any(span>2.4*r) or min(span)<.77*max(span): return None
    return (hi+lo)*.5,span,z


def pose(p,r,theta,tilt,sign,depth):
    n=np.array([math.cos(theta),math.sin(theta),0.]); u=np.array([0.,0.,1.])
    a=-math.sin(tilt)*n-math.cos(tilt)*u
    b=sign*(math.cos(tilt)*n-math.sin(tilt)*u)
    rot=np.column_stack((a,b,np.cross(a,b)))
    return p+r*n-depth*u-.145*a,unitquat(rot)


def dirs(arm):
    deg=[-40,0,-85,35,-135,80,175,130]
    if arm=='left': deg=[180-t for t in deg]
    return [math.radians(t) for t in deg]


def route(robot,arm,x,q,start=None):
    if start is None: return robot.check_ik(arm,x,q,details=True)
    return robot.check_ik(arm,x,q,start=start,details=True)


def kin(robot,arm,x,q):
    return robot.check_ik(arm,x,q,details=True,kinematic=True)['ok']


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
        x,q=pose(p,r,d,tilt,sg,dep)
        key=(round(d,4),tilt,sg,dep,r)
        if key not in cache: cache[key]=kin(robot,arm,x,q)
        if not cache[key]: continue
        for dz in (.038,.020):
            hi=x+np.array([0.,0.,dz]); hk=(key,dz)
            if hk not in cache: cache[hk]=kin(robot,arm,hi,q)
            if not cache[hk]: continue
            h=route(robot,arm,hi,q,start)
            if h['ok'] and robot.check_ik(arm,x,q,start=h['end']):
                yield (d,x,q,hi)
                break


def plan(robot,bowl,goal,attempt=0,neighbors=()):
    c=bowl['p']; rr=bowl['r']; side='left' if c[0]<0 else 'right'
    arms=[side,'right' if side=='left' else 'left']
    r=rr*(.94 if attempt%2==0 else .88); dep=.012 if attempt%2==0 else .016
    for arm in arms:
        angles=dirs(arm); ds={}; tested=0
        if attempt:
            angles=angles[attempt%3:]+angles[:attempt%3]
            vec=[s['p'][:2]-c[:2] for s in neighbors if .025<np.linalg.norm(s['p'][:2]-c[:2])<1.36*(s['r']+rr)]
            if vec:
                def crowded(t):
                    n=np.array([math.cos(t),math.sin(t)])
                    return max(np.dot(v,n)/np.linalg.norm(v) for v in vec)>.32
                angles.sort(key=crowded)
        for ti in (12.,27.,2.):
            tilt=math.radians(ti)
            for t in angles:
                for sg in ((1,-1) if math.cos(t)<0 else (-1,1)):
                    x,q=pose(c,r,t,tilt,sg,dep)
                    if not kin(robot,arm,x,q): continue
                    lift=None
                    for dz in (.081,.060):
                        hi=x+np.array([0.,0.,dz])
                        if not kin(robot,arm,hi,q): continue
                        h=route(robot,arm,hi,q)
                        if not h['ok']: continue
                        lo=route(robot,arm,x,q,h['end'])
                        if not lo['ok']: continue
                        lift=route(robot,arm,hi,q,lo['end'])
                        if lift['ok']: break
                        lift=None
                    if lift is None: continue
                    pl={'arm':arm,'theta':t,'tilt':tilt,'sg':sg,'r':r,'dep':dep,'x':x,'q':q,'hi':hi}
                    land=next(destinations(robot,pl,goal,lift['end'],ds),None)
                    if land is not None:
                        pl['land']=land; return pl
                    tested+=1
                if tested>=20: break
            if tested>=20: break
    return None


def settle(robot,arm,n):
    for _ in range(n): robot.step_joint_delta(arm,[0.]*6)


def above(b,z):
    p=b['p'].copy(); p[2]+=z; return p


def lift_shift(robot,src,pl):
    seen=read_bowls(robot,True); p=src['p']; dz=pl['hi'][2]-pl['x'][2]
    candidates=[s['p'] for s in seen if np.linalg.norm(s['p'][:2]-p[:2])<.048 and .55*dz<s['p'][2]-p[2]<dz+.030]
    if len(candidates)!=1: return None
    delta=candidates[0]-p-np.array([0,0,dz]); delta[:2]*=.75
    mag=np.linalg.norm(delta[:2]); delta[:2]*=min(1.,.027/max(.00001,mag))
    delta[2]=np.clip(delta[2]*.5,-.012,.006)
    return delta


def hover_error(robot,b,top,goal,dz):
    ref=rim_sample(b['pts'],b['r']); base=rim_sample(top['pts'],top['r'])
    if ref is None or base is None: return None
    center,_,bz=base
    if np.linalg.norm(center-top['p'][:2])>.020: return None
    # Use only points high enough that none should belong to the receiving rim.
    height=goal[2]+dz+ref[2]-b['p'][2]
    candidates=[]
    for s in read_bowls(robot,True):
        pts=s['pts']; z=pts[:,2]
        keep=(z>=max(bz+.016,height-.033))&(z<height+.026)&(np.linalg.norm(pts[:,:2]-center,axis=1)<1.9*b['r'])
        sample=rim_sample(pts[keep],b['r'])
        if sample is None: continue
        xy,span,z90=sample
        if abs(z90-height)>.023 or np.any(np.abs(span-ref[1])>.020): continue
        err=center-xy; mag=np.linalg.norm(err)
        if mag<.052: candidates.append(err)
    if len(candidates)!=1: return None
    err=candidates[0]; mag=np.linalg.norm(err)
    if mag<.009: return None
    return np.r_[err*min(.88,.034/mag),0.]


def execute(robot,b,pl,goal,top):
    arm=pl['arm']; x=pl['x']; q=pl['q']; hi=pl['hi']
    robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q) or not robot.move('contact',arm,x,q,slow=True):
        return 'retry' if robot.retreat_home(arm) else 'stop'
    robot.preclose_servo(arm,x,q,max_steps=4)
    robot.gripper(arm,0); robot.steady_close(arm)
    def put_back():
        if not robot.move('recover_source',arm,hi,q): return 'stop'
        if not robot.move('recover_lower',arm,x+np.array([0,0,.008]),q,slow=True): return 'stop'
        settle(robot,arm,2); robot.gripper(arm,1)
        robot.move('source_clear',arm,hi,q)
        return 'retry' if robot.retreat_home(arm) else 'stop'
    if not robot.move('lift',arm,hi,q,slow=True): return put_back()
    settle(robot,arm,2)
    shift=lift_shift(robot,b,pl); lead=pl['land'][0]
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
        err=hover_error(robot,b,top,goal,hover[2]-dst[2])
        if err is not None:
            for factor in (1.,.5):
                v=factor*err; h=route(robot,arm,hover+v,dq)
                if h['ok'] and robot.check_ik(arm,dst+v,dq,start=h['end']) and robot.move('align_rims',arm,hover+v,dq,slow=True):
                    dst=dst+v; hover=hover+v; settle(robot,arm,2); break
        if robot.move('stack_release_position',arm,dst,dq,slow=True):
            moved=True; break
        middle=(dst+hover)*.5
        if robot.move('stack_short_descent',arm,middle,dq,slow=True): moved=True; break
    if not moved: return put_back()
    settle(robot,arm,4); robot.gripper(arm,1); settle(robot,arm,3)
    if not robot.move('stack_clear',arm,hover,dq,slow=True):
        robot.move('stack_clear_high',arm,hover+np.array([0,0,.018]),dq)
    return 'released' if robot.retreat_home(arm) else 'stop'


def dist(a,b): return float(np.linalg.norm(a['p'][:2]-b['p'][:2]))


def layout(robot,bowls,retry=0):
    rank=sorted(range(3),key=lambda i:sum(dist(bowls[i],b) for b in bowls)+.72*abs(bowls[i]['p'][0])+.35*bowls[i]['p'][1]); backup=None
    z=.038 if not retry else .034
    for i in rank:
        base=bowls[i]; others=sorted([b for j,b in enumerate(bowls) if j!=i],key=lambda b:dist(base,b),reverse=not retry)
        for a,b in ((others[0],others[1]),(others[1],others[0])):
            first=plan(robot,a,above(base,z),retry,bowls)
            if first is None: continue
            choice=(base,[a,b],first,z)
            if backup is None: backup=choice
            if plan(robot,b,above(base,.055)) is not None: return choice
    return backup


def policy(robot,memory):
    bowls=read_bowls(robot,False)
    if len(bowls)!=3: bowls=read_bowls(robot,True)
    if len(bowls)!=3: return 'three_bowls_not_resolved'
    design=layout(robot,bowls)
    if design is None: return 'no_connected_transfer'
    base,pending,ready,z=design; top=dict(base,p=base['p'].copy())
    placed=0; tries=0
    while pending and tries<7 and robot.remaining_steps()>90:
        b=pending[0]; goal=above(top,z)
        pl=ready if ready is not None else plan(robot,b,goal,max(0,tries-placed),[top]+pending[1:])
        ready=None
        if pl is None and placed:
            goal=above(top,.028); pl=plan(robot,b,goal,1,[top])
        if pl is None: return 'no_connected_transfer'
        tries+=1; result=execute(robot,b,pl,goal,top)
        if result=='stop': return 'return_path_rejected'
        seen=read_bowls(robot,True)
        if result=='retry':
            if seen:
                closest=min(seen,key=lambda s:dist(s,b))
                if dist(closest,b)<.065 and dist(closest,top)>.72*base['r']: pending[0]=closest
            continue
        # Three distinct centers after a release mean neither the old base pose
        # nor the original source order should be taken for granted.
        if len(seen)==3 and all(dist(seen[i],seen[j])>.82*min(seen[i]['r'],seen[j]['r']) for i,j in ((0,1),(0,2),(1,2))):
            if robot.remaining_steps()<155: return 'transfer_budget_reached'
            design=layout(robot,seen,tries)
            if design is None: return 'no_connected_transfer'
            base,pending,ready,z=design; top=dict(base,p=base['p'].copy()); placed=0
            continue
        pool=list(seen)
        if len(pending)>1 and pool:
            k=min(range(len(pool)),key=lambda j:dist(pool[j],pending[1]))
            if dist(pool[k],pending[1])<.115: pending[1]=pool.pop(k)
        near=[s for s in pool if dist(s,top)<max(.032,.76*base['r'])]
        far=[s for s in pool if all(s is not n for n in near)]
        if far:
            if near:
                anchor=max(near,key=lambda s:s['p'][2]); top=dict(anchor,p=anchor['p'].copy())
                if not placed: base=top
                pending[0]=min(far,key=lambda s:dist(s,b)); z=.034
                continue
            if len(far)>=2:
                # Tower knocked sideways. Distinguish receiver from loose bowl
                # by height as well as its displacement from the old target.
                anchor=min(far,key=lambda s:dist(s,top)+.9*abs(s['p'][2]-top['p'][2]))
                top=dict(anchor,p=anchor['p'].copy()); pending[0]=min((s for s in far if s is not anchor),key=lambda s:dist(s,b)); z=.034
                if not placed: base=top
                continue
            if dist(far[0],top)>.084 or dist(far[0],b)<.055:
                pending[0]=far[0]; continue
            near=far
        pending.pop(0); placed+=1; z=.038
        est=base['p'][2]+.017*placed
        if near:
            upper=max(near,key=lambda s:s['p'][2]); correction=upper['p'][:2]-top['p'][:2]
            top['p'][:2]+=correction*min(.85,.023/max(.00001,np.linalg.norm(correction)))
            est=np.clip(upper['p'][2],est-.008,est+.018); top['pts']=upper['pts']
        top['p'][2]=est
    return 'stack_sequence_complete' if not pending else 'transfer_budget_reached'
