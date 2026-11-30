import math
import numpy as np
from itertools import permutations


def unit(v):
    v=np.asarray(v,dtype=float)
    return v/max(float(np.linalg.norm(v)),1.e-12)


def mul(a,b):
    w,x,y,z=a
    t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])


def matrix(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def yaw(q,a):
    return mul([math.cos(a/2),0,0,math.sin(a/2)],q)


def lean(q,d,a):
    dx,dy=unit(d)
    s=math.sin(a/2)
    return mul([math.cos(a/2),s*dy,-s*dx,0],q)


def wrap(a):
    return (a+math.pi/2)%math.pi-math.pi/2


def homeq(arm):
    return unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])


def reachdir(arm,xy):
    return unit(np.asarray(xy)-[(-.30 if arm=='left' else .30),-.48])


def link(tip,q):
    return np.asarray(tip)-.145*matrix(q)[:,0]


def good(robot,arm,p,q):
    return robot.check_ik(arm,p.tolist(),q.tolist(),details=True,kinematic=True)['ok']


def pos(o):
    return np.asarray(o['p'][:2],dtype=float)


def dist(a,b):
    return float(np.linalg.norm(a-b))


def points(o):
    a=np.asarray(o['cloud'],dtype=float)
    if a.size==0:return np.empty((0,3))
    a=a.reshape((-1,3))
    return a[np.isfinite(a).all(axis=1)]


def frame(b):
    u=np.array([1.,0.]); dims=b.get('d',[])
    if dims is None:dims=[]
    if len(b['p'])>=7 and len(dims)>=2 and min(dims[:2])>.09:
        r=matrix(b['p'][3:7]); k=int(dims[1]>dims[0]); u=unit(r[:2,k])
        l,w=float(dims[k]),float(dims[1-k])
    else:
        c=points(b)
        l,w=.25,.16
        if len(c)>50:
            v=np.linalg.eigh(np.cov(c[:,:2].T))[1][:,1]; u=unit(v)
    if u[0]<0:u=-u
    return u,np.array([-u[1],u[0]]),np.clip(l,.19,.29),np.clip(w,.12,.19)


def inside(x,b):
    u,v,l,w=frame(b); d=x-pos(b)
    return abs(d@u)<l/2-.008 and abs(d@v)<w/2-.009


def ingest(obs,t,tracks,baskets):
    seen=set()
    for o in obs['instances']:
        if len(o['p'])<3 or not np.isfinite(pos(o)).all():continue
        xy=pos(o)
        if o['category']=='basket':
            ds=[dist(xy,pos(b)) for b in baskets]
            if ds and min(ds)<.085:baskets[int(np.argmin(ds))]=o
            else:baskets.append(o)
            continue
        hits=[(dist(r['xy'],xy),i) for i,r in enumerate(tracks) if r['cat']==o['category'] and i not in seen]
        if hits and min(hits)[0]<.043:
            _,i=min(hits); r=tracks[i]
            if len(o['cloud']) or not len(r['o']['cloud']) or dist(xy,r['xy'])>.012:r['o']=o
            r.update(xy=xy,t=t,done=False)
        else:
            i=len(tracks);tracks.append(dict(o=o,xy=xy,t=t,done=False,cat=o['category'],tries=0,last=-10))
        seen.add(i)


def assignment(tracks,baskets,locked,t):
    fixed=dict(locked)
    groups={}
    for r in tracks:
        if not r['done'] and r['cat'] not in fixed and t-r['t']<=5:
            groups.setdefault(r['cat'],[]).append(r)
    free=[i for i in range(len(baskets)) if i not in fixed.values()]
    cats=sorted(groups,key=lambda c:(-sum(r['t']==t for r in groups[c]),-len(groups[c]),c))[:len(free)]
    if not cats:return fixed
    cost={}
    for c in cats:
        for i in free:
            b=baskets[i];xy=pos(b); vals=[]
            for r in groups[c]:
                x=r['xy']; travel=dist(x,xy)
                cross=max(0.,abs(x[0]-xy[0])-.26)
                vals.append(travel+2.8*cross-(1.7 if inside(x,b) else 0.))
            cost[c,i]=sum(vals)+.45*max(vals)
    sel=min(permutations(free,len(cats)),key=lambda p:sum(cost[c,i] for c,i in zip(cats,p)))
    fixed.update(zip(cats,sel));return fixed


