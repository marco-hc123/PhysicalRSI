import math
import itertools
from collections import defaultdict
import numpy as np

ARMS = ('left','right')
BASE = {'left':[.613,-.3593,.6163,.3392], 'right':[.3814,-.6197,.3785,.572]}

def unit(v):
    v=np.asarray(v,float)
    return v/max(1.e-12,float(np.linalg.norm(v)))

def qm(a,b):
    w,x,y,z=a; W,X,Y,Z=b
    return np.array([w*W-x*X-y*Y-z*Z,w*X+x*W+y*Z-z*Y,w*Y-x*Z+y*W+z*X,w*Z+x*Y-y*X+z*W])

def orient(arm,yaw,tilt=0.,side=0.):
    # Tilt the tool's downward approach axis toward (side,1) in the table plane.
    q=qm([math.cos(yaw/2),0,0,math.sin(yaw/2)],unit(BASE[arm]))
    a=math.sin(tilt/2)/math.sqrt(1+side*side)
    return unit(qm([math.cos(tilt/2),a,-a*side,0],q)).tolist()

def wrist(tip,q):
    w,x,y,z=q
    return np.asarray(tip,float)-.145*np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])

def jaw_angle(arm):
    w,x,y,z=unit(BASE[arm])
    return math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))

def short(a):
    return (a+math.pi/2)%math.pi-math.pi/2

def kin(robot,arm,pos,q):
    return robot.check_ik(arm,list(pos),q,details=True,kinematic=True)['ok']

def points(o):
    p=np.asarray(o['cloud'],float)
    if p.ndim!=2 or p.shape[1]<3:return np.empty((0,3))
    p=p[:,:3];return p[np.all(np.isfinite(p),axis=1)]

def bin_info(o):
    p=points(o)
    if len(p)>40:
        lo,hi=np.percentile(p,[1,99],axis=0)
        mid=(lo+hi)/2
        if np.all((hi-lo)[:2]>.10):return (mid[:2],(hi-lo)[:2]/2,float(hi[2]))
    d=np.asarray(o.get('d',[.25,.16,.07]),float)
    return np.asarray(o['p'][:2],float),d[:2]/2,float(o['p'][2]+.5*d[2])

def bins_update(bins,scene):
    for o in sorted((s for s in scene if s['category']=='basket'),key=lambda s:s['p'][0]):
        b=bin_info(o)
        if not bins or min(np.linalg.norm(v[0]-b[0]) for v in bins)>.14:
            bins.append(b)
        else:
            j=np.argmin([np.linalg.norm(v[0]-b[0]) for v in bins])
            # Keep a stable box despite contents entering the segmentation.
            if .012<np.linalg.norm(bins[j][0]-b[0])<.10 and np.max(np.abs(bins[j][1]-b[1]))<.018:bins[j]=b

def inside(x,b):
    return bool(np.all(np.abs(x-b[0])<np.maximum(.035,b[1]-.008)))

def assign(items,bins,assigned):
    by=defaultdict(list)
    for o in items:by[o['category']].append(np.asarray(o['p'][:2]))
    cats=sorted((c for c in by if c not in assigned),key=lambda c:(-len(by[c]),c))
    free=[j for j in range(len(bins)) if j not in assigned.values()];cats=cats[:len(free)]
    if not cats:return
    def cost(perm):
        total=0.
        for cat,j in zip(cats,perm):
            b=bins[j];scores=[]
            for xy in by[cat]:
                d=xy-b[0];cross=(abs(b[0][0])>.13 and xy[0]*b[0][0]<0)
                scores.append(float(d@d)+(.19+abs(xy[0]) if cross else 0.)-1.8*inside(xy,b))
            total+=sum(scores)+.35*max(scores)
        return total
    best=min(itertools.permutations(free,len(cats)),key=cost)
    assigned.update(zip(cats,best))

def shape(o,table,n):
    p=points(o)
    if len(p)<6:return None
    xy=p[:,:2];mu=xy.mean(axis=0);S=(xy-mu).T@(xy-mu)/len(xy)
    vals,E=np.linalg.eigh(S);u,v=E[:,1],E[:,0];t=(xy-mu)@u;s=(xy-mu)@v
    l,h=np.percentile(t,[2,98]);span=h-l
    k=(l+h)*.5
    if n%4==2:k+=span*.11
    if n%4==3:k-=span*.12
    sel=np.abs(t-k)<max(.010,min(.023,.18*span))
    if np.count_nonzero(sel)>=5:a=np.percentile(s[sel],[8,92]).mean()
    else:a=np.median(s)
    center=mu+k*u+a*v
    local=p[np.linalg.norm(xy-center,axis=1)<.022]
    if len(local)<6:local=p
    top=float(np.percentile(local[:,2],87));bottom=max(table,min(float(np.percentile(p[:,2],5)),table+.015))
    z=bottom+.46*max(.008,top-bottom)
    z=float(np.clip(z-.002*(n%2),table+.008, max(table+.009,top-.003)))
    return center,z,math.atan2(u[1],u[0]),float(vals[1]/max(1.e-9,vals[0])),float(span)

