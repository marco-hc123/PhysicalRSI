import math
from collections import defaultdict
import numpy as np


def unit(q):
    q = np.asarray(q, dtype=float)
    return q / np.linalg.norm(q)


BASE = {'left':unit([.613,-.3593,.6163,.3392]), 'right':unit([.3814,-.6197,.3785,.572])}


def rotation(q):
    w,x,y,z = unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def yawed(q,a):
    w,x,y,z=q
    c,s=math.cos(a/2),math.sin(a/2)
    return unit([c*w-s*z,c*x-s*y,c*y+s*x,c*z+s*w])


def xy(o):
    return np.array(o['p'][:2],dtype=float)


def points(o):
    p=np.asarray(o.get('cloud',[]),dtype=float).reshape((-1,3))
    return p[np.isfinite(p).all(axis=1)]


def frame(b):
    r=rotation(b['p'][3:7]); a=math.atan2(r[1,0],r[0,0]); c,s=math.cos(a),math.sin(a)
    axes=np.array([[c,-s],[s,c]])
    d=np.asarray(b.get('d',[]),dtype=float).ravel()
    if len(d)>=2 and np.all(d[:2]>.04):
        half=d[:2]*.5
    else:
        cloud=points(b)
        half=np.array([.10,.075]) if len(cloud)<8 else np.maximum(.045,np.percentile(abs((cloud[:,:2]-xy(b))@axes),98,axis=0))
    return axes,half


def inside(o,b):
    axes,half=frame(b)
    return bool(np.all(abs((xy(o)-xy(b))@axes)<half-.012))


def track(scene,refs):
    seen=sorted([o for o in scene if o['category']=='basket'],key=lambda o:tuple(xy(o)))
    pairs=sorted((float(np.linalg.norm(xy(s)-xy(b))),j,i) for j,s in enumerate(seen) for i,b in enumerate(refs))
    matched=set(); now={}
    for dist,j,i in pairs:
        if dist>.080: break
        if j not in matched and i not in now:
            now[i]=refs[i]=seen[j]; matched.add(j)
    for j,s in enumerate(seen):
        if j not in matched:
            now[len(refs)]=s; refs.append(s)
    return now


def assign(items,now,mapping):
    free=sorted(set(now)-set(mapping.values())); groups=defaultdict(list)
    for o in items:
        if o['category'] not in mapping: groups[o['category']].append(o)
    if not free or not groups:return
    def kept(cat,i):return sum(inside(o,now[i]) for o in groups[cat])
    cats=sorted(groups,key=lambda c:(-max(kept(c,i) for i in free),-len(groups[c]),c))[:len(free)]
    cost={}
    for cat in cats:
        for i in free:
            dest=xy(now[i]); total=0.
            for o in groups[cat]:
                src=xy(o)
                if inside(o,now[i]):total-=5.
                else:
                    total+=float(np.sum((src-dest)**2)) + (.16 if src[0]*dest[0]<0 and min(abs(src[0]),abs(dest[0]))>.11 else 0.)
            cost[cat,i]=total
    if len(free)>8:
        for c in cats:
            i=min(free,key=lambda j:cost[c,j]); mapping[c]=i;free.remove(i)
        return
    partial={0:(0.,())}
    for c in cats:
        nxt={}
        for mask,(v,path) in partial.items():
            for j,i in enumerate(free):
                if mask & (1<<j):continue
                m=mask | (1<<j); opt=(v+cost[c,i],path+(i,))
                if m not in nxt or opt<nxt[m]:nxt[m]=opt
        partial=nxt
    mapping.update(zip(cats,min(partial.values())[1]))


def grasp_point(p,n):
    a=p[:,:2]; avg=a.mean(0); val,vec=np.linalg.eigh((a-avg).T@(a-avg)/max(len(p),1)); uv=(a-avg)@vec
    lo,hi=np.percentile(uv[:,1],[2,98]); mid=.5*(lo+hi)
    if n>=2:mid=lo+.57*(hi-lo)
    band=abs(uv[:,1]-mid)<.015
    if band.sum()>=15: center=avg+vec@np.array([np.median(uv[band,0]),mid])
    else:center=np.percentile(a,[2,98],axis=0).mean(0)
    dist=np.linalg.norm(a-center,axis=1)
    if np.min(dist)>.012:
        nearest=p[np.argsort(dist)[:min(24,len(p))]]
        center=np.median(nearest[:,:2],axis=0);dist=np.linalg.norm(a-center,axis=1)
    local=p[dist<=.015]
    if len(local)<15:local=p[dist<=.025]
    z=np.clip(np.median(p[:,2])-.025,.785,.835)
    if len(local)>=15:
        top=np.percentile(local[:,2],90); h=max(0.,top-.765)
        if h<.025:z=np.clip(.765+.50*h,.777,max(.777,top-.006))
        else:z=np.clip(.765+.55*h,.783,max(.783,top-.008))
    if n:z=max(.776,z-(.004 if n==1 else .002))
    return np.r_[center,z],vec[:,0],val[1]/max(val[0],1.e-9)


def pick_options(robot,arm,tcp,minor,ratio,n):
    q=BASE[arm]; cand=[]
    if ratio>=1.4:
        r=rotation(q);delta=math.atan2(minor[1],minor[0])-math.atan2(r[1,1],r[0,1]);cand.extend([(0,yawed(q,delta)),(0,yawed(q,delta+math.pi))])
    cand.append((1 if ratio>=1.4 else 0,q))
    if n or ratio<1.4:cand.append((2,yawed(q,math.pi/2)))
    opts=[]
    for rank,ori in cand:
        wrist=tcp-.145*rotation(ori)[:,0]; high=wrist.copy();high[2]=max(1.02,wrist[2]+.08)
        quat=ori.tolist(); ik=robot.check_ik(arm,wrist.tolist(),quat,details=True,kinematic=True)
        if ik['ok'] and robot.check_ik(arm,high.tolist(),quat,details=True,kinematic=True)['ok']:
            opts.append((rank,ik['joint_cost'],wrist,high,quat))
    opts.sort(key=lambda e:(e[0],e[1]))
    if n>=2 and len(opts)>1:opts[0],opts[1]=opts[1],opts[0]
    return opts


