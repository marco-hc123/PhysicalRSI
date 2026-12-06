import math
import numpy as np


def unit(a):
    a = np.asarray(a, dtype=float)
    n = np.linalg.norm(a)
    return a / n if n > 1e-9 else np.array([0., 1.])


def rotq(q):
    w,x,y,z = np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def quat(r):
    d = np.diag(r)
    t = [1+np.trace(r),1+d[0]-d[1]-d[2],1-d[0]+d[1]-d[2],1-d[0]-d[1]+d[2]]
    k = int(np.argmax(t))
    a = math.sqrt(max(0,t[k]))*.5
    s = 4*a
    if k == 0: q = [a,(r[2,1]-r[1,2])/s,(r[0,2]-r[2,0])/s,(r[1,0]-r[0,1])/s]
    elif k == 1: q = [(r[2,1]-r[1,2])/s,a,(r[0,1]+r[1,0])/s,(r[0,2]+r[2,0])/s]
    elif k == 2: q = [(r[0,2]-r[2,0])/s,(r[0,1]+r[1,0])/s,a,(r[1,2]+r[2,1])/s]
    else: q = [(r[1,0]-r[0,1])/s,(r[0,2]+r[2,0])/s,(r[1,2]+r[2,1])/s,a]
    q = np.asarray(q)/np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def words(s):
    s = ''.join(c if c.isalnum() else ' ' for c in str(s).lower())
    return set(s.split()) - {'pick','up','the','a','an','by','cm','10','object','lift'}


def read_target(obs, instruction):
    want = words(instruction)
    best,cloud = -1,None
    for o in obs.get('instances',[]):
        pts = np.asarray(o.get('cloud',[]),dtype=float)
        if pts.ndim != 2 or pts.shape[1] < 3: continue
        pts = pts[:,:3]
        pts = pts[np.isfinite(pts).all(axis=1)]
        if len(pts)<3: continue
        sc = len(want & (words(o.get('name','')) | words(o.get('category',''))))
        if sc>best: best,cloud = sc,pts
    return cloud


def grasp_site(c, table, attempt, instruction):
    xy = c[:,:2]
    ctr = np.median(xy,axis=0)
    zmed = np.median(c[:,2])
    lo,hi = np.percentile(xy,[1,99],axis=0)
    inlier = xy[((xy>=lo)&(xy<=hi)).all(axis=1)]
    if len(inlier)<5: inlier=xy
    _,axes = np.linalg.eigh(np.cov(inlier.T))
    m,n = axes[:,1],axes[:,0]
    u = (xy-ctr)@m
    v = (xy-ctr)@n
    a,b = np.percentile(u,[2,98]); L=max(.001,b-a)
    width = max(.002,np.ptp(np.percentile(v,[3,97])))
    asp = L/width
    top = float(np.percentile(c[:,2],85))
    toolword = bool(words(instruction) & {'whisk','shovel','opener','spoon','fork','brush','wrench','spatula','screwdriver','pen','pliers','hammer'})
    tool = (asp>1.60 and top-table<.090) or (toolword and asp>1.18)
    if not tool:
        z = float(np.clip(zmed-.025,.785,.835))
        if attempt:
            ctr = .5*ctr+.5*(lo+hi)*.5
            z = max(table+.012,z-.005)
        return np.r_[ctr,z], n, False
    slices=[]
    for f in np.linspace(.14,.86,13):
        x = a+f*L
        half = min(.019,max(.0055,.073*L))
        mask = abs(u-x)<=half
        if mask.sum()<max(4,.007*len(c)): continue
        local_v = v[mask]
        low,high = np.percentile(local_v,[7,93]); w = high-low
        center_v = .5*(low+high)
        h = float(np.percentile(c[mask,2],86))
        sidewidth=[]
        for sign in [-1,1]:
            mv = v[abs(u-(x+sign*.8*half))<=.65*half]
            if len(mv)>=3: sidewidth.append(float(np.ptp(np.percentile(mv,[7,93]))))
        effective = .6*w+.4*max(sidewidth+[w])
        near_center = np.mean(abs(local_v-center_v)<=max(.003,.24*w))
        score = effective+.015*abs(f-.5)+.30*max(0,.018-(h-table))+.006*(1-near_center)+.45*max(0,.004-w)
        slices.append((float(score),float(f),float(x),float(center_v),h))
    h=top
    if slices:
        slices.sort(); pick=slices[0]
        if attempt:
            others=[s for s in slices if abs(s[1]-pick[1])>=.15]
            if others: pick=others[min(attempt-1,len(others)-1)]
        _,_,x,y,h=pick
        ctr = ctr+x*m+y*n
    z = table+np.clip(.53*(h-table)-.002*min(attempt,2),.010-.001*min(attempt,2),.065)
    return np.r_[ctr,z], n, True


