import math
import itertools
import numpy as np

ARMS = ('left', 'right')

def unit(a):
    a = np.asarray(a, dtype=float)
    return a / max(np.linalg.norm(a), 1e-10)

BASE = {'left':unit([.613,-.3593,.6163,.3392]), 'right':unit([.3814,-.6197,.3785,.572])}

def mul(a,b):
    w,x,y,z=a; t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k, w*i+x*t+y*k-z*j, w*j+y*t+z*i-x*k, w*k+z*t+x*j-y*i])

def spin(q, ang):
    return mul([math.cos(ang/2),0,0,math.sin(ang/2)],q)

def tilt(q, ang, towards):
    dx,dy=unit(towards); s=math.sin(ang/2)
    return mul([math.cos(ang/2),dy*s,-dx*s,0],q)

def axes(q):
    w,x,y,z=q
    return (np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]), np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)]))

def wrist(tip,q):
    return np.asarray(tip)-.145*axes(q)[0]

def wrap(a):
    return (a+math.pi)%(2*math.pi)-math.pi

def kin(robot,arm,p,q):
    return robot.check_ik(arm,p.tolist(),q.tolist(),details=True,kinematic=True)['ok']

def motion(robot,phase,arm,p,q,slow=False):
    return robot.move(phase,arm,np.asarray(p).tolist(),np.asarray(q).tolist(),slow=slow)

def cloud(o):
    c=np.asarray(o['cloud'],dtype=float)
    if c.ndim!=2 or c.shape[1]!=3:return np.empty((0,3))
    return c[np.all(np.isfinite(c),axis=1)]

def describe(o,table):
    c=cloud(o)
    if len(c)<5:return None
    xy=c[:,:2]; mean=xy.mean(axis=0)
    v,U=np.linalg.eigh((xy-mean).T@(xy-mean)/len(xy)); maj=U[:,1]; minor=U[:,0]
    uv=(xy-mean)@U; lo,hi=np.percentile(uv,[2,98],axis=0); mid=(hi+lo)/2
    near=abs(uv[:,1]-mid[1])<.015
    if near.sum()>=6:mid[0]=np.median(uv[near,0])
    p=mean+U@mid
    ds=np.linalg.norm(xy-p,axis=1); local=c[ds<.017]
    if len(local)<12:local=c[np.argsort(ds)[:min(24,len(c))]]
    top=float(np.percentile(local[:,2],90)); h=max(0.,top-table)
    z=table+(.50 if h<.025 else .55)*h
    z=float(np.clip(z,table+.011,max(table+.011,min(table+.080,top-.006))))
    return {'cat':o['category'],'xy':p,'z':z,'major':math.atan2(maj[1],maj[0]),'ratio':v[1]/max(v[0],1e-9),'length':float(hi[1]-lo[1]),'n':len(c)}

def bin_measure(o):
    p=np.array(o['p'][:2],dtype=float); c=cloud(o)
    if len(c)>150:
        lo,hi=np.percentile(c[:,:2],[1,99],axis=0)
        ctr=(lo+hi)/2
        if np.linalg.norm(ctr-p)<.032:p=ctr
        size=hi-lo
    else:size=np.array([.25,.16])
    return {'xy':p,'size':np.clip(size,[.19,.125],[.27,.18])}

def merge(scene,bins,tracks,t,table):
    used=set()
    for o in scene:
        if o['category']=='basket':
            b=bin_measure(o); j=next((i for i,a in enumerate(bins) if np.linalg.norm(a['xy']-b['xy'])<.09),None)
            if j is None:bins.append(b)
            else:bins[j]['xy']=.80*bins[j]['xy']+.20*b['xy']
            continue
        d=describe(o,table)
        if d is None:continue
        opts=[(np.linalg.norm(r['xy']-d['xy']),i) for i,r in enumerate(tracks) if i not in used and r['cat']==d['cat'] and r['live']]
        dist,i=min(opts) if opts else (1.,-1)
        if dist<.037:
            tracks[i].update(d);tracks[i]['seen']=t;used.add(i)
        else:
            tracks.append(dict(d,seen=t,live=True,tries=0));used.add(len(tracks)-1)

def inside(r,b):
    return np.all(np.abs(r['xy']-b['xy']) < b['size']/2-[.011,.012])

def assign(bins,tracks,fixed,t):
    active=[r for r in tracks if r['live'] and t-r['seen']<=4]
    cats=sorted({r['cat'] for r in active if r['cat'] not in fixed},key=lambda c:(-sum(a['cat']==c for a in active),c))
    free=[j for j in range(len(bins)) if j not in fixed.values()]; cats=cats[:len(free)]
    best=None;answer=dict(fixed)
    for pp in itertools.permutations(free,len(cats)):
        cost=0.
        for c,j in zip(cats,pp):
            b=bins[j]; bx=b['xy'][0]
            for r in active:
                if r['cat']!=c:continue
                x,y=r['xy'];cross=abs(bx)>.14 and x*bx<0
                cost+=abs(bx-x)+(.12+2.5*abs(x) if cross else 0.)-2.5*int(inside(r,b))
        if best is None or cost<best:best=cost;answer=dict(fixed);answer.update(zip(cats,pp))
    return answer

