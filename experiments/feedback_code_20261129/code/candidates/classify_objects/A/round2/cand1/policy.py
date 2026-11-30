import math
import numpy as np
from itertools import permutations, combinations
from collections import defaultdict


def norm(v):
    v = np.asarray(v, dtype=float)
    return v / max(float(np.linalg.norm(v)), 1.e-10)


def matrix(q):
    w,x,y,z = norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def quat(R):
    # Largest component construction, including rotations close to pi.
    a,b,c = np.diag(R)
    v = [1+a+b+c,1+a-b-c,1-a+b-c,1-a-b+c]
    i = int(np.argmax(v)); s = 2*math.sqrt(max(1.e-12,v[i]))
    x,y,z = R[2,1]-R[1,2], R[0,2]-R[2,0], R[1,0]-R[0,1]
    h,j,k = R[1,0]+R[0,1], R[2,0]+R[0,2], R[2,1]+R[1,2]
    qs = [[s/4,x/s,y/s,z/s], [x/s,s/4,h/s,j/s], [y/s,h/s,s/4,k/s], [z/s,j/s,k/s,s/4]]
    q = norm(qs[i]); return (q if q[0]>=0 else -q).tolist()


def base(arm):
    return matrix([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])


def yaw(R, ang):
    c,s = math.cos(ang),math.sin(ang)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]]) @ R


def tilt(R, xy, arm, angle):
    d = norm(np.asarray(xy) - [(-.42 if arm=='left' else .42),-.40]); x,y = d[1],-d[0]
    K = np.array([[0,0,y],[0,0,-x],[-y,x,0]])
    return (np.eye(3) + math.sin(angle)*K + (1-math.cos(angle))*(K@K)) @ R


def loc(o):
    return np.asarray(o['p'][:2], dtype=float)


def cloud(o):
    a = np.asarray(o.get('cloud',[]),dtype=float).reshape(-1,3)
    return a[np.isfinite(a).all(axis=1)]


def geometry(b):
    R = matrix(b['p'][3:7]) if len(b['p'])>=7 else np.eye(3)
    u = norm(R[:2,0]); A = np.array([[u[0],-u[1]],[u[1],u[0]]])
    if 'd' in b and len(b['d'])>=2:
        half = np.asarray(b['d'][:2],dtype=float)/2
    else:
        a = cloud(b); uv = (a[:,:2]-loc(b)) @ A
        half = (np.percentile(uv,98,axis=0)-np.percentile(uv,2,axis=0))/2 if len(a)>5 else np.array([.10,.075])
    return A,np.clip(half,.036,.24)


def inside(o,b):
    A,half = geometry(b)
    return bool(np.all(np.abs((loc(o)-loc(b)) @ A) < half-.010))


def update_bins(visible, bins):
    used=set()
    for b in sorted(visible,key=lambda o:tuple(loc(o))):
        poss=[(np.linalg.norm(loc(b)-loc(a)),i) for i,a in enumerate(bins) if i not in used]
        if poss and min(poss)[0]<.080:
            i=min(poss)[1]; bins[i]=b
        elif len(bins)<3:
            i=len(bins); bins.append(b)
        else:
            continue
        used.add(i)


def match(items,bins,assigned):
    groups=defaultdict(list)
    for o in items:
        if o['category'] not in assigned: groups[o['category']].append(o)
    avail=[i for i in range(len(bins)) if i not in assigned.values()]
    n=min(len(groups),len(avail)); best=None
    if not n:return
    costs={}
    for cat,group in groups.items():
        for i in avail:
            b=bins[i]; xb=loc(b)[0]; total=0.
            for o in group:
                p=loc(o); miss=min(max(0.,p[0]-.075,xb-.075),max(0.,-p[0]-.075,-xb-.075))
                total += -3. if inside(o,b) else float(np.linalg.norm(p-loc(b)))+3.0*miss
            costs[cat,i]=total-1.2*len(group)
    for cats in combinations(sorted(groups),n):
        for ids in permutations(avail,n):
            score=sum(costs[k,i] for k,i in zip(cats,ids))
            if best is None or score<best[0]:best=(score,dict(zip(cats,ids)))
    assigned.update(best[1])


