import math
import itertools
import numpy as np


def unit(v):
    v=np.asarray(v,dtype=float)
    return v/max(float(np.linalg.norm(v)),1.e-9)


def mat(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def quat(R):
    # Largest-diagonal conversion, including half turns.
    a,b,c=R.diagonal()
    k=int(np.argmax([1+a+b+c,1+a-b-c,1-a+b-c,1-a-b+c]))
    if k==0: q=[1+a+b+c,R[2,1]-R[1,2],R[0,2]-R[2,0],R[1,0]-R[0,1]]
    elif k==1: q=[R[2,1]-R[1,2],1+a-b-c,R[0,1]+R[1,0],R[0,2]+R[2,0]]
    elif k==2: q=[R[0,2]-R[2,0],R[0,1]+R[1,0],1-a+b-c,R[1,2]+R[2,1]]
    else: q=[R[1,0]-R[0,1],R[0,2]+R[2,0],R[1,2]+R[2,1],1-a-b+c]
    q=unit(q)
    return (q if q[0]>=0 else -q).tolist()


def base(arm):
    return mat([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])


def turn(R,t):
    c,s=math.cos(t),math.sin(t)
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])@R


def aim(R,d):
    return turn(R,math.atan2(d[1],d[0])-math.atan2(R[1,1],R[0,1]))


def tilt(R,v,degrees):
    u=unit(v)
    axis=np.array([u[1],-u[0],0.])
    t=math.radians(degrees); c,s=math.cos(t),math.sin(t)
    x,y,z=axis
    K=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return (c*np.eye(3)+(1-c)*np.outer(axis,axis)+s*K)@R


def points(o):
    P=np.asarray(o.get('cloud',[]),dtype=float).reshape(-1,3)
    return P[np.isfinite(P).all(axis=1)]


def xy(o):
    return np.asarray(o['p'][:2],dtype=float)


def bininfo(o,table):
    P=points(o); p=xy(o); rot=mat(o['p'][3:7]) if len(o['p'])>=7 else np.eye(3)
    d=np.asarray(o.get('d',[])).reshape(-1)
    size=np.array([.19,.15]) if len(d)<2 else np.clip(d[:2],.08,.32)
    # The midpoint of the outer rim is less view-dependent than a cloud mean.
    if len(P)>25:
        U=(P[:,:2]-p)@rot[:2,:2]
        lo,hi=np.percentile(U,[1,99],axis=0)
        if np.all(hi-lo>.07):
            p=p+rot[:2,:2]@np.clip((hi+lo)*.5,-.019,.019)
            if len(d)<2:size=np.clip(hi-lo,.09,.32)
        rim=float(np.clip(np.percentile(P[:,2],98),table+.037,table+.12))
    else:rim=table+.063
    return {'p':p,'rot':rot[:2,:2],'size':size,'rim':rim}


def inside(o,b):
    off=(xy(o)-b['p'])@b['rot']
    return bool(np.all(abs(off)<b['size']*.5-.009))


def update_bins(B,scene,t):
    candidates=sorted([o for o in scene if o['category']=='basket'],key=lambda o:float(xy(o)[0]))
    for o in candidates:
        if not any(np.linalg.norm(xy(o)-b['p'])<.068 for b in B): B.append(bininfo(o,t))


def assign(items,B,A):
    free=[i for i in range(len(B)) if i not in A.values()]
    cats=sorted({o['category'] for o in items}-set(A),key=lambda c:(-sum(o['category']==c for o in items),c))[:len(free)]
    if not cats:return
    def cost(cat,i):
        b=B[i];s=0.
        for o in items:
            if o['category']!=cat:continue
            v=xy(o)-b['p'];s+=np.linalg.norm(v)+.65*abs(v[0])
            if inside(o,b):s-=1.5
            if abs(b['p'][0])>.095 and b['p'][0]*xy(o)[0]<-.012:s+=.25
        return s
    perm=min(itertools.permutations(free,len(cats)),key=lambda p:sum(cost(c,i) for c,i in zip(cats,p)))
    A.update(zip(cats,perm))


