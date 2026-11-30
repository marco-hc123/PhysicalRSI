import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
BASE={'left':(.613,-.3593,.6163,.3392),'right':(.3814,-.6197,.3785,.572)}

def mat(q):
    w,x,y,z=np.asarray(q,float)/max(np.linalg.norm(q),1e-12)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def quat(r):
    a,b,c=r[0];d,e,f=r[1];g,h,i=r[2]
    k=np.array([[a-e-i,b+d,c+g,h-f],[b+d,e-a-i,f+h,c-g],[c+g,f+h,i-a-e,d-b],[h-f,c-g,d-b,a+e+i]])
    v=np.linalg.eigh(k)[1][:,-1][[3,0,1,2]]
    return (v if v[0]>=0 else -v).tolist()

def yaw(r,angle):
    c=math.cos(angle);s=math.sin(angle)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]])@r

def tilted(r,arm,xy):
    v=np.asarray(xy)-np.array([-.32 if arm=='left' else .32,-.34]);v=v/max(np.linalg.norm(v),.001)
    axis=np.array([v[1],-v[0],0.]);x,y,z=axis
    k=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return (np.eye(3)+math.sin(.32)*k+(1-math.cos(.32))*(k@k))@r

def xy(o):
    return np.array(o['p'][:2],float)

def cloud(o):
    v=np.asarray(o.get('cloud',[]),float).reshape(-1,3)
    return v[np.isfinite(v).all(1)]

def frame(b):
    p=b['p'];r=mat(p[3:7]) if len(p)>=7 else np.eye(3)
    a=math.atan2(r[1,0],r[0,0]);c=math.cos(a);s=math.sin(a)
    h=np.array([[c,-s],[s,c]])
    dims=b.get('d')
    if dims is None or len(dims)<2 or min(dims[:2])<=0:
        v=cloud(b);dims=np.ptp((v[:,:2]-xy(b))@h,axis=0) if len(v)>3 else [.18,.16]
    return h,np.maximum(.03,np.array(dims[:2],float)/2)

def inside(o,b):
    h,ext=frame(b)
    return bool(np.all(np.abs((xy(o)-xy(b))@h)<ext-.010))

def update(inst,baskets,assigned):
    seen=sorted((b for b in inst if b['category']=='basket'),key=lambda b:tuple(xy(b)))
    unused=set(range(len(baskets)))
    for b in seen:
        i=min(unused,key=lambda j:np.linalg.norm(xy(baskets[j])-xy(b)),default=None)
        if i is not None and np.linalg.norm(xy(baskets[i])-xy(b))<.085:
            baskets[i]=b;unused.remove(i)
        elif len(baskets)<3:
            baskets.append(b)
    groups=defaultdict(list)
    for o in inst:
        if o['category']!='basket' and o['category'] not in assigned:
            groups[o['category']].append(o)
    free=sorted(set(range(len(baskets)))-set(assigned.values()))
    cats=sorted(groups,key=lambda c:(-sum(any(inside(o,baskets[i]) for i in free) for o in groups[c]),-len(groups[c]),c))[:len(free)]
    def cost(perm):
        v=0.
        for c,i in zip(cats,perm):
            b=baskets[i];p=xy(b)
            for o in groups[c]:
                t=xy(o);cross=min(max(0.,max(t[0],p[0])-.05),max(0.,-min(t[0],p[0])-.05))
                v+=np.linalg.norm(t-p)+1.8*cross-3.*inside(o,b)
        return v
    if cats:
        assigned.update(zip(cats,min(itertools.permutations(free,len(cats)),key=cost)))

