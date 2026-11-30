import math
import numpy as np


def quat(R):
    # Pick the largest quaternion component to avoid a division near zero.
    a,b,c = R[0]
    d,e,f = R[1]
    g,h,i = R[2]
    t = np.array([1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i])
    k = int(np.argmax(t))
    q = np.array(([t[0],h-f,c-g,d-b], [h-f,t[1],b+d,c+g], [c-g,b+d,t[2],f+h], [d-b,c+g,f+h,t[3]])[k])
    q /= np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def bowls(obs):
    out = []
    for obj in obs['instances']:
        p = np.asarray(obj['p'],float).copy()
        cloud = np.asarray(obj['cloud'],float)
        if p.shape != (3,) or not np.isfinite(p).all():
            continue
        r = float(np.clip(obj.get('radius',.072),.058,.087))
        # Use just the upper annulus, not the box extrema (which can include an arm).
        if cloud.ndim==2 and len(cloud)>60:
            xy = cloud[:,:2]
            rr = np.linalg.norm(xy-p[:2],axis=1)
            good = (np.abs(cloud[:,2]-p[2])<.0065)&(abs(rr-r)<.016)
            if good.sum()>55:
                pts = xy[good]-p[:2]
                off = np.zeros(2)
                rad = r
                for _ in range(4):
                    dif = pts-off
                    ds = np.maximum(.001,np.linalg.norm(dif,axis=1))
                    err = ds-rad
                    J = np.column_stack((dif/ds[:,None],np.ones(len(ds))))
                    w = np.minimum(1.,.003/np.maximum(.0001,abs(err)))
                    inc = np.linalg.lstsq(J*w[:,None],err*w,rcond=None)[0]
                    off += inc[:2]
                    rad += inc[2]
                if np.linalg.norm(off)<.014 and abs(rad-r)<.013:
                    p[:2] += off
                    r = float(rad)
        out.append((p,r))
    return out


def side(arm):
    return 1 if arm=='right' else -1


def angles(arm,p):
    s = side(arm)
    a = math.degrees(math.atan2(max(.08,p[1]+.48),.36-s*p[0]))
    ideal = int(np.clip(15*round(a/15),15,120))
    return list(dict.fromkeys([ideal,45,80,15,105,-15,135,-45]))


def pose(arm,p,r,ang,tilt,flip,extra):
    s = side(arm)
    v = math.radians(ang)
    u = np.array([s*math.cos(v),-math.sin(v),0.])
    up = np.array([0.,0.,1.])
    a = math.radians(tilt)
    x = -math.sin(a)*u-math.cos(a)*up
    y = (math.cos(a)*u-math.sin(a)*up)*(-s)*( -1 if flip else 1 )
    R = np.column_stack((x,y,np.cross(x,y)))
    # TCP at the wall below the lip. Tool x follows the wall down and inward.
    tcp = p+(r-.009-extra*.002)*u-(.018+extra*.002)*up
    return tcp-.145*x,quat(R)


def above(p,dz):
    return p+np.array([0.,0.,dz])


def search(robot,src,dst,delta,cache,variant=0,short=False):
    p,r = src
    dest = above(dst[0],delta)
    def kin(arm,pt,q):
        key=(arm,)+tuple(np.round(pt,4))+tuple(np.round(q,4))
        if key not in cache:
            cache[key] = bool(robot.check_ik(arm,pt,q,details=True,kinematic=True)['ok'])
        return cache[key]
    def route(arm,pt,q,start=None):
        if start is None:
            return robot.check_ik(arm,pt,q,details=True)
        return robot.check_ik(arm,pt,q,start=start,details=True)
    # Usually use the ipsilateral arm. A central source can be taken with either.
    arms=sorted(('left','right'),key=lambda a:max(abs(p[0]-.34*side(a)),abs(dest[0]-.34*side(a)))+.25*abs(p[0]-.34*side(a)))
    modes=[(29,False),(42,False),(15,False),(29,True),(5,False),(42,True)]
    if variant:
        modes=[(38,False),(23,False),(35,True),(10,False),(46,False)]
    if short:
        modes=modes[:3]
    for tilt,flip in modes:
        for arm in arms:
            s=side(arm)
            if min(s*p[0],s*dest[0])<-.235:
                continue
            aa=angles(arm,p)
            bb=angles(arm,dest)
            # Discard unreachable delivery orientations before testing pickup routes.
            land=[]
            for b in bb:
                dp,dq=pose(arm,dest,r,b,tilt,flip,variant)
                if not kin(arm,dp,dq):
                    continue
                for clearance in (.042,.023):
                    hp=above(dp,clearance if delta>.02 else .075)
                    if kin(arm,hp,dq):
                        land.append((b,dp,dq,hp))
                        break
            if not land:
                continue
            for a in aa:
                wp,q=pose(arm,p,r,a,tilt,flip,variant)
                if not kin(arm,wp,q):
                    continue
                for height in (.083,.060,.045):
                    high=above(wp,height)
                    if not kin(arm,high,q):
                        continue
                    approach=route(arm,high,q)
                    if not approach['ok']:
                        continue
                    contact=route(arm,wp,q,approach['end'])
                    if not contact['ok']:
                        continue
                    lift=route(arm,high,q,contact['end'])
                    if not lift['ok']:
                        continue
                    for b,dp,dq,hp in sorted(land,key=lambda v:abs(v[0]-a)):
                        hov=route(arm,hp,dq,lift['end'])
                        if hov['ok'] and route(arm,dp,dq,hov['end'])['ok']:
                            return (arm,wp,q,high,hp,dq,dp)
                    break
    return None


