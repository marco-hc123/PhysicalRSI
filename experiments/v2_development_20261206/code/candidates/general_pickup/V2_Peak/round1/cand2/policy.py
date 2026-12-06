import math
import numpy as np


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()) - {'pick','up','the','a','an','by','cm','10','object','lift'}


def read(obs, want):
    best = None
    rank = None
    for o in obs.get('instances', []):
        c = np.asarray(o.get('cloud', []), dtype=float)
        if c.ndim != 2 or c.shape[1] < 3: continue
        c = c[:, :3]
        c = c[np.isfinite(c).all(axis=1)]
        if len(c) < 3: continue
        name = words(o.get('name', ''))
        sc = (len(want & (name | words(o.get('category','')))),len(want & name))
        if rank is None or sc > rank: rank,best = sc,c
    return best


def rot(q):
    w,x,y,z = np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def quat(r):
    d = np.diag(r)
    t = [1+np.trace(r),1+d[0]-d[1]-d[2],1-d[0]+d[1]-d[2],1-d[0]-d[1]+d[2]]
    k = int(np.argmax(t)); a = .5*math.sqrt(t[k]); s = 4*a
    if k == 0: q = [a,(r[2,1]-r[1,2])/s,(r[0,2]-r[2,0])/s,(r[1,0]-r[0,1])/s]
    elif k == 1: q = [(r[2,1]-r[1,2])/s,a,(r[0,1]+r[1,0])/s,(r[0,2]+r[2,0])/s]
    elif k == 2: q = [(r[0,2]-r[2,0])/s,(r[0,1]+r[1,0])/s,a,(r[1,2]+r[2,1])/s]
    else: q = [(r[1,0]-r[0,1])/s,(r[0,2]+r[2,0])/s,(r[1,2]+r[2,1])/s,a]
    q = np.asarray(q)/np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def base(arm):
    return rot([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])


def yaw(r,a):
    c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]])@r


def incline(r,direction,a):
    if not a: return r
    dx,dy = direction/max(1e-8,np.linalg.norm(direction))
    K=np.array([[0.,0.,-dx],[0.,0.,-dy],[dx,dy,0.]])
    return (np.eye(3)+math.sin(a)*K+(1-math.cos(a))*(K@K))@r


def frame(c,robust=True):
    xy=c[:,:2]; ctr=np.median(xy,axis=0)
    lo,hi=np.percentile(xy,[1,99],axis=0)
    core=xy[((xy>=lo)&(xy<=hi)).all(axis=1)] if robust else xy
    if len(core)<5: core=xy
    _,axes=np.linalg.eigh(np.cov(core.T))
    m,n=axes[:,1],axes[:,0]
    return ctr,m,n,(xy-ctr)@m,(xy-ctr)@n,lo,hi


def regular_site(c,table,attempt,want):
    ctr,m,n,u,v,lo,hi=frame(c)
    a,b=np.percentile(u,[2,98]); L=max(.001,b-a)
    width=max(.002,np.ptp(np.percentile(v,[3,97])))
    top=float(np.percentile(c[:,2],85))
    toolword=bool(want & {'whisk','shovel','opener','spoon','fork','brush','wrench','spatula','screwdriver','pen','pliers','hammer'})
    tool=(L/width>1.60 and top-table<.090) or (toolword and L/width>1.18)
    if not tool:
        z=float(np.clip(np.median(c[:,2])-.025,.785,.835))
        if attempt:
            ctr=.5*ctr+.25*(lo+hi); z=max(table+.012,z-.005)
        return np.r_[ctr,z],n,False
    slices=[]
    for f in np.linspace(.14,.86,13):
        x=a+f*L; half=min(.019,max(.0055,.073*L)); mask=abs(u-x)<=half
        if mask.sum()<max(4,.007*len(c)): continue
        vv=v[mask]; low,high=np.percentile(vv,[7,93]); w=high-low; y=.5*(low+high)
        h=float(np.percentile(c[mask,2],86)); side=[]
        for sign in [-1,1]:
            mv=v[abs(u-(x+sign*.8*half))<=.65*half]
            if len(mv)>=3: side.append(np.ptp(np.percentile(mv,[7,93])))
        eff=.6*w+.4*max(side+[w]); inside=np.mean(abs(vv-y)<=max(.003,.24*w))
        cost=eff+.015*abs(f-.5)+.30*max(0,.018-(h-table))+.006*(1-inside)+.45*max(0,.004-w)
        slices.append((cost,f,x,y,h))
    h=top
    if slices:
        slices.sort(); pick=slices[0]
        if attempt:
            alt=[s for s in slices if abs(s[1]-pick[1])>=.15]
            if alt: pick=alt[min(attempt-1,len(alt)-1)]
        _,_,x,y,h=pick; ctr=ctr+x*m+y*n
    z=table+np.clip(.53*(h-table)-.002*min(attempt,2),.010-.001*min(attempt,2),.065)
    return np.r_[ctr,z],n,True


