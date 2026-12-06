import math
import numpy as np


def rotation(q):
    w,x,y,z = np.asarray(q,dtype=float)/np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def quaternion(r):
    a = np.array([1+np.trace(r),1+r[0,0]-r[1,1]-r[2,2],1-r[0,0]+r[1,1]-r[2,2],1-r[0,0]-r[1,1]+r[2,2]])
    i = int(np.argmax(a))
    t = 2*math.sqrt(a[i])
    d,e,f = r[2,1]-r[1,2],r[0,2]-r[2,0],r[1,0]-r[0,1]
    g,h,k = r[0,1]+r[1,0],r[0,2]+r[2,0],r[1,2]+r[2,1]
    q = np.array([(t/4,d/t,e/t,f/t),(d/t,t/4,g/t,h/t),(e/t,g/t,t/4,k/t),(f/t,h/t,k/t,t/4)][i])
    return (q if q[0]>=0 else -q).tolist()


def yaw(a):
    c,s = math.cos(a),math.sin(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])


def up(p,h):
    return p+np.array([0.,0.,h])


def scene(robot,fresh=False):
    items = robot.observe_3d(reobserve=fresh).get('instances',[])
    named = [b for b in items if 'bowl' in (str(b.get('name',''))+' '+str(b.get('category',''))).lower()]
    result = []
    for b in (named if named else items):
        p = np.asarray(b.get('p',[]),dtype=float)
        if p.shape!=(3,) or not np.isfinite(p).all():
            continue
        radius = b.get('radius')
        if radius is None or not (0.015<float(radius)<0.16):
            cloud = np.asarray(b.get('cloud',[]),dtype=float)
            if cloud.ndim==2 and len(cloud)>8 and cloud.shape[1]>=3:
                radius = np.percentile(np.linalg.norm(cloud[:,:2]-p[:2],axis=1),93)
            else:
                radius = 0.062
        result.append((p.copy(),float(radius)))
    return result


def delivery(robot,arm,rot,offset,dest,start,spread):
    angles = list(dict.fromkeys([0,-spread,30,-30,60,-60,90,-90,180]))
    for deg in angles:
        turn = yaw(math.radians(deg))
        q = quaternion(turn@rot)
        drop = dest+turn@offset
        if not robot.check_ik(arm,drop,q,details=True,kinematic=True)['ok']:
            continue
        for gap in (.065,.035,.02):
            hover = up(drop,gap)
            if start is None:
                route = robot.check_ik(arm,hover,q,details=True)
            else:
                route = robot.check_ik(arm,hover,q,details=True,start=start)
            if route['ok'] and robot.check_ik(arm,drop,q,start=route['end']):
                return hover,drop,q
    return None


