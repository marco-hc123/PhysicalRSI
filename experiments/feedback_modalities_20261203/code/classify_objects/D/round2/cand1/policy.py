import itertools
import math
import numpy as np


def norm(x):
    return float(np.linalg.norm(x))


def unit(x):
    x=np.asarray(x,float)
    return x/max(1e-9,norm(x))


def matrix(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def quaternion(R):
    a,b,c=R.diagonal(); vals=[1+a+b+c,1+a-b-c,1-a+b-c,1-a-b+c]; k=int(np.argmax(vals))
    if k==0:q=[vals[0],R[2,1]-R[1,2],R[0,2]-R[2,0],R[1,0]-R[0,1]]
    elif k==1:q=[R[2,1]-R[1,2],vals[1],R[0,1]+R[1,0],R[0,2]+R[2,0]]
    elif k==2:q=[R[0,2]-R[2,0],R[0,1]+R[1,0],vals[2],R[1,2]+R[2,1]]
    else:q=[R[1,0]-R[0,1],R[0,2]+R[2,0],R[1,2]+R[2,1],vals[3]]
    q=unit(q);return (q if q[0]>=0 else -q).tolist()


def arm_sign(a):return -1 if a=='left' else 1


def flat(a):return matrix([.613,-.3593,.6163,.3392] if a=='left' else [.3814,-.6197,.3785,.572])


def yaw(R,t):
    c,s=math.cos(t),math.sin(t)
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])@R


def align(R,d):return yaw(R,math.atan2(d[1],d[0])-math.atan2(R[1,1],R[0,1]))


def lean(R,d,angle):
    u=unit(d);v=np.array([u[1],-u[0],0.]);x,y,z=v;t=math.radians(angle);c,s=math.cos(t),math.sin(t)
    return (c*np.eye(3)+(1-c)*np.outer(v,v)+s*np.array([[0,-z,y],[z,0,-x],[-y,x,0]]))@R


def root(a,f):return np.array([.31*arm_sign(a),-.46*f])


def cloud(o):
    x=np.asarray(o.get('cloud',[]),float).reshape(-1,3)
    return x[np.all(np.isfinite(x),axis=1)]


def xy(o):return np.asarray(o['p'][:2],float)


def basket(o,t):
    p=xy(o);P=cloud(o);U=np.eye(2)
    if len(o['p'])>=7:
        R=matrix(o['p'][3:7]);u=unit(R[:2,0]);U=np.array([[u[0],-u[1]],[u[1],u[0]]])
    d=np.asarray(o.get('d',[])).reshape(-1);size=np.array([.19,.15]) if len(d)<2 else np.clip(d[:2],.085,.32);rim=t+.065
    if len(P)>=12:
        local=(P[:,:2]-p)@U;l,h=np.percentile(local,[1,99],axis=0);span=h-l
        if np.all(span>.075):
            p=p+U@np.clip(.5*(h+l),-.02,.02);size=np.clip(span,.085,.32)
        rim=float(np.clip(np.percentile(P[:,2],98),t+.035,t+.13))
    return dict(p=p,U=U,size=size,rim=rim,stage=False)


def inbox(o,b):return bool(np.all(np.abs((xy(o)-b['p'])@b['U'])<b['size']*.5-.005))


def sense(robot,B,tracks,t,cycle):
    obs=robot.observe_3d(reobserve=True);return merge(obs['instances'],B,tracks,t,cycle)


def merge(scene,B,tracks,t,cycle):
    for o in sorted((o for o in scene if o['category']=='basket'),key=lambda o:xy(o)[0]):
        if not any(norm(xy(o)-b['p'])<.065 for b in B):B.append(basket(o,t))
    seen=[];used=set()
    for o in scene:
        if o['category']=='basket' or len(cloud(o))<4:continue
        near=[(norm(xy(o)-xy(old)),i) for i,(old,tm) in enumerate(tracks) if i not in used and old['category']==o['category']]
        if near and min(near)[0]<.041:used.add(min(near)[1])
        seen.append((o,cycle))
    seen.extend((o,tm) for i,(o,tm) in enumerate(tracks) if i not in used and cycle-tm<=4 and not any(v['category']==o['category'] and norm(xy(o)-xy(v))<.030 for v,ts in seen))
    return seen


def assignment(items,B,locked,miss):
    A=dict(locked);free=[i for i in range(len(B)) if i not in A.values()];cats=sorted(set(o['category'] for o in items)-set(A),key=lambda c:-sum(o['category']==c for o in items))[:len(free)]
    if not cats:return A
    def cost(c,i):
        b=B[i];x=b['p'][0];s=0.
        for o in items:
            if o['category']!=c:continue
            p=xy(o);s+=norm(p-b['p'])+.7*abs(p[0]-x)
            s+=min(3.0*max(0,-k*p[0]-.025)+4.0*max(0,-k*x-.035) for k in (-1,1))
            if inbox(o,b):s-=2.0
        return s+min(.9,miss.get((c,i),0)*.17)
    pm=min(itertools.permutations(free,len(cats)),key=lambda perm:sum(cost(c,i) for c,i in zip(cats,perm)))
    A.update(zip(cats,pm));return A