def rest(arm):
    return rotq([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])


def reach_dir(tcp,arm):
    return unit([tcp[0]+(.34 if arm=='left' else -.34),.48+tcp[1]])


def yaw(r,a):
    c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]])@r


def incline(r, direction, angle):
    dx,dy=unit(direction)
    K=np.array([[0.,0.,-dx],[0.,0.,-dy],[dx,dy,0.]])
    return (np.eye(3)+math.sin(angle)*K+(1-math.cos(angle))*(K@K))@r


def pose_group(tcp, minor, tool, arms, group):
    out=[]
    for arm in arms:
        r=rest(arm)
        aligned = math.atan2(minor[1],minor[0])-math.atan2(r[1,1],r[0,1]) if tool else 0.
        if group==0:
            angles = [aligned,aligned+math.pi] if tool else [0.]; tilt=0.
        elif group==1:
            angles = [aligned,aligned+math.pi,0.]; tilt=.32
        elif group==2:
            angles = [aligned+.43,aligned-.43,aligned+math.pi+.43,aligned+math.pi-.43,0.,math.pi]; tilt=0.
        else:
            angles = [aligned,aligned+math.pi,0.,.78,-.78,math.pi]; tilt=.50
        for angle in angles:
            R=yaw(r,angle)
            if tilt: R=incline(R,reach_dir(tcp,arm),tilt)
            out.append((arm,tcp-.145*R[:,0],quat(R)))
    return out


def basic_approach(robot,tcp,minor,tool):
    arms=('left','right') if tcp[0]<=0 else ('right','left')
    for group in range(4):
        choices=[]
        for i,(arm,w,q) in enumerate(pose_group(tcp,minor,tool,arms,group)):
            if not tool and group==0:
                choices.append((i,i,arm,w,q)); continue
            kin=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
            if kin['ok']: choices.append((float(kin['joint_cost'])+.04*(arm!=arms[0]),i,arm,w,q))
        choices.sort(key=lambda c:(c[0],c[1]))
        for low in [False,True]:
            for _,_,arm,w,q in choices:
                z=w[2]+.045 if low else max(1.02,w[2]+.065)
                pos=[float(w[0]),float(w[1]),float(z)]
                if not robot.check_ik(arm,pos,q): continue
                if robot.remaining_steps()<18: return None
                if robot.move('approach',arm,pos,q): return arm,w,q
    return None


def inner_site(cloud,tcp,minor,arm,table):
    # Use a supported cross-section rather than shifting a TCP off the object.
    d = np.array([-minor[1],minor[0]])
    if d@reach_dir(tcp,arm)<0: d=-d
    xy = cloud[:,:2]
    u = (xy-tcp[:2])@d
    lo,hi = np.percentile(u,[4,96]); x=.79*lo+.21*hi
    ids=np.argsort(abs(u-x))[:max(3,int(.20*len(u)))]
    v=(xy[ids]-tcp[:2])@minor
    ctr=tcp[:2]+np.median(u[ids])*d+.5*sum(np.percentile(v,[12,88]))*minor
    h=np.percentile(cloud[ids,2],85)-table
    return np.r_[ctr,table+np.clip(.55*h,.009,.065)]


def level_pose(d,theta,flip):
    sn,cs=math.sin(theta),math.cos(theta)
    x=np.array([sn*d[0],sn*d[1],-cs]); y=flip*np.array([-d[1],d[0],0.])
    return np.column_stack((x,y,np.cross(x,y)))


