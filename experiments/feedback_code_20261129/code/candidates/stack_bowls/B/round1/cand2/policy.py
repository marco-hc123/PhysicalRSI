import math
import numpy as np


def unit(v):
    return v / max(float(np.linalg.norm(v)), 1e-12)


def quaternion(m):
    # Select the best-conditioned of the four quaternion components.
    a, b, c = m[0, 0], m[1, 1], m[2, 2]
    i = int(np.argmax([1+a+b+c, 1+a-b-c, 1-a+b-c, 1-a-b+c]))
    x, y, z = m[2,1]-m[1,2], m[0,2]-m[2,0], m[1,0]-m[0,1]
    xy, xz, yz = m[0,1]+m[1,0], m[0,2]+m[2,0], m[1,2]+m[2,1]
    q = unit(np.array([[1+a+b+c,x,y,z], [x,1+a-b-c,xy,xz], [y,xy,1-a+b-c,yz], [z,xz,yz,1-a-b+c]][i]))
    return (q if q[0] >= 0 else -q).tolist()


def rim(obj):
    p = np.array(obj['p'], dtype=float).copy()
    cloud = np.asarray(obj['cloud'], dtype=float).reshape(-1,3)
    r = float(np.clip(obj.get('radius', .072), .056, .088))
    # Restrict the circle fit to the lip. Full instance extents can include
    # background points well above the bowl.
    lip = cloud[(cloud[:,2] > p[2]-.007) & (cloud[:,2] < p[2]+.006), :2]
    off = lip-p[:2]
    d = np.linalg.norm(off,axis=1)
    ok = (d > r-.020) & (d < r+.018)
    off, d = off[ok], d[ok]
    sectors = ((np.arctan2(off[:,1],off[:,0])+math.pi)*12/math.pi).astype(int)%24
    pts = []
    for j in range(24):
        mask = sectors==j
        if mask.sum() >= 5:
            u, ds = off[mask], d[mask]
            pts.append(u[np.argmin(np.abs(ds-np.percentile(ds,80)))])
    if len(pts) >= 13:
        u = np.asarray(pts)
        for _ in range(2):
            h = np.linalg.lstsq(np.column_stack((2*u,np.ones(len(u)))), (u*u).sum(1), rcond=None)[0]
            rr = np.linalg.norm(u-h[:2],axis=1)
            rad = float(np.median(rr))
            keep = abs(rr-rad) < .0038
            if keep.sum()<10 or keep.all(): break
            u = u[keep]
        if np.linalg.norm(h[:2])<.014 and abs(rad-r)<.015:
            p[:2] += .85*h[:2]
            r = .15*r+.85*rad
    return p, r


def liftpoint(p, dz):
    return p + np.array([0.,0.,dz])


def pose(center, radius, side, angle, tilt, sign, retry):
    ang, inc = math.radians(angle), math.radians(tilt)
    nx, ny = side*math.cos(ang), math.sin(ang)
    s,c = math.sin(inc),math.cos(inc)
    forward = np.array([-s*nx,-s*ny,-c])
    jaw = sign*np.array([c*nx,c*ny,-s])
    q = quaternion(np.column_stack((forward,jaw,np.cross(forward,jaw))))
    inset, depth = (.007,.019) if not retry else (.009,.023)
    tcp = center + np.array([(radius-inset)*nx,(radius-inset)*ny,-depth])
    return tcp - .145*forward, q


