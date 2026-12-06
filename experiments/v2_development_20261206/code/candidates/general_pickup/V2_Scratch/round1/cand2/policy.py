import math
import numpy as np
from collections import deque


def _words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()) - {'the','a','an','up','pick','by','cm','10','object'}


def _select(obs, instruction):
    best = None
    score = -1
    words = _words(instruction)
    for o in obs['instances']:
        a = np.asarray(o['cloud'], dtype=float)
        if a.ndim != 2 or a.shape[1] < 3:
            continue
        a = a[:, :3]
        a = a[np.isfinite(a).all(axis=1)]
        if len(a) < 3:
            continue
        n = _words(o.get('name',''))
        c = _words(o.get('category',''))
        s = 2*len(n & words) + len(c & words)
        if s > score:
            best,score = a,s
    return best


def _component(p, table):
    # Remove detached depth returns without assuming a particular object size.
    ok = (p[:,2] > table-.018) & (p[:,2] < table+.52)
    if ok.sum() > max(20,.45*len(p)):
        p = p[ok]
    if len(p) < 35:
        return p
    vox = np.floor(p/.012).astype(int)
    bins = {}
    for i,k in enumerate(vox):
        bins.setdefault(tuple(k), []).append(i)
    dirs = [(x,y,z) for x in (-1,0,1) for y in (-1,0,1) for z in (-1,0,1) if x or y or z]
    rem = set(bins)
    largest = []
    while rem:
        todo = deque([rem.pop()]); comp = []
        while todo:
            k = todo.popleft(); comp.extend(bins[k])
            for dx,dy,dz in dirs:
                j = (k[0]+dx,k[1]+dy,k[2]+dz)
                if j in rem:
                    rem.remove(j); todo.append(j)
        if len(comp)>len(largest):
            largest=comp
    if len(largest) > .42*len(p):
        return p[largest]
    return p


def _qmul(a,b):
    w,x,y,z=a; t,i,j,k=b
    return np.array([w*t-x*i-y*j-z*k, w*i+x*t+y*k-z*j, w*j-x*k+y*t+z*i, w*k+x*j-y*i+z*t])


def _cols(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]), np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])