def regular_approach(robot,tcp,n,tool):
    arms=('left','right') if tcp[0]<=0 else ('right','left')
    for group in range(4):
        choices=[]
        for arm in arms:
            r=base(arm); al=math.atan2(n[1],n[0])-math.atan2(r[1,1],r[0,1]) if tool else 0.
            reach=np.array([tcp[0]+(.34 if arm=='left' else -.34),.48+tcp[1]])
            if np.linalg.norm(reach)<.01: reach=np.array([0.,1.])
            if group==0: angles=[al,al+math.pi] if tool else [0.]; tilt=0.
            elif group==1: angles=[al,al+math.pi,0.]; tilt=.32
            elif group==2: angles=[al+.43,al-.43,al+math.pi+.43,al+math.pi-.43,0.,math.pi]; tilt=0.
            else: angles=[al,al+math.pi,0.,.78,-.78,math.pi]; tilt=.50
            for angle in angles:
                R=incline(yaw(r,angle),reach,tilt); w=tcp-.145*R[:,0]; q=quat(R)
                if not tool and group==0: cost=float(arm!=arms[0])
                else:
                    kin=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
                    if not kin['ok']: continue
                    cost=float(kin['joint_cost'])+.04*(arm!=arms[0])
                choices.append((cost,arm,w,q))
        choices.sort(key=lambda c:c[0])
        for low in [False,True]:
            for _,arm,w,q in choices:
                z=w[2]+.045 if low else max(1.02,w[2]+.065); pos=[w[0],w[1],z]
                if not robot.check_ik(arm,pos,q): continue
                if robot.remaining_steps()<12: return None
                if robot.move('approach',arm,pos,q): return arm,w,q
    return None


def component(c,table):
    # Keep the largest spatially connected above-table patch in a box cloud.
    pts=c[c[:,2]>table+.009]
    if len(pts)<20: return c
    ij=np.floor(pts/.014).astype(int); bins={}
    for i,p in enumerate(ij): bins.setdefault(tuple(p),[]).append(i)
    best=[]
    while bins:
        key,ids=bins.popitem(); todo=[key]; group=list(ids)
        while todo:
            x,y,z=todo.pop()
            for i in (-1,0,1):
                for j in (-1,0,1):
                    for k in (-1,0,1):
                        key=(x+i,y+j,z+k); ids=bins.pop(key,None)
                        if ids is not None: group.extend(ids); todo.append(key)
        if len(group)>len(best): best=group
    return pts[best] if len(best)>=20 else pts


def carton_site(c,table,trial):
    c=component(c,table); z=c[:,2]; top=float(np.percentile(z,97)); h=max(.025,top-table)
    band=c[(z>=top-min(.055,.48*h))&(z<=top+.002)]
    if len(band)<10: band=c
    ctr,m,n,u,v,_,_=frame(band)
    # Center the pinch on the upper section rather than the visible front face.
    cut=top-min(.035,.28*h) if trial!=1 else top-min(.019,.16*h)
    near=np.abs(band[:,2]-cut)<.014
    if near.sum()<8: near=np.ones(len(u),dtype=bool)
    ctr=ctr+np.mean(np.percentile(u[near],[4,96]))*m+np.mean(np.percentile(v[near],[4,96]))*n
    return np.r_[ctr,max(table+.014,cut)],n,max(.071,top-cut+.055)