def grasp_point(o,table,trial):
    a=cloud(o)
    if len(a)<5:return None
    if len(a)>3000:a=a[::int(math.ceil(len(a)/3000))]
    xy=a[:,:2]; origin=np.median(xy,axis=0)
    # Trim only distant segmentation outliers before estimating the closing axis.
    r=np.linalg.norm(xy-origin,axis=1); a=a[r<=max(.025,float(np.percentile(r,98)))]; xy=a[:,:2]
    if len(a)<4:return None
    E,V=np.linalg.eigh(np.cov(xy.T)); uv=(xy-origin)@V
    lo,hi=np.percentile(uv,[3,97],axis=0); mid=(lo+hi)*.5
    t=mid[1] + ([0.,.13,-.14][trial%3])*(hi[1]-lo[1]); near=np.abs(uv[:,1]-t)<=.014
    u=np.median(uv[near,0]) if near.sum()>=4 else mid[0]
    p=origin+V@np.array([u,t]); dist=np.linalg.norm(xy-p,axis=1)
    local=a[dist<=.016]
    if len(local)<6:local=a[np.argsort(dist)[:min(len(a),24)]]
    if np.min(dist)>.010:p=.25*p+.75*xy[int(np.argmin(dist))]
    top=float(np.percentile(local[:,2],85)); h=max(.0,top-table)
    z=table+float(np.clip(.51*h-(.003 if trial else 0),.010,.088))
    return np.r_[p,z], V[:,0], float(E[1]/max(E[0],1.e-9))


def kin(robot,arm,w,q):
    r=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
    return float(r['joint_cost']) if r['ok'] else None


def grip_options(robot,arm,tcp,minor,ratio,trial,table):
    B=base(arm); ang=math.atan2(minor[1],minor[0])-math.atan2(B[1,1],B[0,1]); ang=(ang+math.pi/2)%math.pi-math.pi/2
    angles=([ang,ang+math.pi,0.] if ratio>1.45 else [0.,ang,math.pi]); opts=[]; seen=set()
    for a in angles:
        for slant in (0.,.30):
            R=yaw(B,a)
            if slant:R=tilt(R,tcp[:2],arm,slant)
            q=quat(R); key=tuple(round(x,2) for x in q)
            if key in seen:continue
            seen.add(key); w=tcp-.145*R[:,0]; cost=kin(robot,arm,w,q)
            if cost is None:continue
            high=w+np.array([0.,0.,max(.070,table+.108-tcp[2])]); hc=kin(robot,arm,high,q)
            if hc is None:
                high=w+np.array([0.,0.,.056]); hc=kin(robot,arm,high,q)
                if hc is None:continue
            mis=1-abs(float(np.dot(norm(R[:2,1]),minor)))
            penalty=(2.5 if ratio>1.45 else .1)*mis+slant*(.6 if trial==0 else .22)
            opts.append((penalty+.11*(cost+hc),R,q,w,high))
    return sorted(opts,key=lambda s:s[0])


def slots(b,items,arm,tcp,table):
    A,half=geometry(b); center=loc(b); free=np.maximum(.0,half-.028)
    occupants=[loc(o) for o in items if inside(o,b)]
    a=cloud(b); rim=float(np.percentile(a[:,2],95)) if len(a)>5 else table+.069
    rim=float(np.clip(rim,table+.037,table+.136))
    z=rim+float(np.clip(tcp[2]-table+.006,.021,.053)); opts=[]
    shoulder=np.array([-.41 if arm=='left' else .41,-.40])
    for i,j in [(0,0),(-.60,0),(.60,0),(0,-.55),(0,.55),(-.73,-.54),(.73,-.54),(-.73,.54),(.73,.54)]:
        p=center+A@(free*[i,j]); sep=min([float(np.linalg.norm(v-p)) for v in occupants] or [1.])
        score=3.2*max(0.,.085-sep)+.34*np.linalg.norm(p-shoulder)+.12*np.linalg.norm(p-tcp[:2])+.004*(abs(i)+abs(j))
        opts.append((float(score),np.r_[p,z]))
    return sorted(opts,key=lambda t:t[0])


def drops(robot,arm,R,spots):
    B=base(arm); q0=quat(R); offers=[]; seen=set()
    for n,(cost,p) in enumerate(spots):
        for S in (R,B,tilt(B,p[:2],arm,.47),tilt(R,p[:2],arm,.42),tilt(B,p[:2],arm,.70)):
            q=quat(S); wrist=p-.145*S[:,0]; key=tuple(np.round(np.r_[wrist,q],3))
            if key in seen:continue
            seen.add(key)
            offers.append((cost+.036*(1.-abs(np.dot(q,q0)))+.010*(1+S[2,0]),wrist,q))
    for _,w,q in sorted(offers,key=lambda t:t[0]):
        if kin(robot,arm,w,q) is not None:yield w,q


def go(robot,label,arm,w,q):
    return robot.move(label,arm,np.asarray(w).tolist(),q)