def reach_approach(robot,cloud,tcp,minor,table,attempt):
    arms=('left','right') if tcp[0]<=0 else ('right','left')
    m = np.array([-minor[1],minor[0]])
    backup=None
    # With increasing inclination the link origin moves down and toward the base.
    for alternate in [False,True]:
        sites={arm:(inner_site(cloud,tcp,minor,arm,table) if alternate else tcp.copy()) for arm in arms}
        if alternate and all(np.linalg.norm(p-tcp)<.003 for p in sites.values()): continue
        for theta in ([0.,.42,.74,1.00,1.23] if not attempt else [.34,.66,.94,1.18,0.,1.32]):
            options=[]
            for arm in arms:
                p=sites[arm].copy(); reach=reach_dir(p,arm)
                major=m if m@reach>=0 else -m
                ds=[major,reach,unit(.55*reach+.45*major)]
                if attempt or theta>=.94:
                    side=np.array([-reach[1],reach[0]])
                    ds += [unit(reach+.48*side),unit(reach-.48*side)]
                p[2]+= .004*math.sin(theta) + (.003 if attempt==1 else 0.)
                seen=[]
                for d in ds:
                    if any(np.linalg.norm(d-old)<.08 for old in seen): continue
                    seen.append(d)
                    for flip in [1,-1]:
                        R=level_pose(d,theta,flip); w=p-.145*R[:,0]; q=quat(R)
                        ik=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
                        if ik['ok']:
                            cost=float(ik['joint_cost'])+.14*(1-abs(d@major))+.03*(arm!=arms[0])
                            options.append((cost,arm,w,q,R,reach))
            options.sort(key=lambda opt:opt[0])
            for _,arm,w,q,R,reach in options:
                # Move away along the approach axis; an exclusively vertical
                # standoff is frequently beyond the outer workspace boundary.
                pre1=w-.058*R[:,0]+np.array([0.,0.,.019])
                pre2=w+np.r_[-.049*reach,.047]
                for pre in [pre1,pre2]:
                    pr=robot.check_ik(arm,pre.tolist(),q,details=True)
                    if not pr['ok']: continue
                    if backup is None: backup=(arm,w,q,pre)
                    if not robot.check_ik(arm,w.tolist(),q,start=pr['end'],details=True)['ok']: continue
                    if robot.remaining_steps()<18: return None
                    if robot.move('approach',arm,pre.tolist(),q): return arm,w,q
    if backup is not None and robot.remaining_steps()>=24:
        arm,w,q,pre=backup
        if robot.move('approach',arm,pre.tolist(),q): return arm,w,q
    return None


def lift(robot,arm,w,q,tool,extended):
    rise=.153 if tool else .14
    heights=[max(1.06,w[2]+rise),max(1.06,w[2]+.12),w[2]+.113]
    if not extended:
        for z in dict.fromkeys(round(float(v),4) for v in heights):
            if robot.move('lift',arm,[float(w[0]),float(w[1]),z],q): return
    reach=reach_dir(w,arm)
    for inward,h in [(0.,.135),(.04,.139),(.083,.14),(.12,.13),(.15,.12)]:
        goal=w+np.r_[-inward*reach,h]
        if robot.check_ik(arm,goal.tolist(),q) and robot.move('lift',arm,goal.tolist(),q): return
    # If a single long motion is rejected, first clear the local clutter.
    via=w+np.r_[-.025*reach,.051]
    if robot.remaining_steps()>12 and robot.move('lift',arm,via.tolist(),q):
        for inward in [.075,.12]:
            goal=w+np.r_[-inward*reach,.14]
            if robot.move('lift',arm,goal.tolist(),q): return


def policy(robot,memory):
    instruction=robot.instruction()
    obs=robot.observe_3d()
    for attempt in range(3):
        if attempt or not obs.get('instances',[]): obs=robot.observe_3d(reobserve=True)
        cloud=read_target(obs,instruction)
        if cloud is None: return 'target_not_detected'
        table=float(obs.get('z_table',.765))
        if not math.isfinite(table): table=.765
        tcp,minor,tool=grasp_site(cloud,table,attempt,instruction)
        lo,hi=np.percentile(cloud,[4,96],axis=0)
        smallflat=(hi[2]-table<.041 and np.linalg.norm(hi[:2]-lo[:2])<.092) or ('opener' in words(instruction) and hi[2]-table<.081)
        if smallflat and not tool:
            tcp[2]=table+np.clip(.54*(hi[2]-table),.009,.035)
        extended=smallflat
        if smallflat:
            plan=reach_approach(robot,cloud,tcp,minor,table,attempt)
            if plan is None and robot.remaining_steps()>35: plan=basic_approach(robot,tcp,minor,True)
        else:
            plan=basic_approach(robot,tcp,minor,tool)
            if plan is None and robot.remaining_steps()>30:
                extended=True
                plan=reach_approach(robot,cloud,tcp,minor,table,attempt)
        if plan is None:
            if attempt<2 and robot.remaining_steps()>55: continue
            return 'approach_plans_rejected'
        arm,w,q=plan
        robot.gripper(arm,1)
        if robot.move('contact',arm,w.tolist(),q):
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8)
            robot.gripper(arm,0)
            lift(robot,arm,w,q,tool,extended)
        if robot.remaining_steps()<25: return 'budget_limited'
        if not robot.retreat_home(arm): return 'retreat_plan_rejected'
        robot.gripper(arm,1)
        if robot.remaining_steps()<35: return 'budget_limited'
    return 'attempts_exhausted'