def source_poses(robot,arm,sh,n):
    c,z,theta,ratio,span=sh
    delta=short(theta+math.pi/2-jaw_angle(arm));aligned=[delta,delta+math.pi]
    ys=(aligned+[0.,delta*.55,-.55,.55] if ratio>1.35 else [0.,delta,delta+math.pi,.65,-.65])
    front=c[1]>-.085
    ts=([.30,.0,.49] if front or n%3==1 else [.0,.24,.46])
    seen=set();good=[]
    for tilt in ts:
        for yaw in ys:
            key=round(short(yaw/2)*2,2),tilt
            if key in seen:continue
            seen.add(key);q=orient(arm,yaw,tilt);p=wrist([*c,z],q)
            ik=robot.check_ik(arm,p.tolist(),q,details=True,kinematic=True)
            if not ik['ok']:continue
            for rise in (.118,.086):
                hi=p+[0,0,rise]
                if kin(robot,arm,hi,q):
                    align=abs(short(jaw_angle(arm)+yaw-theta-math.pi/2)) if ratio>1.35 else 0.
                    score=align+.15*min(4.,ik['joint_cost'])+.4*abs(tilt-ts[0])+.18*(rise<.1)
                    good.append((score,p,hi,q,yaw));break
        if len(good)>=2:break
    good.sort(key=lambda x:x[0]);return good[:4]

def landing(arm,b,sh,sy,items,stage=False):
    c,z,theta,ratio,span=sh;bc,half,rim=b;sign=-1 if arm=='left' else 1
    dx=float(bc[0]);dy=float(bc[1]);side=float(np.clip((dx-sign*.33)*2.2,-.9,.9))
    if stage:
        q=orient(arm,sy);yield wrist([dx,dy,rim],q),q;return
    # Avoid an occupied spot without putting either end of a pen on a wall.
    slack=max(.0,min(.043,half[0]-.018-span/2));ix=0.
    occupied=[float(o['p'][0]-dx) for o in items if inside(np.asarray(o['p'][:2]),b)]
    if occupied:ix=-slack if sum(occupied)>0 else slack
    elif abs(dx)<.12:ix=sign*min(slack,.022)
    goal_yaw=sy+short(-theta) if span>.097 else sy
    # Rotate a long axis into the long dimension of the basket.
    yaws=[goal_yaw,goal_yaw+math.pi,0.,sy] if span>.097 else [sy,0.,short(sy),-.65,.65]
    high=float(rim+(.060 if span>.12 else .053))
    seen=set()
    for xx,yy,tilts in [(ix,.004,(.58,.78,.36,.93,0.)),(sign*min(.047,max(.014,slack)),-.012,(.78,.55,.96,.32))]:
        for tilt in tilts:
            for yaw in yaws:
                q=orient(arm,yaw,tilt,side);k=tuple(np.round(q,3))+(round(xx,3),round(yy,3))
                if k in seen:continue
                seen.add(k);yield wrist([dx+xx,dy+yy,high],q),q

def first_landings(robot,arm,b,sh,yaw,items,limit):
    r=[]
    for p,q in landing(arm,b,sh,yaw,items):
        if kin(robot,arm,p,q):
            r.append((p,q))
            if len(r)>=limit:break
    return r