def pick_shape(o,table,trial):
    v=cloud(o)
    if len(v)<4:return None
    if len(v)>60:
        lo,hi=np.percentile(v,[1,99],axis=0);w=v[np.all((v>=lo-.002)&(v<=hi+.002),axis=1)]
        if len(w)>30:v=w
    x=v[:,:2];mean=x.mean(0);eig,axes=np.linalg.eigh(np.cov((x-mean).T));uv=(x-mean)@axes
    lo,hi=np.percentile(uv,[3,97],axis=0);mid=(lo+hi)*.5
    best=None
    for f in ((0.,) if trial==0 else (.15,-.15,.0)):
        u=mid[1]+f*(hi[1]-lo[1]);section=uv[np.abs(uv[:,1]-u)<=max(.010,min(.019,.27*(hi[1]-lo[1])))]
        if len(section)<4:continue
        s,t=np.percentile(section[:,0],[5,95]);score=t-s+.012*abs(f)-(.001 if trial and f!=0 else 0.)
        if best is None or score<best[0]:best=(score,u,(s+t)/2)
    if best is not None:mid=np.array([best[2],best[1]])
    pt=mean+axes@mid;rr=np.linalg.norm(x-pt,axis=1);local=v[rr<=.016]
    if len(local)<8:local=v[np.argsort(rr)[:min(24,len(v))]]
    top=float(np.percentile(local[:,2],90));floor=table
    if not np.isfinite(floor) or not -.008<=top-floor<=.23:floor=min(.765,top-.012)
    z=max(floor+.011,min(top-.006,floor+.54*max(.0,top-floor)))-min(trial,1)*.004
    return np.r_[pt,z],axes[:,0],float(eig[1]/max(1e-9,eig[0])),max(.012,min(.067,z-floor)),min(.061,max(.013,(hi[0]-lo[0])*.5))

def drop_points(b,arm,inst,table,under,radius):
    center=xy(b);h,ext=frame(b);v=cloud(b)
    rim=float(np.percentile(v[:,2],97)) if len(v)>5 else table+.07
    rim=np.clip(rim,table+.035,table+.155)
    others=[o for o in inst if o['category']!='basket' and inside(o,b)]
    avail=np.maximum(0.,np.minimum(ext-(radius+.013),ext*.59))
    side=-1 if arm=='left' else 1
    offsets=[(0.,0.),(.8,0.),(-.8,0.),(.65,-.7),(-.65,-.7),(.5,.70),(-.5,.70),(0.,-.8)]
    ranked=[]
    for f in offsets:
        pos=center+h@(avail*np.array(f));gap=min((np.linalg.norm(pos-xy(o)) for o in others),default=.2)
        score=1.6*max(.0,2*radius+.020-gap)+.26*np.linalg.norm(pos-center)-(.27 if abs(center[0])<.12 else .08)*side*(pos[0]-center[0])+.14*(pos[1]-center[1])
        z=rim+under+.014
        for o in others:
            if np.linalg.norm(xy(o)-pos)<radius+.027:
                w=cloud(o)
                if len(w):z=max(z,float(np.percentile(w[:,2],90))+under+.012)
        ranked.append((score,np.r_[pos,min(z,table+.205)]))
    return [p for _,p in sorted(ranked,key=lambda k:k[0])]

def kin(robot,arm,w,q):
    a=robot.check_ik(arm,w.tolist(),q,details=True,kinematic=True)
    return float(a['joint_cost']) if a['ok'] else None

def grips(robot,arm,shape,trial):
    p,minor,ratio,_,_=shape;base=mat(BASE[arm]);delta=math.atan2(minor[1],minor[0])-math.atan2(base[1,1],base[0,1]);delta=(delta+math.pi/2)%math.pi-math.pi/2
    rotations=[base]
    if ratio>1.22:rotations.extend([yaw(base,delta),yaw(base,delta+math.pi)])
    elif trial:rotations.append(yaw(base,.70))
    rotations.append(tilted(rotations[1] if len(rotations)>1 else base,arm,p[:2]))
    opts=[]
    for j,r in enumerate(rotations):
        q=quat(r);w=p-.145*r[:,0];c=kin(robot,arm,w,q)
        if c is None:continue
        high=w+np.array([0.,0.,.066]);ch=kin(robot,arm,high,q)
        if ch is None:
            high=w+[0,0,.046];ch=kin(robot,arm,high,q)
            if ch is None:continue
        alignment=abs(np.dot(r[:2,1],minor))/max(.001,np.linalg.norm(r[:2,1]))
        score=.10*(c+ch)+min(2.4,max(0.,ratio-1.1))*(1.-min(1.,alignment))+.21*(j==len(rotations)-1)
        opts.append((score,w,high,r,q))
    return sorted(opts,key=lambda o:o[0])

def releases(robot,arm,points,pickrot):
    base=mat(BASE[arm]);rots=[pickrot]
    if np.linalg.norm(base-pickrot)>.12:rots.append(base)
    rots.append(tilted(base,arm,points[0][:2]));out=[]
    for idx,r in enumerate(rots):
        q=quat(r);found=0
        for j,p in enumerate(points):
            w=p-.145*r[:,0];k=kin(robot,arm,w,q)
            if k is not None:
                out.append((.08*k+.10*idx+.07*j,w,q));found+=1
                if found>=2:break
    return sorted(out,key=lambda t:t[0])

