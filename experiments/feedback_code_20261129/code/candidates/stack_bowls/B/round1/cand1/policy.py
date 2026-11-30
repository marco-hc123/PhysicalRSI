import math
import numpy as np


def _points(obs):
    parts = []
    for item in obs['instances']:
        a = np.asarray(item['cloud'], dtype=float).reshape(-1, 3)
        if len(a):
            parts.append(a[np.isfinite(a).all(axis=1)])
    return np.concatenate(parts) if parts else np.empty((0, 3))


def _ring(a, c, radius, band=.004, tolerance=.014):
    # Fit a horizontal circular lip in a narrow height slice. Equal angular
    # weighting keeps the camera-facing arc from dominating the estimate.
    a = a[np.abs(a[:, 2]-c[2]) < band]
    if len(a) < 32:
        return None
    xy = a[:, :2] - c[:2]
    dist = np.linalg.norm(xy, axis=1)
    mask = np.abs(dist-radius) < tolerance
    xy, dist, z = xy[mask], dist[mask], a[mask, 2]
    if len(z) < 32:
        return None
    sector = ((np.arctan2(xy[:, 1], xy[:, 0])+math.pi)*(16/(2*math.pi))).astype(int) % 16
    edge, heights = [], []
    for k in range(16):
        ix = np.flatnonzero(sector == k)
        if len(ix) >= 3:
            j = ix[np.argsort(dist[ix])[int(.7*(len(ix)-1))]]
            edge.append(xy[j]); heights.append(np.percentile(z[ix], 80))
    if len(edge) < 8:
        return None
    b = np.array(edge); d = np.linalg.norm(b, axis=1)
    mat = np.column_stack((b/np.maximum(d[:, None], 1e-6), np.ones(len(b))))
    v = np.linalg.lstsq(mat, d-radius, rcond=None)[0]
    if np.linalg.norm(v[:2]) > .018 or abs(v[2]) > tolerance or np.median(np.abs(mat @ v - (d-radius))) > .005:
        return None
    return np.r_[c[:2]+v[:2], np.median(heights)], float(radius+v[2]), len(b)


def _objects(obs):
    out = []
    for item in obs['instances']:
        a = np.array(item['cloud'], dtype=float).reshape(-1, 3)
        c = np.array(item['p'], dtype=float).reshape(3)
        r = item.get('radius')
        if r is None:
            r = np.percentile(np.linalg.norm(a[:, :2]-c[:2], axis=1), 90) if len(a) else .071
        r = float(np.clip(r, .055, .091))
        lip = _ring(a, c, r, band=.005)
        if lip is not None:
            c, r, _ = lip
        out.append((c, r))
    return out


def _quaternion(m):
    # Stable diagonal-based conversion, including half turns.
    a,b,c = m[0]; d,e,f = m[1]; g,h,i = m[2]
    s = np.array([1+a+e+i, 1+a-e-i, 1-a+e-i, 1-a-e+i])
    j = int(np.argmax(s)); t = math.sqrt(max(1e-12, s[j]))*2
    if j == 0: q = [t/4, (h-f)/t, (c-g)/t, (d-b)/t]
    elif j == 1: q = [(h-f)/t, t/4, (b+d)/t, (c+g)/t]
    elif j == 2: q = [(c-g)/t, (b+d)/t, t/4, (f+h)/t]
    else: q = [(d-b)/t, (c+g)/t, (f+h)/t, t/4]
    q = np.array(q); q /= np.linalg.norm(q)
    return (q if q[0] >= 0 else -q).tolist()


def _pose(c, r, side, angle, tilt, flip, retry):
    # side is +1 for right. Positive angles bring the grip around to the
    # front of the bowl. Tool X follows the downward/inward bowl wall.
    angle, tilt = math.radians(angle), math.radians(tilt)
    u = np.array([side*math.cos(angle), -math.sin(angle), 0.])
    up = np.array([0.,0.,1.]); st, ct = math.sin(tilt), math.cos(tilt)
    x = -st*u - ct*up
    y = (-side*flip)*(ct*u - st*up)
    q = _quaternion(np.column_stack((x, y, np.cross(x,y))))
    tcp = c + u*(r-(.010 if retry else .0065)) - up*(.022 if retry else .016)
    return tcp-.145*x, q