def sort_one(robot,o,b,items,table,n):
    sh=shape(o,table,n)
    if sh is None:return
    c,z,theta,ratio,span=sh;bc=b[0];bx=bc[0]
    net=1.3*c[0]+bx
    order=list(ARMS if net<0 else reversed(ARMS))
    if abs(c[0])>.135 and bx*c[0]<0:order=sorted(ARMS,key=lambda a:(a=='left')!=(c[0]<0))
    if n%3==2 and abs(c[0])<.105:order.reverse()
    chosen=None;fallback=None
    for arm in order:
        poses=source_poses(robot,arm,sh,n)
        if poses and fallback is None:fallback=(arm,poses)
        for _,p,hi,q,yaw in poses[:3]:
            dests=first_landings(robot,arm,b,sh,yaw,items,4)
            if dests and robot.move('approach',arm,hi.tolist(),q):
                chosen=(arm,p,hi,q,yaw,dests);break
        if chosen is not None:break
    if chosen is None and fallback is not None and bc[0]*c[0]<0 and abs(c[0])>.09:
        arm,poses=fallback
        for _,p,hi,q,yaw in poses[:2]:
            if robot.move('approach',arm,hi.tolist(),q):chosen=(arm,p,hi,q,yaw,[]);break
    if chosen is None:return
    arm,p,hi,q,yaw,dests=chosen
    if robot.opening(arm)<.90:robot.gripper(arm,1)
    if not robot.move('contact',arm,p.tolist(),q):robot.retreat_home(arm);return
    robot.preclose_servo(arm,p.tolist(),q,max_steps=10)
    robot.steady_close(arm)
    ok=robot.move('lift',arm,(p+[0,0,.034]).tolist(),q,slow=True)
    if ok:ok=robot.move('lift',arm,hi.tolist(),q,slow=True)
    held=ok and robot.opening(arm)>.004
    placed=False
    if held:
        tested=set()
        if dests:
            for dp,dq in itertools.chain(dests,landing(arm,b,sh,yaw,items)):
                key=tuple(np.round(dp,4))+tuple(np.round(dq,4))
                if key in tested:continue
                if len(tested)>=18:break
                tested.add(key)
                if len(tested)>len(dests) and not kin(robot,arm,dp,dq):continue
                if robot.move('transport',arm,dp.tolist(),dq,slow=True):
                    # Short vertical finish reduces horizontal release velocity.
                    low=dp-[0,0,.012]
                    robot.move('settle_above_basket',arm,low.tolist(),dq,slow=True)
                    robot.gripper(arm,1);placed=True
                    robot.move('clear_basket',arm,(dp+[0,0,.022]).tolist(),dq)
                    break
        # If a cross-body route failed, place at a reachable free transfer spot.
        if not placed and abs(c[0])>.10 and (bx*c[0]<=0 or abs(c[0]-bx)>.28):
            sg=1 if bx>=0 else -1
            spots=[np.array([x,y]) for x in (sg*.025,0.,-sg*.035) for y in (-.17,-.22,-.13)]
            others=[np.asarray(i['p'][:2]) for i in items if i is not o]
            spots.sort(key=lambda s:-min([np.linalg.norm(t-s) for t in others]+[.22]))
            for spot in spots[:4]:
                dp=wrist([*spot,max(table+.048,z+.026)],q)
                if robot.move('transfer_spot',arm,dp.tolist(),q,slow=True):robot.gripper(arm,1);placed=True;break
    if not placed:
        robot.move('recover_above_source',arm,hi.tolist(),q,slow=True)
        robot.gripper(arm,1)
    robot.retreat_home(arm)

def policy(robot,memory):
    bins=[];assigned={};tries=[];idle=0
    for turn in range(35):
        if robot.remaining_steps()<58:break
        obs=robot.observe_3d(reobserve=bool(turn));scene=obs['instances'];table=float(obs.get('z_table',.765))
        if not .72<table<.82:table=.765
        bins_update(bins,scene)
        items=[o for o in scene if o['category']!='basket' and len(o['cloud'])>=6]
        assign(items,bins,assigned);choices=[]
        for o in items:
            cat=o['category'];xy=np.asarray(o['p'][:2],float)
            if cat not in assigned:continue
            b=bins[assigned[cat]]
            if inside(xy,b):continue
            history=[t for t,c,v in tries if c==cat and np.linalg.norm(v-xy)<.034]
            n=len(history)
            if n>=4:continue
            d=xy-b[0];cross=float(xy[0]*b[0][0]<-.012)
            cost=float(d@d)+.22*cross+.41*n+.13*bool(history and history[-1]==turn-1)
            choices.append((cost,o,b,n))
        if not choices:
            idle+=1
            if idle>=2:break
            continue
        idle=0;_,o,b,n=min(choices,key=lambda v:v[0]);tries.append((turn,o['category'],np.array(o['p'][:2])))
        sort_one(robot,o,b,items,table,n)
    for arm in ARMS:
        if robot.remaining_steps()<5:break
        if robot.opening(arm)<.82:robot.gripper(arm,1)
        state=robot.observe_3d()['state']
        if np.max(np.abs(np.asarray(state[arm+'_arm_joint_state'])-state['initial'][arm]))>.08:robot.retreat_home(arm)
    return 'program_complete'