def policy(robot,memory):
    baskets=[];assigned={};history=[];active=None
    parked={a:True for a in ARMS};last={a:None for a in ARMS};opened={a:robot.opening(a)>.80 for a in ARMS};scale={a:float(robot.opening(a)) for a in ARMS}
    empty_views=0
    def home(a):
        if robot.retreat_home(a):parked[a]=True;last[a]=None
    def op(a):
        robot.gripper(a,1);opened[a]=True;scale[a]=max(scale[a],float(robot.opening(a)))
    for turn in range(40):
        if robot.remaining_steps()<14:break
        view=robot.observe_3d(reobserve=turn>0);inst=view['instances'];table=float(view.get('z_table',.765))
        if not np.isfinite(table):table=.765
        update(inst,baskets,assigned);waiting=[];counts=defaultdict(int)
        for o in inst:
            cat=o['category']
            if cat not in assigned:continue
            b=baskets[assigned[cat]]
            if inside(o,b):continue
            prior=[k for k,(c,p) in enumerate(history) if cat==c and np.linalg.norm(xy(o)-p)<.030]
            counts[cat]+=1
            if len(prior)<3 and len(o.get('cloud',[]))>=4:waiting.append((o,b,len(prior)))
        candidates=[]
        for o,b,n in waiting:
            p=xy(o);d=xy(b)
            for a in ARMS:
                side=-1 if a=='left' else 1
                start=last[a] if last[a] is not None else np.array([side*.29,-.25]);cross=max(0.,-min(side*p[0],side*d[0])-.035)
                cost=.83*np.linalg.norm(p-d)+.50*np.linalg.norm(start-p)+2.6*cross+(.10 if active and active!=a else 0.)+.034*min(5,counts[o['category']])+n*.57
                candidates.append((cost,o,b,n,a))
        chosen=None;shape_cache={}
        for _,o,b,n,a in sorted(candidates,key=lambda v:v[0]):
            key=(o['category'],*xy(o),n)
            if key not in shape_cache:shape_cache[key]=pick_shape(o,table,n)
            s=shape_cache[key]
            if s is None:continue
            points=drop_points(b,a,inst,table,s[3],s[4]);opts=grips(robot,a,s,n)
            other='left' if a=='right' else 'right'
            for _,w,high,r,q in opts:
                dest=releases(robot,a,points,r)
                if not dest:continue
                if not parked[other] and last[other] is not None and min(np.linalg.norm(last[other]-xy(o)),np.linalg.norm(last[other]-xy(b)))<.22:home(other)
                if robot.move('approach',a,high.tolist(),q):
                    chosen=(o,a,w,high,q,dest,points);parked[a]=False;active=a;last[a]=xy(o);break
            if chosen is not None or robot.remaining_steps()<14:break
        if chosen is None:
            empty_views+=1
            for a in ARMS:
                if not parked[a]:home(a)
            if empty_views>=2:break
            continue
        empty_views=0;o,a,w,high,q,dest,points=chosen;history.append((o['category'],xy(o)))
        if not opened[a]:op(a)
        if not robot.move('contact',a,w.tolist(),q):
            if not robot.move('recover_above_source',a,high.tolist(),q):home(a)
            continue
        robot.preclose_servo(a,w.tolist(),q,max_steps=5);robot.steady_close(a);opened[a]=False
        up=robot.move('lift',a,high.tolist(),q)
        if not up:
            up=robot.move('lift',a,(w+[0,0,.036]).tolist(),q,slow=True)
        if not up or robot.opening(a)<(.011 if scale[a]>.22 else .0013):
            op(a)
            if not up:home(a)
            continue
        placed=False
        for _,dw,dq in dest:
            if robot.move('transport',a,dw.tolist(),dq):
                op(a);last[a]=np.asarray(dw[:2]);placed=True;break
        if not placed:
            for p in points[:3]:
                rr=tilted(mat(BASE[a]),a,p[:2]);dw=p-.145*rr[:,0]+[0,0,.025];dq=quat(rr)
                if robot.move('transport',a,dw.tolist(),dq):op(a);last[a]=dw[:2];placed=True;break
        if not placed:
            if robot.move('recover_above_source',a,high.tolist(),q):
                op(a);home(a)
            else:
                home(a);op(a)
    for a in ARMS:
        if not opened[a] and robot.remaining_steps()>0:op(a)
        if not parked[a] and robot.remaining_steps()>0:home(a)
    return 'program_complete'