def shaft_site(c,table,trial,mode):
    ctr,m,n,u,v,_,_=frame(c,mode!='shaft')
    if m[np.argmax(np.abs(m))]<0: m=-m; u=-u
    a,b=np.percentile(u,[2,98]); L=max(.001,b-a)
    half=float(np.clip(.078*L,.008,.017)); options=[]
    for f in np.linspace(.13,.87,23):
        s=a+f*L; mask=abs(u-s)<half
        if mask.sum()<max(5,min(20,int(.018*len(c)))): continue
        vv=v[mask]; lo,hi=np.percentile(vv,[5,95]); w=hi-lo; y=.5*(lo+hi); side=[]
        for d in (-half,half):
            nei=v[abs(u-s-d)<half]
            if len(nei)>=4: side.append(np.ptp(np.percentile(nei,[5,95])))
        broad=max([w]+side); inside=np.mean(abs(vv-y)<=max(.003,.32*w))
        if mode=='thin':
            # For a flat loop even the empty space between its sides is pinchable.
            ideal=.022 if trial!=1 else .013
            cost=abs(w-ideal)+.5*(broad-w)+.010*abs(f-.50)
        elif mode=='jointed':
            # Prefer the solid junction over the gap between paired grips.
            cost=.45*abs(w-.028)+.032*abs(f-.50)+.038*(1-inside)+.7*max(0.,w-.048)+.3*(broad-w)
        else:
            cost=max(w,.016)+.6*(broad-w)+.017*abs(f-.5)+.9*max(0.,.012-w)+.022*max(0.,.45-inside)
        options.append((cost,s,y))
    if options:
        options.sort(); pick=options[0]
        if trial and mode!='thin':
            others=[p for p in options if abs(p[1]-pick[1])>min(.036,.13*L)]
            if others and trial%2: pick=others[0]
        _,s,y=pick; ctr=ctr+s*m+y*n
    dist=np.linalg.norm(c[:,:2]-ctr,axis=1); near=c[dist<=.016,2]
    if len(near)<8: near=c[np.argsort(dist)[:20],2]
    top=float(np.percentile(near,90))
    if mode=='thin': z=table+np.clip(.48*(top-table),.003,.009)-.001*min(2,trial)
    elif mode=='jointed': z=table+np.clip(.40*(top-table),.006,.026)-.001*min(2,trial)
    else: z=table+np.clip(.53*(top-table),.017,.10)-.002*bool(trial)
    return np.r_[ctr,z],n,.065


def guided(robot,tcp,n,clear,mode):
    arms=('left','right') if tcp[0]<=0 else ('right','left'); pi=math.pi
    narrow=mode in ('thin','jointed'); fallback=None
    for tilts,offsets in [([0.] if narrow else [0.,.32],[0.,pi]),([.21,.45],[0.,pi]),([0.,.55],[.43,-.43,pi+.43,pi-.43]),([.55,.72],[0.,pi,pi/2,-pi/2])]:
        plans=[]
        for ia,arm in enumerate(arms):
            r=base(arm); reach=tcp[:2]-np.array([-.29 if arm=='left' else .29,-.46])
            if narrow:
                # Exact vertical tool X axis keeps the two fingertip bottoms level.
                x=np.array([0.,0.,-1.]); y=np.r_[n,0.]; rr=np.column_stack((x,y,np.cross(x,y)))
                al=0.
            else:
                rr=r; al=math.atan2(n[1],n[0])-math.atan2(r[1,1],r[0,1])
            for angle in offsets:
                for tilt in tilts:
                    R=incline(yaw(rr,al+angle),reach,tilt); q=quat(R); w=tcp-.145*R[:,0]
                    app=w.copy(); app[2]+=clear if tilt<.5 or mode=='carton' else .050
                    co=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
                    if not co['ok']: continue
                    ap=robot.check_ik(arm,app.tolist(),q,kinematic=True,details=True)
                    if not ap['ok']: continue
                    cost=.6*co['joint_cost']+.4*ap['joint_cost']+.45*ia+.28*tilt
                    plans.append((cost,arm,app,w,q))
        for _,arm,app,w,q in sorted(plans,key=lambda p:p[0])[:8]:
            ap=robot.check_ik(arm,app.tolist(),q,details=True)
            if not ap['ok']: continue
            if fallback is None: fallback=(arm,app,w,q)
            if not robot.check_ik(arm,w.tolist(),q,start=ap['end'],details=True)['ok']: continue
            if robot.remaining_steps()<18: return None
            if robot.move('approach',arm,app.tolist(),q): return arm,w,q
    if fallback and robot.remaining_steps()>22:
        arm,app,w,q=fallback
        if robot.move('approach',arm,app.tolist(),q): return arm,w,q
    return None