def geometry(o,n):
    c=points(o); xy=pos(o)
    if len(c)<8:
        z=float(np.clip(o['p'][2],.778,.817));return np.r_[xy,z],np.array([1.,0.]),1.,.04,xy
    xy=c[:,:2]; mid=np.median(xy,axis=0)
    if len(c)>60:
        keep=(abs(xy-mid)<.135).all(axis=1)
        if keep.sum()>.7*len(c):c=c[keep];xy=c[:,:2]
    val,vec=np.linalg.eigh(np.cov(xy.T)); minor,major=vec[:,0],vec[:,1]
    uv=(xy-mid)@vec
    lo,hi=np.percentile(uv,[3,97],axis=0); size=hi-lo
    center=mid+vec@((hi+lo)/2)
    ratio=val[1]/max(1.e-8,val[0]); fractions=([.50,.39,.61] if n%3==0 else ([.37,.57,.48] if n%3==1 else [.63,.43,.53]))
    if ratio<1.4:fractions=[.5,.44,.56]
    opts=[]
    for k,f in enumerate(fractions):
        along=lo[1]+f*size[1];near=abs(uv[:,1]-along)<max(.010,min(.018,size[1]*.19))
        if near.sum()<5:continue
        a=uv[near,0]; ends=np.percentile(a,[7,93]); width=ends[1]-ends[0]
        across=.5*(np.median(a)+ends.mean());p=mid+major*along+minor*across
        nn=np.linalg.norm(xy-p,axis=1)
        opts.append((.006*k+max(0.,width-.052)+max(0.,np.min(nn)-.008)*1.6,p))
    p=min(opts,key=lambda e:e[0])[1] if opts else center
    d=np.linalg.norm(xy-p,axis=1); zz=c[d<=.016,2]
    if len(zz)<10:zz=c[np.argsort(d)[:min(30,len(c))],2]
    top=float(np.percentile(zz,89)); h=max(0.,top-.765)
    if h<.025:z=np.clip(.765+.50*h,.777,max(.777,top-.006))
    else:z=np.clip(.765+.55*h,.783,max(.783,top-.008))
    z=float(np.clip(z-(.002 if n%3==1 else 0.),.774,.838))
    return np.r_[p,z],major,ratio,size[1],center


def grasp_options(arm,tcp,major,ratio,n):
    q=homeq(arm); b=matrix(q)[:2,1]; d=reachdir(arm,tcp[:2])
    a=wrap(math.atan2(major[1],major[0])+math.pi/2-math.atan2(b[1],b[0])) if ratio>1.36 else 0.
    angles=[a,wrap(a+.3),0.] if n%3==2 else [a,0.,wrap(a-.32)]
    variants=[(angles[0],0.),(angles[0]+math.pi,0.),(angles[1],0.),(angles[0],.32),(angles[1],.4),(angles[0]+math.pi,.40),(0.,.63),(angles[2],.55)]
    if tcp[1]>-.078:variants=[(angles[0],.38),(0.,.48)]+variants
    seen=set()
    for ang,tilt in variants:
        sig=(round(ang,2),tilt)
        if sig in seen:continue
        seen.add(sig);g=lean(yaw(q,ang),d,tilt); w=link(tcp,g)
        # Clear the basket rim with the payload on the return stroke.
        high=w.copy();high[2]+=max(.077,.885-tcp[2])
        yield g,w,high


def approach(robot,arm,tcp,major,ratio,n):
    fallback=[]; tried=0
    for q,w,h in grasp_options(arm,tcp,major,ratio,n):
        if good(robot,arm,w,q) and good(robot,arm,h,q):
            if robot.move('approach',arm,h.tolist(),q.tolist()):return q,w,h
            tried+=1
            if tried>=4:break
        else:fallback.append((q,w,h))
    # Some contact poses at full extension are marginal. Approach lower,
    # maintaining a vertical clearance, before attempting the servo descent.
    for q,w,h in fallback[:5]:
        low=w.copy();low[2]+=.057
        if good(robot,arm,w,q) and robot.move('approach',arm,low.tolist(),q.tolist()):return q,w,h
    return None


def release_poses(arm,b,srcq,major,ratio,length,delta,count):
    bx=pos(b); u,v,l,w=frame(b); sg=-1. if arm=='left' else 1.; central=abs(bx[0])<.13
    d=reachdir(arm,bx); q0=homeq(arm); rm=matrix(srcq); r0=matrix(q0)
    # Preserve tool yaw unless rotating a long payload to lie along the basket.
    adjust=wrap(math.atan2(u[1],u[0])-math.atan2(major[1],major[0])) if ratio>1.45 and length>.078 else 0.
    srcyaw=math.atan2(rm[1,1],rm[0,1]); baseyaw=math.atan2(r0[1,1],r0[0,1]); turn=wrap(srcyaw-baseyaw+adjust)
    off=(v*(.017 if count%2 else -.017) if length>.105 else u*((.033 if count%2 else -.033) if not central else (.036*sg if count%2==0 else -.020*sg)))
    if length>.105:d=unit(.55*d+np.array([0.,.45]))
    if central:
        configs=[(off,.78,turn,.882),(off,.96,turn,.878),(off,.78,0.,.878),(off,.60,turn,.874),(np.array([sg*.034,-.012]),.94,0.,.875),(np.array([sg*.044,-.020]),.55,0.,.873),(np.array([sg*.060,-.042]),.32,0.,.865),(np.array([sg*.065,-.054]),0.,0.,.846)]
    else:
        configs=[(off,.26,turn,.880),(off,0.,turn,.873),(off,.54,turn,.882),(off,.46,0.,.876),(np.array([0.,-.009]),.72,0.,.877),(np.array([-.015,-.015]),0.,0.,.856)]
    for offset,angle,az,z in configs:
        q=lean(yaw(q0,az),d,angle); rel=matrix(q)@rm.T@np.r_[delta,0.]; tip=np.r_[bx+offset,z]-np.clip(rel,-.024,.024)
        yield link(tip,q),q