def _angles(c, side):
    # Near the reach boundary start on the arc facing the arm pedestal.
    if c[1] > -.10 or side*c[0] < -.035:
        return (52, 82, 26, 0, 110, -27, 145, -62, 180)
    return (24, 0, 52, -28, 84, -65, 115, 160)


def _route(robot, arm, p, q, start=None):
    if start is None:
        v = robot.check_ik(arm, p, q, details=True)
    else:
        v = robot.check_ik(arm, p, q, start=start, details=True)
    return v['end'] if v['ok'] else None


def _planner(robot):
    pick_cache = {}; transfer_cache = {}
    def plan(source, dest, retry=False):
        c,r = source
        key = tuple(np.round(np.r_[c,r,dest],4))+(bool(retry),)
        if key in transfer_cache:
            return transfer_cache[key]
        # Preserve the pitch and radial jaw convention between ends of each
        # transfer: a change in the azimuth of contact is just world yaw.
        sides = sorted((-1,1), key=lambda s: max(-s*c[0], -s*dest[0])-.12*s*(c[0]+dest[0]))
        for side in sides:
            if min(side*c[0],side*dest[0]) < -.245:
                continue
            arm = 'right' if side==1 else 'left'
            for tilt,flip in ((18,1),(5,1),(31,1),(18,-1),(31,-1)):
                pk = tuple(np.round(np.r_[c,r],4))+(side,tilt,flip,bool(retry))
                if pk not in pick_cache:
                    pick = None
                    for ang in _angles(c,side):
                        w,q = _pose(c,r,side,ang,tilt,flip,retry)
                        for lift in (.082,.064):
                            hi = w+[0.,0.,lift]
                            j = _route(robot,arm,hi,q)
                            if j is None: continue
                            k = _route(robot,arm,w,q,j)
                            if k is None: continue
                            l = _route(robot,arm,hi,q,k)
                            if l is not None:
                                pick = (w,q,hi,l); break
                        if pick is not None: break
                    pick_cache[pk] = pick
                pick = pick_cache[pk]
                if pick is None: continue
                w,q,hi,l = pick
                for ang in _angles(dest,side):
                    v,t = _pose(dest,r,side,ang,tilt,flip,retry)
                    for clearance in (.037,.023):
                        hover = v+[0.,0.,clearance]
                        j = _route(robot,arm,hover,t,l)
                        if j is not None and _route(robot,arm,v,t,j) is not None:
                            ans = (arm,w,q,hi,v,t,hover)
                            transfer_cache[key] = ans
                            return ans
        transfer_cache[key] = None
        return None
    return plan


def _layout(robot, objs):
    plan = _planner(robot)
    n = range(3); zaxis = np.array([0.,0.,1.])
    order = sorted(n, key=lambda i: objs[i][0][0]); middle = order[1]
    def build(b,base,reloc):
        ids = [i for i in n if i!=b]
        ids.sort(key=lambda i: -np.linalg.norm(objs[i][0][:2]-base[:2]))
        for i,j in (ids,ids[::-1]):
            # The second lip will be updated from a new observation later.
            d1 = base+.040*zaxis; d2 = base+.058*zaxis
            p = plan(objs[i],d1)
            if p is None: continue
            q = plan(objs[j],d2)
            if q is not None:
                return reloc+[(i,d1,p),(j,d2,q)]
        return None
    for b in [middle]+sorted((i for i in n if i!=middle), key=lambda i: abs(objs[i][0][0])):
        if b!=middle and abs(objs[b][0][0])>.205: continue
        instructions = build(b,objs[b][0],[])
        if instructions is not None: return b,objs[b][0].copy(),instructions
    # The shared work area is toward the front of the table. If the original
    # base is unreachable by an incoming arm, move it there while unloaded.
    b = middle; c,r = objs[b]
    for x,y in ((0.,-.18),(0.,-.24),(-.055,-.17),(.055,-.17),(0.,-.115)):
        base = np.array([x,y,c[2]])
        if min(np.linalg.norm(base[:2]-objs[i][0][:2])-objs[i][1]-r for i in n if i!=b) < .017: continue
        if np.linalg.norm(base[:2]-c[:2]) < .03: continue
        drop = base+.007*zaxis
        route = plan(objs[b],drop)
        if route is not None:
            instructions = build(b,base,[(b,drop,route)])
            if instructions is not None: return b,base,instructions
    return None