def plan(robot,bowl,dest,attempt):
    center,radius = bowl
    arms = ('left','right') if center[0]<=0 else ('right','left')
    spreads = (0,35,-35,70,-70,135,180) if attempt==0 else (-25,25,0,-65,65,135,180)
    for spread in spreads:
        for arm in arms:
            theta = math.radians(spread)+(math.pi if arm=='left' else 0.)
            n = np.array([math.cos(theta),math.sin(theta)])
            tcp = center+np.r_[n*radius*(1. if attempt==0 else .97),-.009 if attempt==0 else -.014]
            neutral = rotation([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
            angle = theta-math.atan2(neutral[1,1],neutral[0,1])
            poses = []
            for a in (angle,angle+math.pi):
                rot = yaw(a)@neutral
                q = quaternion(rot)
                low = tcp-.145*rot[:,0]
                ik = robot.check_ik(arm,low,q,details=True,kinematic=True)
                if ik['ok']:
                    poses.append((ik['joint_cost'],rot,q,low))
            for _,rot,q,low in sorted(poses,key=lambda x:x[0]):
                high = up(low,max(.086,1.02-low[2]))
                route = robot.check_ik(arm,high,q,details=True)
                if not route['ok'] or not robot.check_ik(arm,low,q,start=route['end']):
                    continue
                offset = low-center
                dst = delivery(robot,arm,rot,offset,dest,route['end'],spread)
                if dst is not None:
                    return arm,low,high,q,rot,offset,spread,dst
    return None


def execute(robot,p,dest):
    arm,low,high,q,rot,offset,spread,dst = p
    def go(label,pos,quat,slow=False):
        return robot.move(label,arm,pos,quat,slow=slow)
    def home():
        return robot.retreat_home(arm)
    def replace():
        if not go('source_return',high,q):
            return 'stop'
        near = up(low,.024)
        go('source_lower',near,q,True)
        robot.gripper(arm,1)
        go('source_clear',high,q)
        return 'retry' if home() else 'stop'
    if not go('approach',high,q):
        return 'retry' if home() else 'stop'
    if not go('contact',low,q,True):
        go('clear',high,q)
        return 'retry' if home() else 'stop'
    robot.gripper(arm,0)
    if not go('lift',high,q,True):
        if go('source_lower',up(low,.018),q):
            robot.gripper(arm,1)
            go('clear',high,q)
            return 'retry' if home() else 'stop'
        return replace()
    hover,drop,dq = dst
    if not go('stack_hover',hover,dq):
        dst = delivery(robot,arm,rot,offset,dest,None,spread)
        if dst is None:
            return replace()
        hover,drop,dq = dst
        if not go('stack_hover',hover,dq):
            return replace()
    if not go('stack_release_position',drop,dq,True):
        return replace()
    robot.step_joint_delta(arm,[0.]*6)
    robot.gripper(arm,1)
    if not go('stack_clear',hover,dq):
        go('short_clear',up(drop,.035),dq)
    return 'placed' if home() else 'stop'


def distance(p,q):
    return float(np.linalg.norm(p[:2]-q[:2]))


def policy(robot,memory):
    bowls = scene(robot)
    if len(bowls)!=3:
        bowls = scene(robot,True)
    if len(bowls)!=3:
        return 'three_rims_not_resolved'
    robot.gripper('left',1)
    robot.gripper('right',1)
    largest = max(r for _,r in bowls)
    bases = sorted(range(3),key=lambda i:(largest-bowls[i][1]>.016, abs(bowls[i][0][0])+.12*sum(distance(bowls[i][0],b[0]) for b in bowls)))
    for base_id in bases:
        anchor = bowls[base_id][0].copy()
        tower = anchor.copy()
        pending = [i for i in range(3) if i!=base_id]
        tries = {i:0 for i in pending}
        layers = 0
        while pending:
            if robot.remaining_steps()<115:
                return 'action_reserve'
            ids = sorted(pending,key=lambda i:(tries[i],largest-bowls[i][1]>.016,distance(bowls[i][0],tower)))
            dest = up(tower,.060)
            selected = None
            for i in ids:
                if tries[i]>=2:
                    continue
                p = plan(robot,bowls[i],dest,tries[i])
                if p is not None:
                    selected = i
                    break
            if selected is None:
                break
            i = selected
            tries[i] += 1
            result = execute(robot,p,dest)
            if result=='stop':
                return 'retreat_unavailable'
            if result=='retry':
                continue
            seen = scene(robot,True)
            near_stack = [c for c,r in seen if distance(c,anchor)<.048]
            old = bowls[i][0]
            still_there = [b for b in seen if distance(b[0],old)<.040 and distance(b[0],tower)>.072 and abs(b[0][2]-old[2])<.030]
            if still_there:
                bowls[i] = min(still_there,key=lambda b:distance(b[0],old))
            else:
                pending.remove(i)
                layers += 1
                if near_stack:
                    top = max(near_stack,key=lambda c:c[2])
                    tower[:2] = .25*anchor[:2]+.75*top[:2]
                    tower[2] = np.clip(top[2],anchor[2]+.010*layers,anchor[2]+.044*layers)
                else:
                    tower[2] = anchor[2]+.018*layers
            for j in pending:
                near = [b for b in seen if distance(b[0],bowls[j][0])<.048 and distance(b[0],tower)>.072]
                if near:
                    bowls[j] = min(near,key=lambda b:distance(b[0],bowls[j][0]))
        if not pending:
            return 'stack_sequence_complete'
        if layers:
            return 'remaining_delivery_unavailable'
    return 'no_complete_route'