def slots(b,arm,p,occupied):
    axes,half=frame(b); ctr=xy(b)
    extent=np.percentile(p[:,:2],[5,95],axis=0)
    margin=np.clip(.5*max(extent[1]-extent[0])+.007,.020,.053)
    lim=np.maximum(.003,half-margin)
    central=abs(ctr[0])<.10
    preferred=np.array([(-.065 if arm=='left' else .065),-.035]) if central else np.array([-.015,-.015])
    first=np.clip(preferred@axes,-lim,lim)
    sample=[first,np.clip((preferred+[0,-.02])@axes,-lim,lim),np.zeros(2)]
    sample.extend(np.array([u,v])*lim for u,v in [(-.94,0),(.94,0),(0,-.94),(0,.94),(-.86,-.86),(.86,-.86),(-.86,.86),(.86,.86)])
    options=[]
    for v in sample:
        pos=ctr+axes@v
        if any(np.linalg.norm(pos-x[1])<.004 for x in options):continue
        space=min([np.linalg.norm(pos-other) for other in occupied]+[.11])
        penalty=max(0.,.080-space)*2.3 + np.linalg.norm(v-first)*.30
        options.append((penalty,pos,space))
    return [(pos,(.99 if central else 1.)+(.024 if space<.045 else 0.)) for _,pos,space in sorted(options,key=lambda e:e[0])]


def releases(robot,arm,places,pickq):
    base=BASE[arm].tolist(); qs=[base]
    if abs(np.dot(base,pickq))<.998:qs.append(pickq)
    choices=[]
    for q in qs:
        correction=.145*rotation(q)[:2,0]
        count=0
        for pos,z in places:
            wrist=np.r_[pos-correction,z].tolist()
            if robot.check_ik(arm,wrist,q,kinematic=True,details=True)['ok']:
                choices.append((wrist,q,pos));count+=1
                if count==3:break
    return choices


def execute(robot,item,b,n,occupied):
    p=points(item);tcp,minor,ratio=grasp_point(p,n)
    primary='left' if tcp[0]+xy(b)[0]<0 else 'right'; other='right' if primary=='left' else 'left'
    for arm in (primary,other):
        places=slots(b,arm,p,occupied)
        for _,_,w,high,q in pick_options(robot,arm,tcp,minor,ratio,n):
            drop=releases(robot,arm,places,q)
            if not drop:continue
            if not robot.move('approach',arm,high.tolist(),q):continue
            robot.gripper(arm,1)
            if not robot.move('contact',arm,w.tolist(),q):
                robot.retreat_home(arm);return None,True
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8);robot.steady_close(arm)
            up=robot.move('lift',arm,(w+[0,0,.03]).tolist(),q,slow=True) and robot.move('lift',arm,high.tolist(),q)
            if not up or robot.opening(arm)<.012:
                robot.gripper(arm,1);robot.retreat_home(arm);return None,True
            for wrist,dq,pos in drop:
                if robot.move('transport',arm,wrist,dq):
                    robot.gripper(arm,1);robot.retreat_home(arm);return pos,True
            wrist,dq,pos=drop[0]; raised=list(wrist);raised[2]+=.038
            if robot.move('transport',arm,raised,dq):
                robot.move('transport',arm,wrist,dq,slow=True)
                robot.gripper(arm,1);robot.retreat_home(arm);return pos,True
            if not robot.move('recover_above_source',arm,high.tolist(),q):return None,False
            robot.gripper(arm,1);robot.retreat_home(arm);return None,True
    return None,True


def policy(robot,memory):
    refs=[];mapping={};history=[];landed=defaultdict(list);refresh=False;empty=False
    for turn in range(28):
        if robot.remaining_steps()<=30:break
        obs=robot.observe_3d(reobserve=refresh);refresh=False
        scene=obs['instances'];now=track(scene,refs)
        items=[o for o in scene if o['category']!='basket'];assign(items,now,mapping)
        candidates=[]
        for o in items:
            c=o['category'];i=mapping.get(c)
            if i not in now or inside(o,now[i]) or len(points(o))<4:continue
            past=[h for h in history if h[0]==c and np.linalg.norm(h[1]-xy(o))<.038]
            if len(past)>=3:continue
            length=np.linalg.norm(xy(o)-xy(now[i]));score=length+.46*len(past)+(.15 if past and past[-1][2] else 0.)
            candidates.append((score,o,i,len(past)))
        if not candidates:
            if empty:break
            empty=True;refresh=True;continue
        empty=False;_,item,i,n=min(candidates,key=lambda e:e[0]);b=now[i]
        occupied=[xy(o) for o in items if inside(o,b)]+landed[i]
        pos,safe=execute(robot,item,b,n,occupied)
        if not safe:return 'program_complete'
        history.append((item['category'],xy(item),pos is not None))
        if pos is not None:landed[i].append(pos)
        refresh=True
    for arm in ('left','right'):
        if robot.opening(arm)<.82:robot.gripper(arm,1)
        s=robot.observe_3d()['state']
        if np.max(abs(np.asarray(s[arm+'_arm_joint_state'])-np.asarray(s['initial'][arm])))>.08:robot.retreat_home(arm)
    return 'program_complete'