class Planner:
    def __init__(self, robot):
        self.robot = robot
        self.cache = {}

    def kin(self, arm, p, q):
        k = (arm,tuple(np.round(p,5)),tuple(np.round(q,5)))
        if k not in self.cache:
            self.cache[k] = bool(self.robot.check_ik(arm,p,q,kinematic=True,details=True)['ok'])
        return self.cache[k]

    def path(self, arm, p, q, start=None):
        if start is None: v = self.robot.check_ik(arm,p,q,details=True)
        else: v = self.robot.check_ik(arm,p,q,start=start,details=True)
        return v['end'] if v['ok'] else None

    def plan(self, item, support, bare=False, retry=False):
        # support is the rim height of the uppermost resting bowl (or the
        # intended resting rim height at an empty table site).
        src,r = item
        arms = sorted([('left',-1.),('right',1.)],key=lambda a: -a[1]*(src[0]+.40*support[0]))
        for arm,side in arms:
            if min(side*src[0],side*support[0]) < -.225: continue
            for tilt,sign in [(20,side*-1),(32,side*-1),(4,side*-1),(20,side),(4,side)]:
                angles = [-45,0,-90,45,-135,90,180,135]
                if retry: angles = [-90,45,0,-135,-45,90,135,180]
                # Reject unreachable delivery endpoints before searching
                # collision-aware routes from a particular grasp.
                places = []
                for a in angles:
                    dest = liftpoint(support,.009 if bare else .036)
                    w,q = pose(dest,r,side,a,tilt,sign,retry)
                    if not self.kin(arm,w,q): continue
                    for up in ((.064,.048) if bare else (.039,.025)):
                        h = liftpoint(w,up)
                        if self.kin(arm,h,q):
                            places.append((a,h,w,q))
                if not places: continue
                tested = 0
                for a in angles:
                    w,q = pose(src,r,side,a,tilt,sign,retry)
                    if not self.kin(arm,w,q): continue
                    for up in (.074,.050,.036):
                        hi = liftpoint(w,up)
                        if not self.kin(arm,hi,q): continue
                        jh = self.path(arm,hi,q)
                        if jh is None: continue
                        jc = self.path(arm,w,q,jh)
                        if jc is None: continue
                        jl = self.path(arm,hi,q,jc)
                        if jl is None: continue
                        candidates = sorted(places, key=lambda t: .38*abs((a-t[0]+180)%360-180)+angles.index(t[0])*8)
                        for _,hover,release,dq in candidates[:10]:
                            jv = self.path(arm,hover,dq,jl)
                            if jv is not None and self.path(arm,release,dq,jv) is not None:
                                return arm,hi,w,q,hover,release,dq
                        tested += 1
                        break
                    if tested>=3: break
        return None


def execute(robot, plan):
    arm,hi,w,q,hover,release,dq = plan
    if robot.remaining_steps()<108: return 'reserve'
    if robot.opening(arm)<.9: robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q):
        robot.retreat_home(arm)
        return 'approach_failed'
    if not robot.move('contact',arm,w,q,slow=True):
        robot.move('clear_source',arm,hi,q)
        robot.retreat_home(arm)
        return 'contact_failed'
    robot.preclose_servo(arm,w,q,max_steps=4)
    robot.gripper(arm,0)
    robot.steady_close(arm)
    lifted = robot.move('lift',arm,hi,q,slow=True)
    over = lifted and robot.move('stack_hover',arm,hover,dq)
    placed = over and robot.move('stack_release_position',arm,release,dq,slow=True)
    if not placed:
        if over and not robot.move('recover_hover',arm,hover,dq): return 'recovery_blocked'
        if lifted and not robot.move('recover_source',arm,hi,q): return 'recovery_blocked'
        if not robot.move('set_down',arm,w,q,slow=True): return 'recovery_blocked'
        robot.gripper(arm,1)
        if not robot.move('clear_source',arm,hi,q): return 'clear_blocked'
        if not robot.retreat_home(arm): return 'home_blocked'
        return 'transfer_failed'
    robot.gripper(arm,1)
    if robot.opening(arm)<.80: robot.gripper(arm,1)
    for _ in range(2): robot.step_joint_delta(arm,[0.]*6)
    if not robot.move('stack_clear',arm,hover,dq,slow=True):
        if not robot.move('stack_clear',arm,liftpoint(release,.022),dq,slow=True): return 'clear_blocked'
    if not robot.retreat_home(arm): return 'home_blocked'
    return 'released'