def grasp_geom(o,t,n):
    P=points(o)
    if len(P)<4:return None
    above=P[P[:,2]>t+.002]
    if len(above)>=max(10,.20*len(P)):P=above
    m=np.mean(P[:,:2],axis=0);U=P[:,:2]-m
    ev,E=np.linalg.eigh(U.T@U/max(1,len(P)))
    V=U@E;lo,hi=np.percentile(V,[3,97],axis=0)
    along=(lo[1]+hi[1])*.5
    if n:along+=(hi[1]-lo[1])*(.11 if n%2 else -.11)
    strip=abs(V[:,1]-along)<.014
    across=np.median(V[strip,0]) if strip.sum()>=4 else (hi[0]+lo[0])*.5
    local_xy=m+E@np.array([across,along]);dist=np.linalg.norm(P[:,:2]-local_xy,axis=1)
    # Move onto a real surface if our point falls in a loop or a gap.
    if np.min(dist)>.009:
        k=np.argsort(dist)[:min(12,len(P))];seed=P[k[0],:2]
        local_xy=np.median(P[np.linalg.norm(P[:,:2]-seed,axis=1)<.009,:2],axis=0)
        dist=np.linalg.norm(P[:,:2]-local_xy,axis=1)
    mask=dist<=.015
    if mask.sum()<10:mask=dist<=.026
    top=float(np.percentile(P[mask,2] if mask.any() else P[:,2],90));h=max(.008,top-t)
    low=.012 if h<.026 else .018
    z=t+max(low,min(.55*h,h-.006))-.002*min(n,2)
    return np.r_[local_xy,z],E[:,0],float(ev[1]/max(ev[0],1.e-9)),float(max(hi-lo))


def reachdir(arm,p,back):
    root=np.array([-.31 if arm=='left' else .31, -.45*back])
    return unit(p-root)


def ik(robot,arm,p,q):
    r=robot.check_ik(arm,p.tolist(),q,details=True,kinematic=True)
    return float(r['joint_cost']) if r['ok'] else None


def pick_options(robot,arm,tcp,minor,ratio,b,longside,n,back):
    R=base(arm);rots=[]
    if ratio>=1.35:rots.extend([aim(R,minor),aim(R,-minor)])
    rots.extend([R,turn(R,math.pi*.5)])
    dz=max(.078,b['rim']+.045-tcp[2]);res=[]
    for deg in (0,20):
        for j,S in enumerate(rots):
            S=tilt(S,reachdir(arm,tcp[:2],back),deg) if deg else S
            wrist=tcp-.145*S[:,0];q=quat(S);high=wrist+[0,0,dz]
            ch=ik(robot,arm,high,q)
            if ch is None:continue
            cw=ik(robot,arm,wrist,q)
            if cw is not None:
                penalty=.0 if ratio<1.35 or j<2 else (2.5 if longside>.06 else .9)
                res.append((ch+.45*cw+penalty+.04*j,wrist,high,S,q))
        if res:break
    return sorted(res,key=lambda v:v[0])


def releases(robot,arm,b,R,ratio,length,back,occupied):
    ctr=b['p'].copy();axis=b['rot'][:,int(np.argmax(b['size']))];short=b['rot'][:,int(np.argmin(b['size']))]
    # Small offsets only; keep the full footprint well inside the walls.
    if occupied and length<.075:ctr+=axis*(.023 if occupied%2 else -.023)
    ctr+=np.array([0.,.004*back]);v=reachdir(arm,ctr,back)
    z=b['rim']+(.064 if length>.085 else .044)
    flat=base(arm);same=aim(flat,R[:2,1]);yaw=[same,flat]
    if ratio>1.7 and length>.065:yaw=[aim(flat,short),aim(flat,-short),same,flat]
    out=[]
    for dx,dy,dz in [(0,0,0),(-v[0]*.014,-v[1]*.014,-.005)]:
        for j,H in enumerate(yaw):
            for deg in (28,0,45,58):
                S=tilt(H,v,deg) if deg else H
                tcp=np.array([ctr[0]+dx,ctr[1]+dy,z+dz]);p=tcp-.145*S[:,0];q=quat(S)
                cost=ik(robot,arm,p,q)
                if cost is not None:
                    bias=.35*(1-np.dot(R[:,1],S[:,1]))+.009*abs(deg-25)
                    if len(yaw)==4 and j>=2:bias+=.55
                    out.append((cost+bias,p,q))
        if out:break
    return sorted(out,key=lambda v:v[0])