def place(robot,arm,b,srcq,major,ratio,length,delta,count):
    poses=list(release_poses(arm,b,srcq,major,ratio,length,delta,count))
    for p,q in poses:
        if good(robot,arm,p,q) and robot.move('transport',arm,p.tolist(),q.tolist()):return True
    # Known near-side release, only after trying interior tip placements.
    bx,by=pos(b);sg=-1. if arm=='left' else 1.;q=homeq(arm).tolist()
    p=([bx+sg*.065,by-.055,.99] if abs(bx)<.13 else [bx-.015,by-.015,1.0])
    return bool(robot.move('transport',arm,p,q))


def home(robot,arm):
    robot.retreat_home(arm)


def execute(robot,r,b,count):
    n=r['tries'];r['tries']+=1
    tcp,major,ratio,length,cen=geometry(r['o'],n); bx=pos(b)[0];sx=tcp[0]
    # Side basket delivery usually determines the arm, except when the
    # source itself would be well outside that arm's workspace.
    side=(.8*sx+.68*bx); pref='left' if side<0 else 'right'
    for arm in (pref,'right' if pref=='left' else 'left'):
        res=approach(robot,arm,tcp,major,ratio,n)
        if res is None:continue
        q,w,h=res;qq=q.tolist();ww=w.tolist();hh=h.tolist()
        if robot.opening(arm)<.90:robot.gripper(arm,1)
        if not robot.move('contact',arm,ww,qq):home(robot,arm);continue
        robot.preclose_servo(arm,ww,qq,max_steps=7);robot.steady_close(arm)
        raised=robot.move('lift',arm,(w+[0,0,.032]).tolist(),qq,slow=True)
        if raised and robot.opening(arm)>.008:
            raised=robot.move('lift',arm,hh,qq)
            if not raised:
                h[2]-=.014;hh=h.tolist();raised=robot.move('lift',arm,hh,qq)
            if raised and robot.opening(arm)>.008 and place(robot,arm,b,q,major,ratio,length,cen-tcp[:2],count):
                held=robot.opening(arm)>.008;robot.gripper(arm,1);home(robot,arm);return held
        # Stay over the source if the hand is empty or transfer was rejected.
        if robot.opening(arm)>.008:
            if not robot.move('recover_above_source',arm,hh,qq):
                if not robot.move('recover_above_source',arm,(w+[0,0,.038]).tolist(),qq):
                    home(robot,arm);return False
        robot.gripper(arm,1);home(robot,arm);return False
    return False


def policy(robot,memory):
    tracks=[];baskets=[];locked={}; counts={};idle=0
    obs=robot.observe_3d();ingest(obs,0,tracks,baskets)
    if len(tracks)<6 or len(baskets)<3:ingest(robot.observe_3d(reobserve=True),0,tracks,baskets)
    for t in range(32):
        if robot.remaining_steps()<32:break
        if t:ingest(robot.observe_3d(reobserve=bool(idle)),t,tracks,baskets)
        assign=assignment(tracks,baskets,locked,t);choices=[]
        for i,r in enumerate(tracks):
            c=r['cat'];age=t-r['t'];n=r['tries']
            if c not in assign or r['done'] or n>=4 or age>4 or (age and n and r['last']>=r['t']):continue
            j=assign[c]; b=baskets[j]
            if inside(r['xy'],b):continue
            cloud=r['o']['cloud']; score=.58*n+.19*age+.48*(len(cloud)<12)+.65*dist(r['xy'],pos(b))
            score+=.15*(r['xy'][1]>-.075)+.18*(r['last']==t-1)+.7*max(0.,abs(r['xy'][0]-pos(b)[0])-.29)
            choices.append((score,i,j))
        if not choices:
            idle+=1
            if idle>=3:break
            continue
        idle=0;_,i,j=min(choices);r=tracks[i];r['last']=t
        if execute(robot,r,baskets[j],counts.get(j,0)):
            locked[r['cat']]=j;r['done']=True;counts[j]=counts.get(j,0)+1
    state=robot.observe_3d()['state']
    for a in ('left','right'):
        if robot.remaining_steps()<2:break
        if robot.opening(a)<.82:robot.gripper(a,1)
        if np.max(np.abs(np.asarray(state[a+'_arm_joint_state'])-np.asarray(state['initial'][a])))>.08:home(robot,a)
    return 'program_complete'