def _execute(robot, cmd, src, dest):
    arm,w,q,hi,v,t,hover = cmd
    c,r = src
    if robot.opening(arm)<.9: robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q):
        robot.retreat_home(arm); return 'approach_failed'
    if not robot.move('contact',arm,w,q,slow=True):
        robot.retreat_home(arm); return 'contact_failed'
    robot.gripper(arm,0)
    robot.steady_close(arm)
    def restore():
        if robot.move('recover_source',arm,hi,q) and robot.move('return_to_source',arm,w,q,slow=True):
            robot.gripper(arm,1)
            robot.move('source_clear',arm,hi,q)
            robot.retreat_home(arm)
            return True
        return False
    if not robot.move('lift',arm,hi,q,slow=True):
        restore(); return 'lift_failed'
    a = _points(robot.observe_3d(reobserve=True))
    old = _ring(a,c,r)
    lifted = _ring(a,c+hi-w,r,band=.008)
    if old is not None and old[2]>=11 and lifted is None:
        if restore(): return 'miss'
        return 'source_return_failed'
    if not robot.move('stack_hover',arm,hover,t,slow=True):
        restore(); return 'hover_failed'
    # Correct small lateral transport slip only with positive ring evidence
    # from the *elevated* bowl, not pixels on the receiving bowl.
    expected = dest+hover-v
    a = _points(robot.observe_3d(reobserve=True))
    ring = _ring(a,expected,r,band=.008)
    release = v.copy()
    if ring is not None and ring[2]>=9:
        err = expected-ring[0]
        correction = np.clip(err,[-.012,-.012,-.004],[.012,.012,.006])
        if robot.check_ik(arm,v+correction,t): release = v+correction
    if not robot.move('stack_release_position',arm,release,t,slow=True):
        restore(); return 'delivery_failed'
    robot.gripper(arm,1)
    robot.step_joint_delta(arm,[0.]*6)
    if not robot.move('stack_clear',arm,hover,t):
        if not robot.retreat_home(arm): return 'retreat_failed'
    elif not robot.retreat_home(arm): return 'retreat_failed'
    return 'placed'


def _top(a, base, r):
    # Highest well-supported circular edge near the stack axis. Reject sparse
    # gripper speckles and do not infer a whole bowl height per nested bowl.
    for dz in (.050,.043,.036,.029,.022,.015,.008):
        c = base+np.array([0.,0.,dz]); ring = _ring(a,c,r,band=.0045)
        if ring is not None and ring[2]>=9 and abs(ring[1]-r)<.008:
            return ring[0]
    return None


def policy(robot,memory):
    obs = robot.observe_3d(); objs = _objects(obs)
    if len(objs)!=3:
        objs = _objects(robot.observe_3d(reobserve=True))
    if len(objs)!=3: return 'three_rims_not_resolved'
    layout = _layout(robot,objs)
    if layout is None: return 'no_connected_stack_route'
    b,base,ops = layout
    top = None; count = 0; fresh = None
    for i,goal,cmd in ops:
        if robot.remaining_steps()<115: return 'terminal_action_reserve'
        src = objs[i]; dest = goal.copy()
        if fresh is not None:
            seen = _ring(fresh,src[0],src[1],band=.006)
            if seen is not None: src = seen[:2]
        if i!=b:
            if top is not None: dest = top+np.array([0.,0.,.040])
            elif count==0: dest = base+np.array([0.,0.,.040])
        if np.linalg.norm(src[0]-objs[i][0])>.003 or np.linalg.norm(dest-goal)>.003 or abs(src[1]-objs[i][1])>.003:
            p = _planner(robot)(src,dest)
            if p is not None: cmd = p
            else: src=objs[i]; dest=goal.copy()
        status = _execute(robot,cmd,src,dest)
        if status=='miss' and robot.remaining_steps()>165:
            p = _planner(robot)(src,dest,retry=True)
            if p is not None: status = _execute(robot,p,src,dest)
        if status!='placed': return status
        fresh = _points(robot.observe_3d(reobserve=True))
        if i==b:
            ring = _ring(fresh,base,objs[b][1],band=.007)
            if ring is not None: base = ring[0]
        else:
            count += 1
            top = _top(fresh,base,src[1])
    return 'stack_sequence_complete'