def _candidates(raw, table, failures, attempt):
    p = _component(raw,table)
    center=np.median(p[:,:2],axis=0)
    xy=p[:,:2]-center
    vals,vec = np.linalg.eigh(xy.T @ xy / len(xy))
    angle = math.atan2(vec[1,1],vec[0,1])
    uv=xy@vec
    ext=np.percentile(uv,98,axis=0)-np.percentile(uv,2,axis=0)
    top=float(np.percentile(p[:,2],97))
    height=top-table
    elongated=ext[1]>1.45*max(.01,ext[0])
    candidates=[]
    def add(cost, pos, z, closeangle, high, plain=False):
        pos=np.asarray(pos,dtype=float)
        for past,oldang in failures:
            dist=np.linalg.norm(past-pos)
            same = closeangle is None or oldang is None or abs(math.cos(oldang-closeangle))>.85
            cost += (1.25 if same else .48)*math.exp(-(dist/.034)**2)
        candidates.append((float(cost), np.r_[pos,z], closeangle,float(high),plain))
    plainxy=np.median(raw[:,:2],axis=0)
    plainz=float(np.clip(np.median(raw[:,2])-.025,.785,.835))
    compact = max(ext)<.192 and height<.153 and height>.014
    if compact and not attempt:
        add(-3,plainxy,plainz,None,plainz+.026,True)
    # Sweep finger-width strips. A grasp must have material between the
    # fingers and room for the fingers to pass down on both sides.
    offsets=[0,.25,-.25,math.pi/2] if elongated else [0,math.pi/4,-math.pi/4,math.pi/2]
    for off in offsets:
        a=angle+off
        axis=np.array([math.cos(a),math.sin(a)])
        jaw=np.array([-axis[1],axis[0]])
        u=xy@axis; v=xy@jaw
        lo,hi=np.percentile(u,[1.5,98.5]); length=max(.012,hi-lo)
        margin=min(.027,length*.18)
        us=np.linspace(lo+margin,hi-margin,max(3,min(21,int(length/.014))))
        mid=(lo+hi)*.5
        vm=np.percentile(v,[2,98]).mean()
        for uc in us:
            ids=np.flatnonzero(abs(u-uc)<min(.015,max(.008,length*.14)))
            if len(ids)<6: continue
            high=float(np.percentile(p[ids,2],92))
            # Full profile for solid parts; near the top also consider walls
            # separated by a genuine opening in the projected profile.
            groups=[(ids,False)]
            if high-table>.046:
                upper=ids[p[ids,2]>=high-.029]
                if len(upper)>=8:
                    order=upper[np.argsort(v[upper])]
                    cuts=np.where(np.diff(v[order])>.026)[0]+1
                    for sub in np.split(order,cuts):
                        if len(sub)>=max(5,len(ids)*.045):
                            groups.append((sub,True))
            for sub,isupper in groups:
                lowv,hiv=np.percentile(v[sub],[3,97]); width=hiv-lowv
                vc=(hiv+lowv)*.5
                pos=center+uc*axis+vc*jaw
                zhi=float(np.percentile(p[sub,2],89))
                z=max(table+.007,zhi-min(.033,max(.011,.49*(zhi-table))))
                if isupper: z=max(table+.012,zhi-.020)
                # Penalize tapered tips, over-wide sections and implausibly
                # sparse sections; allow displacement from center for a handle.
                edge=min(uc-lo,hi-uc)
                cost=9.0*width + 55*max(0.,width-.069) + 21*max(0.,.012-width)
                cost+=.50*abs(uc-mid)/(length*.5)+1.4*abs(vc-vm)
                cost+=37*max(0.,min(.034,.22*length)-edge)
                cost+=.14*abs(math.sin(off))*(1.8 if elongated else 1)
                cost+=.17 if isupper else 0.
                if isupper and zhi<top-.04: cost+=.34
                # A thin diagonal slice through a broad part isn't a handle:
                # check clearance over the pad's finite length as well.
                near=(abs(u-uc)<.019) & (p[:,2]>z-.005)
                if near.sum()>8:
                    vn=v[near]-vc
                    blocked=((abs(vn)>max(.032,width*.5+.008)) & (abs(vn)<max(.058,width*.5+.025))).mean()
                    cost+=1.4*blocked
                if len(sub)<12: cost+=.15
                add(cost,pos,float(z),a+math.pi/2,high)
    add(1.75 if attempt else 2.3,plainxy,plainz,None,max(plainz+.03,top),True)
    candidates.sort(key=lambda c:c[0])
    chosen=[]
    for cand in candidates:
        _,pt,ang,_,_=cand
        if any(np.linalg.norm(pt-q[1])<.016 and (ang is None and q[2] is None or ang is not None and q[2] is not None and abs(math.cos(ang-q[2]))>.91) for q in chosen):
            continue
        chosen.append(cand)
        if len(chosen)>=12: break
    return chosen,top


def _pose_options(robot, arm, tcp, angle, tilt):
    base=np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572],dtype=float)
    base/=np.linalg.norm(base)
    _,jaw=_cols(base)
    if angle is None:
        yaws=[0.] if tilt==0 else [0.,1.25,-1.25]
    else:
        d=angle-math.atan2(jaw[1],jaw[0]); yaws=[d,d+math.pi]
    sx=-.34 if arm=='left' else .34
    forward=np.array([tcp[0]-sx,tcp[1]+.52]); forward/=max(1e-8,np.linalg.norm(forward))
    st=math.sin(tilt*.5)
    pitch=[math.cos(tilt*.5),forward[1]*st,-forward[0]*st,0.]
    opts=[]
    for yaw in yaws:
        q=_qmul(pitch,_qmul([math.cos(yaw/2),0.,0.,math.sin(yaw/2)],base))
        if q[0]<0: q=-q
        direction,j=_cols(q)
        wrist=tcp-.145*direction
        wrist[2]+=.021*abs(j[2])
        quat=list(q)
        check=robot.check_ik(arm,list(wrist),quat,details=True,kinematic=True)
        if check['ok']:
            opts.append((float(check['joint_cost']),wrist,quat))
    opts.sort(key=lambda x:x[0])
    return opts