def geometry(o,t,n):
    P=cloud(o);up=P[P[:,2]>t+.0015]
    if len(up)>=max(6,.23*len(P)):P=up
    X=P[:,:2];m=np.mean(X,axis=0);D=X-m;e,E=np.linalg.eigh(D.T@D/max(len(P),1));V=D@E;lo,hi=np.percentile(V,[2,98],axis=0);sp=hi-lo
    v=.5*(hi+lo);v[1]+=[0,.13,-.14,.07][n%4]*sp[1];strip=np.abs(V[:,1]-v[1])<max(.008,.13*sp[1])
    if np.sum(strip)>=4:v[0]=.6*np.median(V[strip,0])+.4*v[0]
    p=m+E@v;dist=np.linalg.norm(X-p,axis=1);minor=E[:,0];elong=sp[1]/max(.004,sp[0]);hole=np.min(dist)>.0065
    if hole:
        # Pick a visible section of the band, not air in its middle.
        ix=np.where(dist<np.min(dist)+.007)[0];s=ix[np.argmax(P[ix,2])];near=np.linalg.norm(X-X[s],axis=1)<.009;p=np.median(X[near],axis=0);dist=np.linalg.norm(X-p,axis=1)
        near=dist<.015
        if np.sum(near)>=6:
            W=X[near]-np.mean(X[near],axis=0);ee,F=np.linalg.eigh(W.T@W);minor=F[:,0]
    near=dist<.013
    if np.sum(near)<4:near=dist<max(.023,np.min(dist)+.004)
    top=float(np.percentile(P[near,2],90));h=max(.006,top-t);z=t+np.clip(.50*h,.009,max(.013,h-.004))
    z+=([0,-.003,.003,-.001][n%4]);z=max(t+.0065,z)
    return dict(tcp=np.r_[p,z],minor=minor,elong=elong,aim=(hole or elong>1.28),length=float(max(sp)),height=h,off=p-(m+E@((hi+lo)*.5)))


def kin(robot,a,p,q):
    r=robot.check_ik(a,p.tolist(),q,details=True,kinematic=True);return float(r['joint_cost']) if r['ok'] else None


def path(robot,a,p,q,start=None):
    if start is None:r=robot.check_ik(a,p.tolist(),q,details=True)
    else:r=robot.check_ik(a,p.tolist(),q,details=True,start=start)
    return r if r['ok'] else None


def yaws(a,g,n):
    R=flat(a);m=g['minor'];arr=[]
    if g['aim']:
        arr.extend([(align(R,m),0.),(align(R,-m),0.)]);delta=math.radians(17 if n%2==0 else -20)
        arr.extend([(yaw(align(R,m),delta),.48),(yaw(align(R,-m),delta),.48)])
    arr.extend([(R,.8 if g['aim'] else 0.),(yaw(R,math.pi*.5),1.0 if g['aim'] else .08),(yaw(R,-math.pi*.5),1.1 if g['aim'] else .12)])
    return arr


def pick_poses(robot,a,b,g,f,n):
    tcp=g['tcp'];d=unit(tcp[:2]-root(a,f));out=[];highz=max(.063,min(.118,b['rim']+.037-tcp[2]))
    for deg in (0,24,43):
        for H,pen in yaws(a,g,n):
            S=lean(H,d,deg) if deg else H;p=tcp-.145*S[:,0];q=quaternion(S);c=kin(robot,a,p,q)
            if c is None:continue
            # Move out along the insertion direction when leaning, then travel clear of the rim.
            hi=p+np.r_[-.014*d*(deg/43),highz];ch=kin(robot,a,hi,q)
            if ch is not None:
                mis=1-abs(np.dot(unit(S[:2,1]),g['minor'])) if g['aim'] else 0
                score=.5*c+.5*ch+pen+mis*(4 if g['elong']>2 else 1.2)+.015*deg
                out.append((score,p,hi,S,q))
        if deg==24 and len(out)>=4:break
    return sorted(out,key=lambda s:s[0])


