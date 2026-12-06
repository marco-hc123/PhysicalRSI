import math
import numpy as np


def unitquat(m):
    # Symmetric eigenproblem for the unit quaternion, in xyzw order.
    a,b,c=m[0]; d,e,f=m[1]; g,h,i=m[2]
    k=np.array([[a-e-i,b+d,c+g,h-f], [b+d,e-a-i,f+h,c-g], [c+g,f+h,i-a-e,d-b], [h-f,c-g,d-b,a+e+i]])
    _,v=np.linalg.eigh(k); x,y,z,w=v[:,-1]
    s=1 if w>=0 else -1
    return [float(s*t) for t in (w,x,y,z)]


def read_bowls(robot,fresh):
    obs=robot.observe_3d(reobserve=fresh)
    out=[]
    for b in obs['instances']:
        p=np.asarray(b['p'],dtype=float).copy()
        if p.shape!=(3,) or not np.isfinite(p).all(): continue
        pts=np.asarray(b.get('cloud',[]),dtype=float)
        r=b.get('radius',None)
        if pts.ndim==2 and pts.shape[1]>=3:
            pts=pts[np.isfinite(pts[:,:3]).all(axis=1)]
            if len(pts)>=16:
                if r is None:
                    r=.5*np.mean(np.percentile(pts[:,:2],97,axis=0)-np.percentile(pts[:,:2],3,axis=0))
                p[2]+=np.clip(np.percentile(pts[:,2],90)-p[2],-.004,.013)
        if r is None or not np.isfinite(r): r=.054
        out.append({'p':p,'r':float(np.clip(r,.030,.090))})
    return out


def pose(p,r,theta,tilt,sign,depth):
    n=np.array([math.cos(theta),math.sin(theta),0.]); u=np.array([0.,0.,1.])
    a=-math.sin(tilt)*n-math.cos(tilt)*u
    b=sign*(math.cos(tilt)*n-math.sin(tilt)*u)
    rot=np.column_stack((a,b,np.cross(a,b)))
    link=p+r*n-depth*u-.145*a
    return link,unitquat(rot)


def dirs(arm):
    # Outside, near-outside diagonal, near, then alternatives for tight layouts.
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
    # Prefer zero wrist rotation. Try progressively different rim sectors at the tower.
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


def plan(robot,bowl,goal,attempt=0):
    c=bowl['p']; rr=bowl['r']; side='left' if c[0]<0 else 'right'
    arms=[side,'right' if side=='left' else 'left']
    r=rr*(.94 if attempt%2==0 else .88)
    dep=.012 if attempt%2==0 else .016
    for arm in arms:
        angles=dirs(arm); ds={}; tested=0
        if attempt: angles=angles[attempt%3:]+angles[:attempt%3]
        # Incline the wrist outboard of the lip. A more inclined pose shortens the reach to a far rim.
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
                        pl['land']=land
                        return pl
                    tested+=1
                if tested>=20: break
            if tested>=20: break
    return None


def settle(robot,arm,n):
    for _ in range(n): robot.step_joint_delta(arm,[0.]*6)


def above(b,z):
    p=b['p'].copy(); p[2]+=z
    return p


def lift_shift(robot,src,pl):
    # Only use a height-confirmed, isolated observation of the lifted bowl.
    seen=read_bowls(robot,True); p=src['p']; dz=pl['hi'][2]-pl['x'][2]
    candidates=[s['p'] for s in seen if np.linalg.norm(s['p'][:2]-p[:2])<.048 and .55*dz<s['p'][2]-p[2]<dz+.030]
    if len(candidates)!=1: return None
    delta=candidates[0]-p-np.array([0,0,dz]); delta[:2]*=.75
    mag=np.linalg.norm(delta[:2]); delta[:2]*=min(1.,.027/max(.00001,mag))
    delta[2]=np.clip(delta[2]*.5,-.012,.006)
    return delta


def execute(robot,b,pl,goal):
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
        if robot.move('stack_release_position',arm,dst,dq,slow=True):
            moved=True; break
        # If the last part of the descent is obstructed, keep the same XY alignment.
        middle=(dst+hover)*.5
        if robot.move('stack_short_descent',arm,middle,dq,slow=True):
            moved=True; break
    if not moved: return put_back()
    settle(robot,arm,4); robot.gripper(arm,1); settle(robot,arm,3)
    if not robot.move('stack_clear',arm,hover,dq,slow=True):
        robot.move('stack_clear_high',arm,hover+np.array([0,0,.018]),dq)
    if not robot.retreat_home(arm): return 'stop'
    return 'released'


def dist(a,b): return float(np.linalg.norm(a['p'][:2]-b['p'][:2]))


def layout(robot,bowls):
    rank=sorted(range(3),key=lambda i:sum(dist(bowls[i],b) for b in bowls)+.72*abs(bowls[i]['p'][0])+.35*bowls[i]['p'][1])
    backup=None
    for i in rank:
        base=bowls[i]; others=sorted([b for j,b in enumerate(bowls) if j!=i],key=lambda b:dist(base,b),reverse=True)
        first=plan(robot,others[0],above(base,.038))
        if first is None: continue
        if backup is None: backup=(base,others,first)
        if plan(robot,others[1],above(base,.055)) is not None: return base,others,first
        # In particular, a high second placement can be harder than a low first placement.
        other_first=plan(robot,others[1],above(base,.038))
        if other_first is not None and plan(robot,others[0],above(base,.055)) is not None:
            return base,others[::-1],other_first
    return backup


def policy(robot,memory):
    bowls=read_bowls(robot,False)
    if len(bowls)!=3: bowls=read_bowls(robot,True)
    if len(bowls)!=3: return 'three_bowls_not_resolved'
    design=layout(robot,bowls)
    if design is None: return 'no_connected_transfer'
    base,pending,ready=design; pending=list(pending); top={'p':base['p'].copy(),'r':base['r']}
    placed=0; tries=0
    while pending and tries<5 and robot.remaining_steps()>85:
        b=pending[0]; goal=above(top,.038)
        pl=ready if ready is not None else plan(robot,b,goal,max(0,tries-placed))
        ready=None
        if pl is None and placed:
            goal=above(top,.028); pl=plan(robot,b,goal,1)
        if pl is None: return 'no_connected_transfer'
        tries+=1; result=execute(robot,b,pl,goal)
        if result=='stop': return 'return_path_rejected'
        seen=read_bowls(robot,True)
        if result=='retry':
            if seen:
                closest=min(seen,key=lambda s:dist(s,b))
                if dist(closest,b)<.065 and dist(closest,top)>.72*base['r']: pending[0]=closest
            continue
        # Set aside the other unhandled source before checking whether this release landed off target.
        near=[s for s in seen if dist(s,top)<max(.030,.72*base['r'])]
        far=[s for s in seen if all(s is not n for n in near)]
        for k in range(1,len(pending)):
            if not far: break
            idx=min(range(len(far)),key=lambda j:dist(far[j],pending[k]))
            if dist(far[idx],pending[k])<.115: pending[k]=far.pop(idx)
        if far:
            pending[0]=min(far,key=lambda s:dist(s,b)); continue
        pending.pop(0); placed+=1
        est=base['p'][2]+.017*placed
        if near:
            upper=max(near,key=lambda s:s['p'][2]); correction=upper['p'][:2]-top['p'][:2]
            top['p'][:2]+=correction*min(.8,.016/max(.00001,np.linalg.norm(correction)))
            est=np.clip(upper['p'][2],est-.008,est+.018)
        top['p'][2]=est
    return 'stack_sequence_complete' if not pending else 'transfer_budget_reached'
