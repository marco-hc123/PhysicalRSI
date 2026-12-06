import math
import numpy as np


def rotq(q):
    w,x,y,z = np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def quat(r):
    # Use the largest component for a well-conditioned reconstruction.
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
        # Prefer sustained narrow sections over an isolated taper or an empty fork.
        sidewidth=[]
        for sign in [-1,1]:
            mv = v[abs(u-(x+sign*.8*half))<=.65*half]
            if len(mv)>=3: sidewidth.append(float(np.ptp(np.percentile(mv,[7,93]))))
        effective = .6*w+.4*max(sidewidth+[w])
        near_center = np.mean(abs(local_v-center_v)<=max(.003,.24*w))
        score = (effective+.015*abs(f-.5)+.30*max(0,.018-(h-table))+.006*(1-near_center)+.45*max(0,.004-w))
        slices.append((float(score),float(f),float(x),float(center_v),h))
    h=top
    if slices:
        slices.sort()
        pick=slices[0]
        if attempt:
            others=[s for s in slices if abs(s[1]-pick[1])>=.15]
            if others: pick=others[min(attempt-1,len(others)-1)]
        _,_,x,y,h=pick
        ctr = ctr+x*m+y*n
    z = table+np.clip(.53*(h-table)-.002*min(attempt,2),.010-.001*min(attempt,2),.065)
    return np.r_[ctr,z], n, True


def yaw(r,a):
    c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]])@r


def incline(r, direction, angle):
    # Turn a downward approach toward direction in the table plane.
    dx,dy=direction/np.linalg.norm(direction)
    axis=np.array([dy,-dx,0.])
    K=np.array([[0.,0.,axis[1]],[0.,0.,-axis[0]],[-axis[1],axis[0],0.]])
    return (np.eye(3)+math.sin(angle)*K+(1-math.cos(angle))*(K@K))@r


def pose_group(tcp, minor, tool, arms, group, attempt):
    out=[]
    for arm in arms:
        r=rotq([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
        aligned = math.atan2(minor[1],minor[0])-math.atan2(r[1,1],r[0,1]) if tool else 0.
        reach=np.array([tcp[0]+(.34 if arm=='left' else -.34),.48+tcp[1]])
        if np.linalg.norm(reach)<.01: reach=np.array([0.,1.])
        if group==0:
            angles = [aligned,aligned+math.pi] if tool else [0.]
            tilt = 0.
        elif group==1:
            angles = [aligned,aligned+math.pi,0.]; tilt=.32
        elif group==2:
            angles = [aligned+.43,aligned-.43,aligned+math.pi+.43,aligned+math.pi-.43,0.,math.pi]; tilt=0.
        else:
            angles = [aligned,aligned+math.pi,0.,.78,-.78,math.pi]; tilt=.50
        for angle in angles:
            R=yaw(r,angle)
            if tilt: R=incline(R,reach,tilt)
            wrist=tcp-.145*R[:,0]
            out.append((arm,wrist,quat(R)))
    return out


def approach(robot,tcp,minor,tool,attempt):
    arms=('left','right') if tcp[0]<=0 else ('right','left')
    for group in range(4):
        choices=[]
        for i,(arm,w,q) in enumerate(pose_group(tcp,minor,tool,arms,group,attempt)):
            if not tool and group==0:
                choices.append((i,i,arm,w,q)); continue
            kin=robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)
            if kin['ok']:
                choices.append((float(kin['joint_cost'])+.04*(arm!=arms[0]),i,arm,w,q))
        choices.sort(key=lambda c:(c[0],c[1]))
        # A lower standoff is often easier at the back edge of the table.
        for low in [False,True]:
            for _,_,arm,w,q in choices:
                z=w[2]+.045 if low else max(1.02,w[2]+.065)
                pos=[float(w[0]),float(w[1]),float(z)]
                if not robot.check_ik(arm,pos,q): continue
                if robot.remaining_steps()<12: return None
                if robot.move('approach',arm,pos,q): return arm,w.tolist(),q
    return None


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
        plan=approach(robot,tcp,minor,tool,attempt)
        if plan is None:
            if attempt==0 and robot.remaining_steps()>55: continue
            return 'approach_plans_rejected'
        arm,w,q=plan
        robot.gripper(arm,1)
        if robot.move('contact',arm,w,q):
            robot.preclose_servo(arm,w,q,max_steps=8)
            robot.gripper(arm,0)
            rise=.153 if tool else .14
            heights=[max(1.06,w[2]+rise),max(1.06,w[2]+.12),w[2]+.113]
            for z in dict.fromkeys(round(float(z),4) for z in heights):
                if robot.move('lift',arm,[w[0],w[1],z],q): break
        if robot.remaining_steps()<25: return 'budget_limited'
        # A confirmed lift terminates natively. Clear the view before re-detecting.
        if not robot.retreat_home(arm): return 'retreat_plan_rejected'
        robot.gripper(arm,1)
        if robot.remaining_steps()<35: return 'budget_limited'
    return 'attempts_exhausted'
