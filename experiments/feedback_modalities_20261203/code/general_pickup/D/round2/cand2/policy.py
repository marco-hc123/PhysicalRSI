import math
import numpy as np


def rotq(q):
    w,x,y,z = np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def quat(r):
    d=np.diag(r)
    t=[1+np.trace(r),1+d[0]-d[1]-d[2],1-d[0]+d[1]-d[2],1-d[0]-d[1]+d[2]]
    k=int(np.argmax(t)); a=.5*math.sqrt(max(0.,t[k])); s=4*a
    if k==0: q=[a,(r[2,1]-r[1,2])/s,(r[0,2]-r[2,0])/s,(r[1,0]-r[0,1])/s]
    elif k==1: q=[(r[2,1]-r[1,2])/s,a,(r[0,1]+r[1,0])/s,(r[0,2]+r[2,0])/s]
    elif k==2: q=[(r[0,2]-r[2,0])/s,(r[0,1]+r[1,0])/s,a,(r[1,2]+r[2,1])/s]
    else: q=[(r[1,0]-r[0,1])/s,(r[0,2]+r[2,0])/s,(r[1,2]+r[2,1])/s,a]
    q=np.array(q)/np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split())-{'pick','up','the','a','an','by','cm','10','object','lift'}


def target(obs,instruction):
    want=words(instruction); best=-1; cloud=None
    for o in obs.get('instances',[]):
        p=np.asarray(o.get('cloud',[]),dtype=float)
        if p.ndim!=2 or p.shape[1]<3: continue
        p=p[:,:3]; p=p[np.isfinite(p).all(axis=1)]
        if len(p)<3: continue
        sc=len(want & (words(o.get('name',''))|words(o.get('category',''))))
        if sc>best: best,cloud=sc,p
    return cloud


def site(c,table,attempt,instruction):
    xy=c[:,:2]; ctr=np.median(xy,axis=0); zmed=np.median(c[:,2])
    lo,hi=np.percentile(xy,[1,99],axis=0)
    pts=xy[((xy>=lo)&(xy<=hi)).all(axis=1)]
    if len(pts)<5: pts=xy
    _,axes=np.linalg.eigh(np.cov(pts.T)); m,n=axes[:,1],axes[:,0]
    u=(xy-ctr)@m; v=(xy-ctr)@n
    a,b=np.percentile(u,[2,98]); L=max(.001,b-a)
    width=max(.002,np.ptp(np.percentile(v,[3,97])))
    asp=L/width; top=float(np.percentile(c[:,2],85)); names=words(instruction)
    tw=bool(names & {'whisk','shovel','opener','spoon','fork','brush','wrench','spatula','screwdriver','pen','pliers','hammer'})
    tool=(asp>1.60 and top-table<.090) or (tw and asp>1.18) or 'opener' in names
    short=tool and ('opener' in names or (L<.100 and top-table<.040))
    if not tool:
        z=float(np.clip(zmed-.025,.785,.835))
        if attempt:
            ctr=.5*ctr+.25*(lo+hi); z=max(table+.012,z-.005)
        return np.r_[ctr,z],n,False,False
    bins=[]
    for f in np.linspace(.14,.86,13):
        x=a+f*L; half=min(.019,max(.0055,.073*L)); mask=abs(u-x)<=half
        if mask.sum()<max(4,.007*len(c)): continue
        vv=v[mask]; vl,vh=np.percentile(vv,[7,93]); w=vh-vl; y=.5*(vl+vh)
        h=float(np.percentile(c[mask,2],86)); near=[]
        for s in [-1,1]:
            nv=v[abs(u-(x+s*.8*half))<=.65*half]
            if len(nv)>=3: near.append(float(np.ptp(np.percentile(nv,[7,93]))))
        eff=.6*w+.4*max(near+[w]); filled=np.mean(abs(vv-y)<=max(.003,.24*w))
        score=eff+.015*abs(f-.5)+.30*max(0,.018-(h-table))+.006*(1-filled)+.45*max(0,.004-w)
        bins.append((float(score),float(f),float(x),float(y),h))
    h=top
    if bins:
        bins.sort(); pick=bins[0]
        if attempt:
            alt=[s for s in bins if abs(s[1]-pick[1])>=.15]
            if alt: pick=alt[min(attempt-1,len(alt)-1)]
        _,_,x,y,h=pick; ctr=ctr+x*m+y*n
    z=table+np.clip(.53*(h-table)-.002*min(attempt,2),.010-.001*min(attempt,2),.065)
    return np.r_[ctr,z],n,True,short


def base(arm):
    return rotq([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])


def reach(t,arm):
    v=np.array([t[0]+(.34 if arm=='left' else -.34),.48+t[1]])
    return v/np.linalg.norm(v) if np.linalg.norm(v)>.01 else np.array([0.,1.])


def yaw(r,a):
    c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]])@r


def incline(r,v,a):
    dx,dy=v; K=np.array([[0.,0.,-dx],[0.,0.,-dy],[dx,dy,0.]])
    return (np.eye(3)+math.sin(a)*K+(1-math.cos(a))*(K@K))@r