def set_layout(planner, items):
    # First try two transfers, without disturbing a resting base.
    choices = sorted(range(3),key=lambda i: abs(items[i][0][0]-np.median([u[0][0] for u in items]))+.55*max(0.,items[i][0][1]+.18))
    saved = {}
    for b in choices:
        support = items[b][0]
        others = sorted((i for i in range(3) if i!=b),key=lambda i:-abs(items[i][0][0]-support[0]))
        for i,j in (others,others[::-1]):
            plans=[]
            for k,delta in ((i,0.),(j,.020)):
                key=b,k,delta
                if key not in saved: saved[key]=planner.plan(items[k],liftpoint(support,delta))
                if saved[key] is None: break
                plans.append(saved[key])
            if len(plans)==2: return support.copy(), [(i,False),(j,False)], plans[0]
    # Use a real bowl as the foundation at a new site reachable from both sides.
    sites = [(x,y) for y in (-.205,-.255,-.155,-.285) for x in (0.,-.060,.060)]
    options=[]
    for b in choices:
        s = items[b][0]
        for x,y in sites:
            loc=np.array([x,y,s[2]])
            gaps=[np.linalg.norm(it[0][:2]-loc[:2]) for it in items]
            if min(gaps[i] for i in range(3) if i!=b)<.169 or gaps[b]<.055: continue
            options.append((abs(x)+.75*abs(y+.205)+.45*gaps[b],b,loc))
    for _,b,loc in sorted(options,key=lambda e:e[0])[:12]:
        first=planner.plan(items[b],loc,bare=True)
        if first is None: continue
        others=sorted((i for i in range(3) if i!=b),key=lambda i:-items[i][0][1])
        for i,j in (others,others[::-1]):
            if planner.plan(items[i],loc) is not None and planner.plan(items[j],liftpoint(loc,.020)) is not None:
                return loc,[(b,True),(i,False),(j,False)],first
    return None


def inspect_scene(robot, src, support, bare):
    obs=robot.observe_3d(reobserve=True)
    missed=None
    tops=[]
    centers=[]
    for obj in obs['instances']:
        p=np.asarray(obj['p'],dtype=float)
        ds=np.linalg.norm(p[:2]-src[:2]); dd=np.linalg.norm(p[:2]-support[:2])
        if ds<.063 and ds+.020<dd and abs(p[2]-src[2])<.022:
            missed=rim(obj)
        if dd<.047: centers.append(p[:2])
        cloud=np.asarray(obj['cloud'],dtype=float).reshape(-1,3)
        rad=np.linalg.norm(cloud[:,:2]-support[:2],axis=1)
        zs=cloud[(rad<.088)&(rad>.040)&(cloud[:,2]>=support[2]-.012)&(cloud[:,2]<=support[2]+(.017 if bare else .058)),2]
        if len(zs)>50: tops.append(float(np.percentile(zs,97)))
    out=support.copy()
    if centers:
        xy=np.median(np.asarray(centers),axis=0)
        if np.linalg.norm(xy-out[:2])<.027: out[:2]+=(xy-out[:2])*(.85 if bare else .55)
    delta=(max(tops)-support[2]) if tops else 0.
    if bare:
        if abs(delta)<.010: out[2]+=delta
    else: out[2]+=delta if .009<=delta<=.050 else .020
    return missed,out


def policy(robot,memory):
    obs=robot.observe_3d()
    if len(obs['instances'])!=3: obs=robot.observe_3d(reobserve=True)
    if len(obs['instances'])!=3: return 'three_rims_not_resolved'
    items=[rim(o) for o in obs['instances']]
    planner=Planner(robot)
    layout=set_layout(planner,items)
    if layout is None: return 'no_full_layout_route'
    support,order,initial=layout
    for ordinal,(i,bare) in enumerate(order):
        for trial in range(2):
            if robot.remaining_steps()<108: return 'terminal_action_reserve'
            plan=initial if ordinal==0 and trial==0 else planner.plan(items[i],support,bare,trial>0)
            if plan is None: return 'no_transfer_route'
            status=execute(robot,plan)
            if status!='released':
                if trial==0 and status in ('approach_failed','transfer_failed','contact_failed'): continue
                return status
            missed,top=inspect_scene(robot,items[i][0],support,bare)
            if missed is not None:
                items[i]=missed
                if trial==1: return 'source_still_occupied'
                continue
            support=top
            break
    for arm in ('left','right'):
        if robot.opening(arm)<.85: robot.gripper(arm,1)
    return 'stack_transfers_finished'