def execute(robot,plan):
    arm,wp,q,high,hp,dq,dp=plan
    def go(label,p,orient,slow=True):
        return robot.move(label,arm,p,orient,slow=slow)
    if robot.opening(arm)<.9:
        robot.gripper(arm,1)
    if not go('approach',high,q,False) or not go('contact',wp,q):
        robot.retreat_home(arm)
        return False
    robot.preclose_servo(arm,wp,q,max_steps=6)
    robot.gripper(arm,0)
    robot.steady_close(arm)
    if not go('lift',high,q) or not go('stack_hover',hp,dq) or not go('stack_release_position',dp,dq):
        # Don't release at an arbitrary point on the transport path.
        if go('recover_source',high,q) and go('recover_lower',wp,q):
            robot.gripper(arm,1)
            go('recover_clear',high,q)
            robot.retreat_home(arm)
        return False
    robot.step_joint_delta(arm,[0.]*6)
    robot.gripper(arm,1)
    if robot.opening(arm)<.85:
        robot.gripper(arm,1)
    if not go('stack_clear',hp,dq):
        if not go('stack_clear',above(dp,.024),dq):
            robot.retreat_home(arm)
            return False
    return bool(robot.retreat_home(arm))


def dist(a,b):
    return float(np.linalg.norm(a[0][:2]-b[0][:2]))


def choose(robot,items,cache):
    # A base near the front of the overlap region tends to admit both wrists.
    order=sorted(range(3),key=lambda j:abs(items[j][0][0])+.90*max(0.,items[j][0][1]+.18)+.16*sum(dist(items[j],b) for b in items))
    partial=None
    for rank,j in enumerate(order):
        base=items[j]
        rest=sorted([items[k] for k in range(3) if k!=j],key=lambda v:-dist(v,base))
        first=search(robot,rest[0],base,.041,cache,short=(rank!=0))
        if first is None:
            rest.reverse()
            first=search(robot,rest[0],base,.041,cache,short=True)
        if first is None:
            continue
        if partial is None:
            partial=(base,rest,[first,None])
        second=search(robot,rest[1],base,.061,cache,short=(rank!=0))
        if second is not None:
            return base,rest,[first,second]
    return partial


def policy(robot,memory):
    obs=robot.observe_3d()
    items=bowls(obs)
    if len(items)!=3:
        items=bowls(robot.observe_3d(reobserve=True))
    if len(items)!=3:
        return 'three_rims_not_resolved'
    cache={}
    choice=choose(robot,items,cache)
    # If neither outer source can use a common base where it stands, reposition
    # one empty base to a clear, shared workspace before building the tower.
    if (choice is None or choice[2][1] is None) and robot.remaining_steps()>570:
        done=False
        for cx,cy in ((0.,-.19),(.015,-.255),(-.07,-.18)):
            if min(np.linalg.norm(v[0][:2]-[cx,cy]) for v in items)<.155:
                continue
            for j in sorted(range(3),key=lambda k:abs(items[k][0][0]-cx)):
                p,r=items[j]
                base=(np.array([cx,cy,p[2]]),r)
                rest=[v for k,v in enumerate(items) if k!=j]
                relocate=search(robot,items[j],base,.008,cache,short=True)
                if relocate is None:
                    continue
                plans=[search(robot,v,base,z,cache,short=True) for v,z in zip(rest,(.041,.061))]
                if any(v is None for v in plans):
                    continue
                if not execute(robot,relocate):
                    return 'base_transfer_rejected'
                seen=bowls(robot.observe_3d(reobserve=True))
                near=[v for v in seen if dist(v,base)<.062]
                if not near:
                    return 'relocated_base_not_observed'
                base=min(near,key=lambda v:dist(v,base))
                choice=(base,rest,[None,None])
                done=True
                break
            if done:
                break
    if choice is None:
        return 'no_transfer_plan'
    base,rest,plans=choice
    floorbase=base
    for k in range(2):
        src=rest[k]
        plan=plans[k]
        for attempt in range(2):
            if robot.remaining_steps()<115:
                return 'terminal_action_reserve'
            if plan is None:
                plan=search(robot,src,base,.041,cache,variant=attempt)
            if plan is None or not execute(robot,plan):
                return 'transfer_rejected'
            seen=bowls(robot.observe_3d(reobserve=True))
            # Only retry a definite isolated rim, never pinch into a possible stack.
            missed=[v for v in seen if dist(v,base)>.108 and (k==1 or dist(v,rest[1])>.095) and abs(v[0][2]-src[0][2])<.021]
            if missed:
                if attempt==1:
                    return 'bowl_still_separate'
                src=min(missed,key=lambda v:dist(v,src))
                plan=None
                continue
            if k==0:
                near=[v for v in seen if dist(v,base)<.046]
                top=max(near,key=lambda v:v[0][2]) if near else None
                xy=base[0][:2] if top is None else .65*top[0][:2]+.35*base[0][:2]
                dz=.020 if top is None else float(np.clip(top[0][2]-floorbase[0][2],.015,.034))
                newbase=(np.r_[xy,floorbase[0][2]+dz],base[1])
                left=[v for v in seen if dist(v,rest[1])<.045]
                if left:
                    updated=min(left,key=lambda v:dist(v,rest[1]))
                    if dist(updated,rest[1])>.002 or abs(updated[0][2]-rest[1][0][2])>.003:
                        plans[1]=None
                    rest[1]=updated
                if dist(base,newbase)>.002 or abs(dz-.020)>.003:
                    plans[1]=None
                base=newbase
            break
    return 'stack_sequence_complete'