def grasp_options(arm,r,table):
    base=BASE[arm]; jaw=axes(base)[1]; yaw=math.atan2(jaw[1],jaw[0]); angle=r['major']+math.pi/2-yaw
    al=sorted([wrap(angle),wrap(angle+math.pi)],key=abs)
    yaws=al+[0.] if r['ratio']>1.35 else [0.]+al
    tries=r['tries'];z=max(table+.009,r['z']-(.003 if tries%2 else 0.)); tip=[*r['xy'],z]
    poses=[]
    for a in yaws:
        q0=spin(base,a);j=axes(q0)[1];f=unit([-j[1],j[0]])
        if f[1]<0:f=-f
        for angle2 in (0.,.26,.49,-.22):
            q=tilt(q0,angle2,f);p=wrist(tip,q)
            penalty=(.28 if r['ratio']>2 and a==0. and abs(math.sin(al[0]))>.45 else 0.)+.06*abs(a)+abs(angle2)*(.45 if tries==0 else .22)+(.06 if angle2<0 else 0.)
            poses.append((penalty,p,q))
    return sorted(poses,key=lambda t:t[0])

def approach(robot,arm,r,table):
    poses=grasp_options(arm,r,table); tested=set()
    for strict in (True,False):
        for idx,(_,p,q) in enumerate(poses):
            if not strict and idx>4:break
            if strict and not kin(robot,arm,p,q):continue
            for dz in (.084,.057):
                h=p+[0,0,dz];key=(idx,dz)
                if key in tested:continue
                if strict and not kin(robot,arm,h,q):continue
                tested.add(key)
                if motion(robot,'approach',arm,h,q):return p,q,h
    return None

def place_options(arm,r,b,q,table,occupants):
    bx,by=b['xy'];side=-1 if arm=='left' else 1
    far=abs(bx)<.13 or side*bx<0
    long=r['length']>.082 and r['ratio']>2.
    # Rotate a long held object parallel to the long basket wall. Include the native hand orientation as an IK alternative.
    a=wrap(-r['major']);a2=wrap(a+math.pi)
    turns=sorted([a,a2],key=abs) if long else [0.]
    j0=axes(BASE[arm])[1]; j=axes(q)[1]; db=wrap(math.atan2(j0[1],j0[0])-math.atan2(j[1],j[0]))
    for k in (0.,db,wrap(db+math.pi),wrap(db+.7),wrap(db-.7)):
        if all(abs(wrap(k-u))>.08 for u in turns):turns.append(k)
    shift=min(.047,max(.008,(b['size'][0]-min(r['length'],.20))/2-.017))
    offsets=[(side*min(.022,shift),.003),(side*shift,-.006),(0.,.002),(-side*shift,.002),(side*shift,-.019)]
    forward=[-.65*side if far else 0.,1.]; out=[]
    for dx,dy in offsets:
        slot=np.array([bx+dx,by+dy]); crowd=max([max(0.,.057-np.linalg.norm(slot-c)) for c in occupants]+[0.])
        for yaw in turns:
            qq=spin(q,yaw);mis=abs(math.sin(r['major']+yaw)) if long else 0.
            for ang,dr in ((.48,forward),(.72,forward),(.26,forward),(0.,forward),(.92,forward),(.58,[-1.4*side,1.]),(.55,[0.,1.])):
                rot=tilt(qq,ang,dr)
                for dz in (.118,.100):
                    p=wrist([*slot,table+dz],rot)
                    score=.23*mis+.07*abs(yaw)+1.5*crowd+.47*abs(ang-.40)+abs(dy)*1.8+abs(dx)*.46+.022*int(dz<.11)+(.035 if dr is not forward else 0.)
                    if far:score+=.82*max(0.,p[1]+.035)+.75*max(0.,.048-side*p[0])
                    out.append((score,p,rot))
    return sorted(out,key=lambda z:z[0])

def deposit(robot,arm,r,b,q,table,occ):
    opts=place_options(arm,r,b,q,table,occ); n=0;tested=set()
    # Try diverse reachable wrist configurations, not just successively lower points on the same rim.
    for _,p,rot in opts:
        key=tuple(np.round(np.r_[p,rot],3))
        if key in tested:continue
        tested.add(key)
        if not kin(robot,arm,p,rot):continue
        if motion(robot,'transport',arm,p,rot,True):
            robot.gripper(arm,1);return True
        n+=1
        if n>=8:break
    # Less exact IK can still be useful; bias the fingers into the bin rather than stopping at its lip.
    side=-1 if arm=='left' else 1;bx,by=b['xy'];far=abs(bx)<.13 or bx*side<0
    for ang in (.56,.78,.32,0.):
        rot=tilt(BASE[arm],ang,[-side*.7 if far else 0.,1.]);p=wrist([bx+side*(.044 if far else .016),by-.012,table+.105],rot)
        if motion(robot,'transport',arm,p,rot,True):robot.gripper(arm,1);return True
    return False