def _grasp(robot,cands,top,attempt):
    # Try several grasps and pitches before giving up on a difficult reach.
    # Kinematic tests don't consume an action. Motion calls still check routes.
    motion_tries=0; contacted=0
    for group in [cands[:2],cands[2:6],cands[6:]]:
        for tilt in (0.,.34,.63):
            for _,tcp,ang,high,plain in group:
                arms=('left','right') if tcp[0]<=0 else ('right','left')
                for arm in arms:
                    for _,w,q in _pose_options(robot,arm,tcp,ang,tilt):
                        if plain and attempt==0 and tilt==0:
                            pre=max(1.02,w[2]+.06)
                        else:
                            pre=w[2]+max(.059,min(.22,max(high,top-.015)-tcp[2]+.044))
                        heights=[pre]
                        if tilt>0 or plain:
                            heights.append(w[2]+.044)
                        for h in heights:
                            if robot.remaining_steps()<16 or motion_tries>=54 or contacted>=4: return None
                            approach=[w[0],w[1],h]
                            if not robot.check_ik(arm,approach,q,kinematic=True,details=True)['ok']: continue
                            motion_tries+=1
                            if not robot.move('approach',arm,approach,q): continue
                            robot.gripper(arm,1)
                            contacted+=1
                            if not robot.move('contact',arm,list(w),q): break
                            robot.preclose_servo(arm,list(w),q,max_steps=8)
                            robot.gripper(arm,0)
                            return arm,w,q,tcp,ang,plain
    return None


def _lift(robot,arm,w,q,plain):
    # Start with a straight lift. If still holding but not high enough,
    # increase clearance rather than immediately releasing a good grasp.
    if not plain and robot.opening(arm)>.06 and robot.remaining_steps()>28:
        robot.steady_close(arm)
    z0=float(w[2]); x=float(w[0]); y=float(w[1])
    options=[(x,y,max(1.06,z0+.14)),(x,y,z0+.12),(x,y,z0+.108)]
    sx=-.34 if arm=='left' else .34
    dx=float(np.clip(sx-x,-.036,.036))
    options+=[(x+dx,y-.033,z0+.145)]
    moved=False
    for i,(xx,yy,zz) in enumerate(options):
        if robot.remaining_steps()<2: return
        if robot.move('lift',arm,[xx,yy,round(zz,4)],q):
            moved=True; break
    if robot.opening(arm)>.035 or not moved:
        for dz,xx,yy in [(.208,x,y),(.218,x+dx,y-.045),(.174,x+dx,y-.024)]:
            if robot.remaining_steps()<2: return
            if robot.move('lift',arm,[xx,yy,z0+dz],q):
                if robot.opening(arm)<.035: break
                if dz>=.20: break


def policy(robot,memory):
    text=robot.instruction()
    failures=[]; last=None
    for attempt in range(4):
        if robot.remaining_steps()<22: break
        obs=robot.observe_3d(reobserve=True) if attempt else robot.observe_3d()
        p=_select(obs,text)
        if p is None and attempt==0:
            obs=robot.observe_3d(reobserve=True); p=_select(obs,text)
        if p is None:
            if last is None: return 'target_not_detected'
            p=last
        last=p
        table=float(obs.get('z_table',.765))
        if not np.isfinite(table) or abs(table-.765)>.08: table=.765
        cands,top=_candidates(p,table,failures,attempt)
        result=_grasp(robot,cands,top,attempt)
        if result is None:
            if cands: failures.append((cands[0][1][:2],cands[0][2]))
            if attempt>=1: return 'plans_rejected'
            continue
        arm,w,q,tcp,ang,plain=result
        failures.append((tcp[:2].copy(),ang))
        _lift(robot,arm,w,q,plain)
        if robot.remaining_steps()<28 or attempt==3: break
        robot.gripper(arm,1)
        robot.retreat_home(arm)
    return 'attempts_complete'