def transfer(robot,o,b,items,table,trial,arms,dirty):
    g=grasp_point(o,table,trial)
    if g is None:return 'unseen',None
    tcp,minor,ratio=g
    for arm in arms:
        opts=grip_options(robot,arm,tcp,minor,ratio,trial,table)
        spots=slots(b,items,arm,tcp,table)
        for _,R,q,w,high in opts[:3]:
            route=robot.check_ik(arm,high.tolist(),q,details=True)
            if not route['ok']:continue
            # The lift ends close to this pregrasp configuration. Test transport
            # from there instead of using a route starting at home.
            dest_iter=drops(robot,arm,R,spots); feasible=[]; chosen=None
            for dw,dq in dest_iter:
                feasible.append((dw,dq))
                chk=robot.check_ik(arm,dw.tolist(),dq,start=route['end'],details=True)
                if chk['ok']:
                    chosen=(dw,dq); break
                if len(feasible)>=5:break
            if chosen is None:continue
            if not go(robot,'approach',arm,high,q):continue
            dirty.add(arm)
            if robot.opening(arm)<.87:robot.gripper(arm,1)
            if not go(robot,'contact',arm,w,q):return 'contact',arm
            robot.preclose_servo(arm,w.tolist(),q,max_steps=5)
            robot.steady_close(arm)
            lifted=go(robot,'lift',arm,high,q)
            if not lifted:
                lifted=robot.move('lift',arm,(w+[0.,0.,.038]).tolist(),q,slow=True) and go(robot,'lift',arm,high,q)
            if lifted and robot.opening(arm)>=.010:
                dw,dq=chosen
                moved=go(robot,'transport',arm,dw,dq)
                if not moved:
                    tries=0
                    for dw,dq in dest_iter:
                        if go(robot,'transport',arm,dw,dq):moved=True;break
                        tries+=1
                        if tries>=8:break
                if moved:
                    robot.gripper(arm,1)
                    return 'released',arm
            # If still holding after a rejected transport, return the object to
            # the source rather than dropping it somewhere on the way home.
            if robot.opening(arm)>=.010:
                if not go(robot,'recover_above_source',arm,high,q):
                    if not go(robot,'recover_above_source',arm,w+[0.,0.,.035],q):return 'stop',arm
            robot.gripper(arm,1)
            return 'miss',arm
    return 'route',None


def home(robot,dirty):
    for arm in ('left','right'):
        if arm in dirty and robot.retreat_home(arm):dirty.discard(arm)


def policy(robot,memory):
    bins=[]; assigned={}; log=[]; dirty=set(); last=None; cleared=False
    for turn in range(24):
        if robot.remaining_steps()<42:break
        obs=robot.observe_3d(reobserve=turn>0)
        table=float(obs['z_table']); table=table if .67<table<.83 else .765
        instances=obs['instances']; items=[o for o in instances if o['category']!='basket']
        update_bins([o for o in instances if o['category']=='basket'],bins)
        match(items,bins,assigned); candidates=[]
        for o in items:
            cat=o['category']
            if cat not in assigned:continue
            b=bins[assigned[cat]]
            if inside(o,b):continue
            p=loc(o); dest=loc(b); hist=[e for e in log if e[0]==cat and np.linalg.norm(e[1]-p)<.040]
            if len(hist)>=3:continue
            prefs=[]
            for arm in ('left','right'):
                sign=-1 if arm=='left' else 1
                cross=max(0.,-sign*p[0]-.035,-sign*dest[0]-.055)
                sx=sign*.39
                weight=1.8*cross+.18*(abs(p[0]-sx)+abs(dest[0]-sx))+.038*(last is not None and last!=arm)
                if hist and hist[-1][2]==arm and hist[-1][3] in ('miss','contact'):weight+=.13
                prefs.append((weight,arm))
            prefs.sort(); arms=[a for _,a in prefs]
            score=np.linalg.norm(dest-p)+prefs[0][0]+.48*len(hist)
            if hist and hist[-1][3]=='released':score+=.35
            candidates.append((score,o,b,len(hist),arms))
        if not candidates:
            if not cleared and robot.remaining_steps()>85:
                home(robot,dirty);cleared=True;continue
            break
        _,o,b,trial,arms=min(candidates,key=lambda t:t[0]); result,arm=transfer(robot,o,b,items,table,trial,arms,dirty)
        if result=='stop':return 'program_complete'
        log.append((o['category'],loc(o).copy(),arm,result))
        if arm is not None:last=arm
        if result=='released':cleared=False
        elif result=='route' and dirty and robot.remaining_steps()>90:
            home(robot,dirty);last=None
    home(robot,dirty)
    return 'program_complete'