def landing(robot,a,b,g,S,f,occ):
    R=flat(a);ctr=b['p'];U=b['U'];size=b['size'];st=b['stage'];d=unit(ctr-root(a,f));short=U[:,int(np.argmin(size))];long=U[:,int(np.argmax(size))]
    original=align(R,S[:2,1]);ys=[(original,0.),(R,.20),(yaw(R,math.pi/2),.38),(yaw(R,-math.pi/2),.38)]
    if g['length']>.064 and g['elong']>1.55 and not st:
        ys=[(align(R,short),0.),(align(R,-short),0.)]+[(H,k+.45) for H,k in ys]
    offset=np.zeros(2)
    if not st and g['length']<.085:
        offset=long*([-.016,.025,0.][min(occ,2)])
    edge=min(.030,max(.008,.5*min(size)-.035));slots=[offset-.008*d,-d*edge,offset+.008*d]
    if st:slots=[np.zeros(2)]
    z=b['rim']+(max(.028,min(.057,g['height']*.50+.020)) if not st else max(.028,g['height']*.6+.011))
    opts=[]
    for j,off in enumerate(slots):
        # Try staying in the grasp attitude too; it is often the shortest transport.
        rots=[(S,.0)]
        for H,k in ys:
            for deg in (0,30,49,66):rots.append((lean(H,d,deg) if deg else H,k+.005*abs(deg-22)))
        seen=set()
        for T,k in rots:
            q=quaternion(T);key=tuple(round(x,2) for x in q)
            if key in seen:continue
            seen.add(key);tcp=np.r_[ctr+off,z+(.008 if j==2 else 0.)];p=tcp-.145*T[:,0];c=kin(robot,a,p,q)
            if c is None:continue
            aligncost=0.
            if not st and g['elong']>1.6 and g['length']>.065:
                aligncost=.75*(1-abs(np.dot(unit(T[:2,1]),short)))
            angle=1-abs(np.dot(quaternion(S),q));score=.46*c+2.9*angle+k+.17*j+aligncost
            opts.append((score,p,q,T))
    return sorted(opts,key=lambda s:s[0])


def direct_plan(robot,a,b,g,f,n,occ):
    ps=pick_poses(robot,a,b,g,f,n);tested=0
    for _,w,hi,S,q in ps[:10]:
        start=path(robot,a,hi,q)
        if start is None:continue
        con=path(robot,a,w,q,start['end'])
        if con is None:continue
        up=path(robot,a,hi,q,con['end'])
        if up is None:continue
        rel=landing(robot,a,b,g,S,f,occ);tested+=1;chosen=None;best=1e20
        for k,(v,p,dq,T) in enumerate(rel[:20]):
            r=path(robot,a,p,dq,up['end'])
            if r is not None:
                # Costs are compared only for routes with the same pick.
                sc=v+.12*float(r['length'])
                if sc<best:best=sc;chosen=(p,dq,None)
            if chosen is not None and k>=2:break
        if chosen is None:
            # Separate the wrist rotation from passage over the basket wall.
            for _,p,dq,T in rel[:5]:
                mid=p+np.r_[.35*(g['tcp'][:2]-b['p']),.025];r=path(robot,a,mid,dq,up['end'])
                if r is not None and path(robot,a,p,dq,r['end']) is not None:chosen=(p,dq,mid);break
        if chosen is not None:return w,hi,q,chosen,rel
        if tested>=3:break
    return None


def patch(B,items,b,g,f,t):
    # A reachable relay must be outside all baskets and clear of loose objects.
    y=float(np.median([h['p'][1] for h in B]))
    best=None;score=1e9
    for x in [.012*np.sign(b['p'][0]),.062*np.sign(b['p'][0]),-.041*np.sign(b['p'][0])]:
        for dep in (.225,.282,.18,.32):
            p=np.array([x,y-dep*f]);dist=min([norm(xy(o)-p) for o in items]+[1.])
            if dist<max(.064,.60*g['length']) or min(norm(p-h['p']) for h in B)<.145:continue
            c=norm(p-b['p'])+.4*norm(p-g['tcp'][:2])-.15*min(dist,.12)
            if c<score:
                score=c;best=dict(p=p,U=np.eye(2),size=np.array([.14,.14]),rim=t,stage=True)
    return best


def move(robot,label,a,p,q,slow=False):return bool(robot.move(label,a,p.tolist(),q,slow=slow))


def run(robot,a,g,plan):
    w,hi,q,(dst,dq,mid),rel=plan
    if robot.opening(a)<.78:robot.gripper(a,1)
    if not move(robot,'approach',a,hi,q):return False,None
    if not move(robot,'contact',a,w,q):return False,None
    robot.preclose_servo(a,w.tolist(),q,max_steps=4);robot.steady_close(a)
    lifted=move(robot,'lift',a,hi,q)
    if not lifted:
        small=.55*w+.45*hi
        if move(robot,'lift',a,small,q,True):lifted=move(robot,'lift',a,hi,q)
    # Very thin parts can be held with almost no measured opening.
    if lifted:
        ok=(mid is None or move(robot,'transport',a,mid,dq)) and move(robot,'transport',a,dst,dq)
        if ok:
            robot.gripper(a,1);return True,dst
        for _,p,dq2,T in rel[:18]:
            if norm(p-dst)<.002 and abs(np.dot(dq,dq2))>.999:continue
            if robot.remaining_steps()<12:break
            if path(robot,a,p,dq2) is not None and move(robot,'transport',a,p,dq2):
                robot.gripper(a,1);return True,p
    # Don't drag an uncertain grasp along the table or home.
    if move(robot,'recover_above_source',a,hi,q) or move(robot,'recover_above_source',a,.55*hi+.45*w,q):robot.gripper(a,1)
    else:robot.gripper(a,1)
    return False,None