def scan_arm(robot,arm):
    side=-1 if arm=='left' else 1
    for xx,yy,zz in ((.345,-.09,1.035),(.33,-.16,1.065),(.29,-.19,1.035)):
        if motion(robot,'approach',arm,[side*xx,yy,zz],BASE[arm]):return True
    return False

def policy(robot,memory):
    obs=robot.observe_3d();table=float(obs['z_table']);bins=[];tracks=[];fixed={};busy=set(); drops=[];failures=[]
    merge(obs['instances'],bins,tracks,0,table);obs=robot.observe_3d(reobserve=True);merge(obs['instances'],bins,tracks,0,table)
    scans=0
    for t in range(1,34):
        if robot.remaining_steps()<65:break
        obs=robot.observe_3d(reobserve=(t%4==0));merge(obs['instances'],bins,tracks,t,table)
        mapping=assign(bins,tracks,fixed,t);choices=[]
        for r in tracks:
            if not r['live'] or r['cat'] not in mapping or t-r['seen']>3:continue
            b=bins[mapping[r['cat']]]
            if inside(r,b):continue
            fs=[tt for cat,p,tt in failures if cat==r['cat'] and np.linalg.norm(r['xy']-p)<.034]
            if len(fs)>=3 or (fs and max(fs)==t-1 and r['seen']!=t):continue
            x,y=r['xy'];bx=b['xy'][0]
            val=.50*abs(x-bx)+.12*abs(y-b['xy'][1])+.32*(bx*x<0 and abs(bx)>.14 and abs(x)>.12)+.48*len(fs)+.48*(t-r['seen'])+.09*(r['n']<35)+.18*(y>-.07)
            choices.append((val,r,b))
        if not choices:
            obs=robot.observe_3d(reobserve=True);before=len(tracks);merge(obs['instances'],bins,tracks,t,table)
            if len(tracks)>before:continue
            if scans>=3 or robot.remaining_steps()<100:break
            arm=ARMS[scans%2];scans+=1
            if arm in busy and scans==3:robot.retreat_home(arm);busy.discard(arm)
            elif scan_arm(robot,arm):busy.add(arm)
            continue
        _,r,b=min(choices,key=lambda e:e[0]);cat=r['cat'];xy=r['xy'].copy();bx=b['xy'][0];x=xy[0]
        pref='left' if (x+(.85*bx if abs(x)<.13 else .18*bx))<0 else 'right'
        if abs(x)<.075 and abs(bx)<.1 and r['tries']%2:pref='right' if pref=='left' else 'left'
        order=(pref,'right' if pref=='left' else 'left'); pose=None
        for arm in order:
            if abs(x)>.22 and ((x>0)==(arm=='left')):continue
            pose=approach(robot,arm,r,table)
            if pose is not None:break
        if pose is None:
            failures.append((cat,xy,t));r['tries']+=1
            if busy:
                other=order[1] if order[1] in busy else order[0]
                robot.retreat_home(other);busy.discard(other)
            continue
        busy.add(arm);p,q,h=pose;ok=False;held=False;r['tries']+=1
        if robot.opening(arm)<.84:robot.gripper(arm,1)
        if motion(robot,'contact',arm,p,q):
            robot.preclose_servo(arm,p.tolist(),q.tolist(),max_steps=7);robot.steady_close(arm)
            if robot.opening(arm)>.011:
                held=True
                lift=p+[0,0,max(.082,h[2]-p[2])]
                if motion(robot,'lift',arm,lift,q,True) or motion(robot,'lift',arm,h,q,True):
                    held=robot.opening(arm)>.011
                    if held:
                        occ=[a['xy'] for a in tracks if a['live'] and t-a['seen']<3 and inside(a,b)]
                        occ.extend(pos for j,pos in drops if j==mapping[cat])
                        ok=deposit(robot,arm,r,b,q,table,occ)
        if ok:
            r['live']=False;fixed[cat]=mapping[cat];drops.append((mapping[cat],b['xy']+np.array([-.025 if arm=='left' else .025,0.])))
            # Leave this arm out of the source view; the next approach starts with an open hand.
            continue
        failures.append((cat,xy,t))
        staged=False
        if held and abs(x)>.13 and x*bx<0 and abs(bx)>.14:
            dest=wrist([-.018 if arm=='left' else .018,-.204,table+.048],q)
            if motion(robot,'transport',arm,dest,q,True):robot.gripper(arm,1);r['live']=False;staged=True
        if not staged:
            if held:
                if not motion(robot,'recover_above_source',arm,h,q,True):
                    if not motion(robot,'recover_above_source',arm,p+[0,0,.044],q,True):break
            robot.gripper(arm,1)
        robot.retreat_home(arm);busy.discard(arm)
    for arm in ARMS:
        if robot.remaining_steps()<1:break
        if robot.opening(arm)<.84:robot.gripper(arm,1)
        if arm in busy:robot.retreat_home(arm)
    return 'program_complete'