def standard(robot,t,n,tool):
    arms=('left','right') if t[0]<=0 else ('right','left')
    for group in range(4):
        choices=[]; idx=0
        for arm in arms:
            r=base(arm); a=math.atan2(n[1],n[0])-math.atan2(r[1,1],r[0,1]) if tool else 0.
            if group==0: angles=[a,a+math.pi] if tool else [0.]; tilt=0.
            elif group==1: angles=[a,a+math.pi,0.]; tilt=.32
            elif group==2: angles=[a+.43,a-.43,a+math.pi+.43,a+math.pi-.43,0.,math.pi]; tilt=0.
            else: angles=[a,a+math.pi,0.,.78,-.78,math.pi]; tilt=.50
            for angle in angles:
                R=yaw(r,angle)
                if tilt: R=incline(R,reach(t,arm),tilt)
                w=t-.145*R[:,0]; q=quat(R); idx+=1
                if not tool and group==0: cost=float(idx)
                else:
                    ik=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
                    if not ik['ok']: continue
                    cost=float(ik['joint_cost'])+.04*(arm!=arms[0])
                choices.append((cost,idx,arm,w,q))
        choices.sort(key=lambda s:(s[0],s[1]))
        for low in [False,True]:
            for _,_,arm,w,q in choices:
                z=w[2]+.045 if low else max(1.02,w[2]+.065)
                p=[float(w[0]),float(w[1]),float(z)]
                if robot.remaining_steps()<16: return None
                if robot.check_ik(arm,p,q) and robot.move('approach',arm,p,q): return arm,w.tolist(),q,None
    return None


def oblique(robot,t,n,attempt):
    arms=('left','right') if t[0]<=0 else ('right','left')
    # (inclination from vertical, heading reference, heading offset).
    batches=[[(.70,0,0.),(.64,1,0.),(.90,0,0.)],[(.38,1,0.),(.90,0,.48),(.90,0,-.48),(1.04,1,0.)],[(1.14,0,0.),(.68,1,math.pi),(.60,0,1.05),(.60,0,-1.05),(.10,1,0.)]]
    if attempt==1: batches=[batches[1],batches[0],batches[2]]
    weak=[]; moves=0
    for dz in [0.,.007]:
        tip=t+np.array([0.,0.,dz])
        for specs in batches:
            options=[]; idx=0
            for arm in arms:
                radial=reach(t,arm); rad=math.atan2(radial[1],radial[0]); major=math.atan2(-n[0],n[1])
                if math.cos(major-rad)<0: major+=math.pi
                for tilt,ref,off in specs:
                    b=(major if ref else rad)+off; c,s=math.cos(b),math.sin(b)
                    X=np.array([math.sin(tilt)*c,math.sin(tilt)*s,-math.cos(tilt)])
                    y0=np.array([-s,c,0.]); w=tip-.145*X
                    for sign in [1.,-1.]:
                        Y=sign*y0; q=quat(np.column_stack((X,Y,np.cross(X,Y))))
                        ik=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
                        if not ik['ok']: continue
                        cost=float(ik['joint_cost'])+.12*(1-abs(np.dot(n,Y[:2])))+.03*(arm!=arms[0]); idx+=1
                        options.append((cost,idx,arm,w,q,X,radial))
            options.sort(key=lambda x:(x[0],x[1]))
            for _,_,arm,w,q,X,radial in options:
                if robot.remaining_steps()<20 or moves>=4: return None
                lifts=[w+[0.,0.,.137], w+np.r_[-.047*radial,.132],w+np.r_[-.080*radial,.116]]
                lift=None
                for dest in lifts:
                    if robot.check_ik(arm,dest.tolist(),q,kinematic=True,details=True)['ok']:
                        lift=dest.tolist(); break
                if lift is None: continue
                for p in [w-.057*X+[0.,0.,.017],w+[0.,0.,.036]]:
                    p=p.tolist(); pre=robot.check_ik(arm,p,q,details=True)
                    if not pre['ok']: continue
                    descent=robot.check_ik(arm,w.tolist(),q,start=pre['end'],details=True)
                    if not descent['ok']:
                        if len(weak)<4: weak.append((arm,p,w.tolist(),q,lift))
                        continue
                    moves+=1
                    if robot.move('approach',arm,p,q): return arm,w.tolist(),q,lift
                    break
    # Contact-phase execution may allow a near-surface pose for which a generic route was rejected.
    for arm,p,w,q,lift in weak:
        if robot.remaining_steps()<24: break
        if robot.move('approach',arm,p,q): return arm,w,q,lift
    return None


def policy(robot,memory):
    instruction=robot.instruction(); obs=robot.observe_3d()
    for attempt in range(4):
        if robot.remaining_steps()<23: return 'budget_limited'
        if attempt or not obs.get('instances',[]): obs=robot.observe_3d(reobserve=True)
        c=target(obs,instruction)
        if c is None:
            if attempt==0: continue
            return 'target_not_detected'
        table=float(obs.get('z_table',.765))
        if not math.isfinite(table): table=.765
        tcp,n,tool,short=site(c,table,attempt,instruction)
        if short:
            plan=oblique(robot,tcp,n,attempt)
            if plan is None and robot.remaining_steps()>35: plan=standard(robot,tcp,n,True)
        else:
            plan=standard(robot,tcp,n,tool)
            if plan is None and robot.remaining_steps()>35: plan=oblique(robot,tcp,n,attempt)
        if plan is None:
            if attempt<2 and robot.remaining_steps()>35: continue
            return 'approach_plans_rejected'
        arm,w,q,special=plan
        robot.gripper(arm,1)
        if robot.move('contact',arm,w,q):
            robot.preclose_servo(arm,w,q,max_steps=8)
            robot.gripper(arm,0)
            rise=.153 if tool else .14
            heights=[max(1.06,w[2]+rise),max(1.06,w[2]+.12),w[2]+.113]
            dests=([special] if special is not None else [])+[[w[0],w[1],round(float(z),4)] for z in dict.fromkeys(heights)]
            for dest in dests:
                if robot.remaining_steps()<3: return 'budget_limited'
                if robot.move('lift',arm,dest,q): break
        if robot.remaining_steps()<25: return 'budget_limited'
        if not robot.retreat_home(arm): return 'retreat_plan_rejected'
        robot.gripper(arm,1)
        if robot.remaining_steps()<32: return 'budget_limited'
    return 'attempts_exhausted'