def classify(c,table,want):
    ctr,m,n,u,v,lo,hi=frame(c); L=np.ptp(np.percentile(u,[2,98])); W=np.ptp(np.percentile(v,[2,98])); z=np.percentile(c[:,2],[2,98])
    if 'carton' in want and z[1]-table>.065: return 'carton'
    if z[1]-table<.016 and z[1]-z[0]<.012 and L>1.3*W: return 'thin'
    if want & {'crimper','pliers','tongs','shears'} and L>1.4*W: return 'jointed'
    if L>.18 and L>1.6*max(W,.006) and (z[1]-z[0]<.075 or want & {'saucepan','pan','shovel','whisk','spatula','hammer'}): return 'shaft'
    return 'regular'


def raise_load(robot,arm,w,q,mode,tool):
    rise=.153 if mode=='regular' and tool else .14
    slow=mode in ('thin','carton','jointed')
    zs=dict.fromkeys(round(float(z),4) for z in [max(1.06,w[2]+rise),max(1.06,w[2]+.12),w[2]+(.113 if mode=='regular' else .115)])
    inward=np.array([-.29 if arm=='left' else .29,-.46])-w[:2]; inward/=max(.001,np.linalg.norm(inward))
    moves=[(w[:2],z) for z in zs]
    if mode!='regular': moves += [(w[:2]+back*inward,w[2]+h) for back,h in [(.045,.14),(.08,.125)]]
    for xy,z in moves:
        if robot.remaining_steps()<2: break
        if robot.move('lift',arm,[*xy,z],q,slow=slow):
            if mode!='regular' and robot.opening(arm)>.025 and robot.remaining_steps()>8:
                robot.move('lift',arm,[*(xy+.035*inward),z+.05],q,slow=True)
            break


def policy(robot,memory):
    want=words(robot.instruction()); obs=robot.observe_3d(); family=None
    for trial in range(4):
        if trial or not obs.get('instances',[]): obs=robot.observe_3d(reobserve=True)
        c=read(obs,want)
        if c is None and robot.remaining_steps()>35:
            obs=robot.observe_3d(reobserve=True); c=read(obs,want)
        if c is None: return 'target_not_detected'
        table=float(obs.get('z_table',.765))
        if not math.isfinite(table): table=.765
        if family is None: family=classify(c,table,want)
        mode=family; tool=True
        if mode=='regular':
            tcp,n,tool=regular_site(c,table,trial,want); plan=regular_approach(robot,tcp,n,tool)
        else:
            if mode=='carton': tcp,n,clear=carton_site(c,table,trial)
            else: tcp,n,clear=shaft_site(c,table,trial,mode)
            plan=guided(robot,tcp,n,clear,mode)
        if plan is None:
            if trial<2 and robot.remaining_steps()>50: continue
            return 'no_approach'
        arm,w,q=plan; robot.gripper(arm,1)
        if robot.move('contact',arm,w.tolist(),q,slow=mode=='carton'):
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8)
            robot.gripper(arm,0)
            if mode=='thin' and robot.opening(arm)<.012 and robot.remaining_steps()>55:
                # Empty pinch: one short depth correction before withdrawing.
                robot.gripper(arm,1); lower=w.copy(); lower[2]-=.0035
                if robot.move('contact',arm,lower.tolist(),q,slow=True):
                    w=lower; robot.preclose_servo(arm,w.tolist(),q,max_steps=5)
                robot.gripper(arm,0)
            if mode!='regular' and robot.opening(arm)>.015 and robot.remaining_steps()>16: robot.steady_close(arm)
            if mode=='regular' or robot.opening(arm)>.009:
                raise_load(robot,arm,w,q,mode,tool)
        if robot.remaining_steps()<25: return 'budget_limited'
        if mode!='regular': robot.gripper(arm,1)
        if not robot.retreat_home(arm): return 'retreat_plan_rejected'
        if mode=='regular': robot.gripper(arm,1)
        if robot.remaining_steps()<35: return 'budget_limited'
    return 'attempts_exhausted'