def policy(robot,memory):
    first=robot.observe_3d();t=float(first.get('z_table',.765));B=[];tracks=merge(first['instances'],B,[],t,0);locked={};miss={};tries=[];pads=[];sent={};last=None;lastxy=None;away={'left':False,'right':False};idle=0;f=1.
    for cycle in range(48):
        if robot.remaining_steps()<13:break
        if cycle>0 or not tracks:tracks=sense(robot,B,tracks,t,cycle)
        items=[o for o,tm in tracks];A=assignment(items,B,locked,miss)
        if B and items and cycle<=1:f=1. if np.median([b['p'][1] for b in B])>=np.median([xy(o)[1] for o in items]) else -1.
        opts=[];geoms={}
        for idx,(o,tm) in enumerate(tracks):
            c=o['category'];p=xy(o)
            if c not in A:continue
            i=A[c];b=B[i]
            if inbox(o,b):continue
            old=[r for r in tries if r[0]==c and norm(r[1]-p)<.033];n=len(old)
            if n>=4:continue
            g=geometry(o,t,n);geoms[idx]=g
            for a in ('left','right'):
                k=arm_sign(a);na=sum(r[2]==a for r in old)
                if na>=3:continue
                val=norm(p-b['p'])+2.5*max(0,-k*p[0]-.015)+3.4*max(0,-k*b['p'][0]-.030)+.22*n+.19*na+.11*(cycle-tm)
                val+=.30*norm(lastxy-p) if a==last and lastxy is not None else .065
                if g['height']<.018:val+=.025
                opts.append((val,idx,i,a,n))
        opts.sort();selected=None;failed=set()
        for _,idx,i,a,n in opts:
            o=items[idx];b=B[i];occ=max(sent.get(i,0),sum(inbox(v,b) and v['category']==o['category'] for v in items));g=geoms[idx]
            plan=direct_plan(robot,a,b,g,f,n,occ)
            if plan is not None:selected=(idx,i,a,b,plan);break
            failed.add((o['category'],i))
        if selected is None:
            # If an idle arm is physically obstructing a good bin, clear it before using a relay.
            if idle==0 and opts and any(away.values()) and robot.remaining_steps()>36:
                for a in (last,'left','right'):
                    if a and away[a] and robot.retreat_home(a):away[a]=False;idle=1;lastxy=None;break
                if idle==1:continue
            for _,idx,i,a,n in opts:
                g=geoms[idx];b=B[i];o=items[idx]
                if any(c==o['category'] and norm(xy(o)-v)<.065 for c,v in pads):continue
                if arm_sign(a)*xy(o)[0]<-.045:continue
                st=patch(B,items,b,g,f,t)
                if st is None:continue
                plan=direct_plan(robot,a,st,g,f,n,0)
                if plan is not None:selected=(idx,i,a,st,plan);break
        if selected is not None:
            idx,i,a,b,plan=selected;o=items[idx];c=o['category'];p=xy(o);away[a]=True;last=a;idle=0;lastxy=p;tries.append((c,p.copy(),a))
            ok,end=run(robot,a,geoms[idx],plan)
            if ok:
                tracks.pop(idx);lastxy=b['p'].copy()
                if b['stage']:pads.append((c,b['p'].copy()))
                else:locked[c]=i;sent[i]=sent.get(i,0)+1
            elif c not in locked:miss[(c,i)]=miss.get((c,i),0)+1
            continue
        for key in failed:miss[key]=miss.get(key,0)+1
        idle+=1;lastxy=None
        if idle>=6:break
        moved=False
        for a in ('left','right'):
            if away[a] and robot.remaining_steps()>25 and robot.retreat_home(a):away[a]=False;moved=True;break
        if not moved and B and idle in (2,4) and robot.remaining_steps()>35:
            # Change the arm occlusion pattern without touching the sorting surface.
            a='left' if idle==2 else 'right';b=max(B,key=lambda b:arm_sign(a)*b['p'][0]);R=flat(a);d=unit(b['p']-root(a,f))
            for deg in (37,0,58):
                S=lean(R,d,deg);p=np.r_[b['p']+[0,-.035*f],b['rim']+.07]-.145*S[:,0];q=quaternion(S)
                if path(robot,a,p,q) is not None and move(robot,'approach',a,p,q):away[a]=True;break
    return 'program_complete'
