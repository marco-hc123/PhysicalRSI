import math
import numpy as np


def matrix(q):
    w,x,y,z = np.asarray(q, dtype=float) / np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def yaw(q, angle):
    c,s = math.cos(angle/2), math.sin(angle/2)
    w,x,y,z = q
    v = np.array([c*w-s*z,c*x-s*y,c*y+s*x,c*z+s*w])
    return (v / np.linalg.norm(v)).tolist()


def bowls(obs):
    rows = obs.get('instances', [])
    named = [b for b in rows if 'bowl' in (str(b.get('name',''))+' '+str(b.get('category',''))).lower()]
    if named:
        rows = named
    out = []
    for b in rows:
        p = np.asarray(b['p'], dtype=float).reshape(-1)[:3]
        if len(p) != 3 or not np.all(np.isfinite(p)):
            continue
        r = b.get('radius')
        if r is None or not (.018 < r < .17):
            cloud = np.asarray(b.get('cloud', []), dtype=float)
            r = .07
            if cloud.ndim == 2 and len(cloud) >= 12:
                radii = np.linalg.norm(cloud[:,:2]-p[:2], axis=1)
                radii = radii[np.isfinite(radii)]
                if len(radii):
                    r = float(np.clip(np.percentile(radii,94), .025, .14))
        out.append((p.copy(), float(r)))
    return out


def delivery(robot, arm, center, wrist, q, target, start, angles):
    off = wrist-center
    for deg in angles:
        a = math.radians(deg)
        c,s = math.cos(a), math.sin(a)
        release = target + np.array([c*off[0]-s*off[1],s*off[0]+c*off[1],off[2]])
        dq = yaw(q,a)
        if not robot.check_ik(arm, release, dq, kinematic=True, details=True)['ok']:
            continue
        for dz in (.075,.045,.022):
            hover = release + [0,0,dz]
            if start is None:
                route = robot.check_ik(arm,hover,dq,details=True)
            else:
                route = robot.check_ik(arm,hover,dq,start=start,details=True)
            if route['ok'] and robot.check_ik(arm,release,dq,start=route['end']):
                return hover,release,dq
    return None


def plan(robot, src, target, attempt):
    center,r = src
    baseq = {'left':[.613,-.3593,.6163,.3392], 'right':[.3814,-.6197,.3785,.572]}
    degs = (0,-40,40,-85,85,180) if not attempt else ((-32,32,0,-90,90,180) if attempt == 1 else (55,-65,130,-130,0))
    for deg in degs:
        choices = []
        for arm, bq in baseq.items():
            az = math.radians(deg) + (math.pi if arm=='left' else 0)
            radial = np.array([math.cos(az),math.sin(az),0.])
            tcp = center + radial*(r-(.002 if attempt else 0.)) + [0,0,-(.009 if not attempt else .013)]
            rot0 = matrix(bq)
            delta = az-math.atan2(rot0[1,1],rot0[0,1])
            flips = []
            for ang in (delta,delta+math.pi):
                q = yaw(bq,ang)
                wrist = tcp - .145*matrix(q)[:,0]
                k = robot.check_ik(arm,wrist,q,details=True,kinematic=True)
                if k['ok']:
                    flips.append((k['joint_cost'],wrist,q))
            for cost,wrist,q in sorted(flips,key=lambda f:f[0]):
                for h in (max(1.02,wrist[2]+.08),wrist[2]+.055):
                    high = np.array([wrist[0],wrist[1],h])
                    path = robot.check_ik(arm,high,q,details=True)
                    if path['ok'] and robot.check_ik(arm,wrist,q,start=path['end']):
                        choices.append((path['length'],cost,arm,wrist,q,high,path['end']))
                        break
        for _,_,arm,wrist,q,high,end in sorted(choices,key=lambda f:f[:2]):
            dest = delivery(robot,arm,center,wrist,q,target,end,(0,30,-30,60,-60,90,-90,135,-135,180))
            if dest is not None:
                return arm,wrist,q,high,dest
    return None