def policy(robot,memory):
    obs=robot.observe_3d();table=float(obs.get('z_table',.765));scene=obs['instances'];B=[];A={}
    tries=[];last=None;parked={'left':True,'right':True};handpos=None;idle=0
    for cycle in range(36):
        if robot.remaining_steps()<14:break
        update_bins(B,scene,table)
        items=[o for o in scene if o['category']!='basket' and len(points(o))>=4]
        assign(items,B,A)
        back=1.
        if B and items and np.mean([b['p'][1] for b in B])<np.median([xy(o)[1] for o in items]):back=-1.
        choices=[]
        for o in items:
            cat=o['category']
            if cat not in A:continue
            b=B[A[cat]];p=xy(o)
            if inside(o,b):continue
            old=[r for r in tries if r[0]==cat and np.linalg.norm(p-r[1])<.036]
            if len(old)>=3:continue
            g=grasp_geom(o,table,len(old))
            if g is None:continue
            for arm,sign in [('left',-1),('right',1)]:
                bad_src=max(0.,-sign*p[0]-.022);bad_dst=max(0.,-sign*b['p'][0]-.035)
                travel=np.linalg.norm(p-b['p']);approach=.05 if handpos is None or arm!=last else .36*np.linalg.norm(handpos-p)
                val=travel+2.6*bad_src+2.8*bad_dst+approach+len(old)*.34
                if last is not None and last!=arm:val+=.040
                if old and not old[-1][3] and old[-1][2]==arm:val+=.105
                choices.append((val,o,b,arm,g,len(old)))
        acted=False
        for _,o,b,arm,g,n in sorted(choices,key=lambda u:u[0]):
            tcp,minor,ratio,length=g
            opts=pick_options(robot,arm,tcp,minor,ratio,b,length,n,back)
            if not opts:continue
            occ=sum(x['category']==o['category'] and inside(x,b) for x in items)
            found=False
            for _,wrist,high,R,q in opts[:3]:
                places=releases(robot,arm,b,R,ratio,length,back,occ)
                if not places:continue
                if robot.move('approach',arm,high.tolist(),q):found=True;break
            if not found:continue
            parked[arm]=False;last=arm;acted=True;handpos=tcp[:2].copy();idle=0
            rec=[o['category'],xy(o).copy(),arm,False];tries.append(rec)
            if robot.opening(arm)<.82:robot.gripper(arm,1)
            acquired=False;sent=False
            if robot.move('contact',arm,wrist.tolist(),q):
                robot.preclose_servo(arm,wrist.tolist(),q,max_steps=5)
                robot.steady_close(arm)
                lifted=robot.move('lift',arm,high.tolist(),q)
                if not lifted and robot.remaining_steps()>50:
                    mid=wrist+[0.,0.,.034]
                    lifted=robot.move('lift',arm,mid.tolist(),q,slow=True) and robot.move('lift',arm,high.tolist(),q)
                acquired=lifted and (robot.opening(arm)>.008 or length>.072)
                if acquired:
                    # Evaluate the route from the actual post-lift configuration.
                    for _,dst,dq in places:
                        if robot.remaining_steps()<7:break
                        if not robot.check_ik(arm,dst.tolist(),dq):continue
                        if robot.move('transport',arm,dst.tolist(),dq):
                            robot.gripper(arm,1);sent=True;rec[3]=True;handpos=b['p'].copy();break
            if not sent:
                if robot.opening(arm)<.82:
                    safe=robot.move('recover_above_source',arm,high.tolist(),q)
                    if safe:robot.gripper(arm,1)
                    else:
                        if robot.move('recover_above_source',arm,(wrist+[0,0,.045]).tolist(),q):robot.gripper(arm,1)
                        else:return 'program_complete'
                if robot.remaining_steps()>24:parked[arm]=bool(robot.retreat_home(arm))
            break
        if not acted:
            idle+=1
            moved=False
            for a in (last,'left','right'):
                if a is not None and not parked[a] and robot.remaining_steps()>20:
                    parked[a]=bool(robot.retreat_home(a));moved=True
                    if parked[a]:break
            if not moved and idle>=3:break
            handpos=None
        scene=robot.observe_3d(reobserve=True)['instances']
    for a in ('left','right'):
        if not parked[a] and robot.remaining_steps()>20:robot.retreat_home(a)
    return 'program_complete'