def execute(robot, src, target, pick):
    arm,wrist,q,high,dest = pick
    def home():
        return 'retry' if robot.retreat_home(arm) else 'stop'
    if not robot.move('approach',arm,high,q):
        return home()
    if not robot.move('contact',arm,wrist,q,slow=True):
        return home()
    robot.gripper(arm,0)
    def put_back():
        if robot.move('recover_high',arm,high,q) and robot.move('recover_source',arm,wrist,q,slow=True):
            robot.gripper(arm,1)
            robot.move('recover_clear',arm,high,q)
            return home()
        return 'stop'
    if not robot.move('lift',arm,high,q):
        return put_back()
    for i in range(2):
        hover,release,dq = dest
        if robot.move('stack_hover',arm,hover,dq) and robot.move('stack_release_position',arm,release,dq,slow=True):
            robot.step_joint_delta(arm,[0]*6)
            robot.gripper(arm,1)
            robot.move('stack_clear',arm,hover,dq)
            return 'ok' if robot.retreat_home(arm) else 'stop'
        if i == 0:
            dest = delivery(robot,arm,src[0],wrist,q,target,None,(0,-30,30,-60,60,-90,90,180))
            if dest is None:
                break
    return put_back()


def near_top(scene, top, radius):
    close = [p for p,r in scene if np.linalg.norm(p[:2]-top[:2]) < max(.045,min(.08,radius*.9)) and top[2]-.065 < p[2] < top[2]+.12]
    return max(close,key=lambda p:p[2]) if close else None


def source_update(scene, src, top):
    p,r = src
    matches = [b for b in scene if np.linalg.norm(b[0][:2]-p[:2]) < max(.05,.85*r) and abs(b[0][2]-p[2]) < .032 and np.linalg.norm(b[0][:2]-top[:2]) > .95*r]
    return min(matches,key=lambda b:np.linalg.norm(b[0]-p)) if matches else None


def policy(robot, memory):
    obs = robot.observe_3d()
    scene = bowls(obs)
    if len(scene) != 3:
        obs = robot.observe_3d(reobserve=True)
        scene = bowls(obs)
    if len(scene) != 3:
        return 'three_rims_not_resolved'
    table = float(obs['z_table'])
    def gap(src):
        return float(np.clip(src[0][2]-table+.004,.065,.085))
    for arm in ('left','right'):
        robot.gripper(arm,1)
    pick = None
    for bi in sorted(range(3),key=lambda j:abs(scene[j][0][0])):
        top,base_r = scene[bi]
        others = sorted([s for j,s in enumerate(scene) if j != bi],key=lambda s:np.linalg.norm(s[0][:2]-top[:2]))
        for j,src in enumerate(others):
            pick = plan(robot,src,top+[0,0,gap(src)],0)
            if pick is not None:
                queue = [src, others[1-j]]
                break
        if pick is not None:
            break
    if pick is None:
        return 'no_complete_route'
    for i in range(2):
        src = queue[i]
        for attempt in range(3):
            if robot.remaining_steps() < 95:
                return 'terminal_action_reserve'
            dz = gap(src)
            target = top+[0,0,dz]
            if pick is None:
                pick = plan(robot,src,target,attempt)
            if pick is None:
                return 'no_complete_route'
            result = execute(robot,src,target,pick)
            pick = None
            if result == 'stop':
                return 'motion_recovery_failed'
            fresh = bowls(robot.observe_3d(reobserve=True))
            still = source_update(fresh,src,top)
            rim = near_top(fresh,top,base_r)
            if result == 'retry' or (still is not None and (rim is None or rim[2] < top[2]+.008)):
                if still is not None:
                    src = still
                continue
            if i == 0:
                nxt = source_update(fresh,queue[1],top)
                if nxt is not None:
                    queue[1] = nxt
                newtop = top.copy()
                if rim is not None:
                    newtop[:2] = rim[:2]
                newtop[2] = rim[2] if rim is not None and rim[2] > top[2]+.006 else top[2]+.8*dz
                top = newtop
            break
        else:
            return 'transfer_not_confirmed'
    return 'stack_sequence_complete'
