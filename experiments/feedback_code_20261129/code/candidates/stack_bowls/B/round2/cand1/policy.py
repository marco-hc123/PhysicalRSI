import math
import numpy as np


UP = np.array([0., 0., 1.])


def _cloud(item):
    a = np.asarray(item['cloud'], dtype=float).reshape(-1, 3)
    return a[np.isfinite(a).all(axis=1)]


def _points(obs):
    parts = [_cloud(item) for item in obs['instances']]
    return np.concatenate(parts) if parts else np.empty((0, 3))


def _ring(a, c, radius, band=.004, tolerance=.014):
    a = a[np.abs(a[:, 2]-c[2]) < band]
    if len(a) < 32:
        return None
    xy = a[:, :2]-c[:2]
    dist = np.linalg.norm(xy, axis=1)
    keep = np.abs(dist-radius) < tolerance
    xy, dist, z = xy[keep], dist[keep], a[keep, 2]
    if len(z) < 32:
        return None
    sector = ((np.arctan2(xy[:, 1], xy[:, 0])+math.pi)*(16/(2*math.pi))).astype(int) % 16
    edges, heights = [], []
    for k in range(16):
        ix = np.flatnonzero(sector == k)
        if len(ix) >= 3:
            j = ix[np.argsort(dist[ix])[int(.7*(len(ix)-1))]]
            edges.append(xy[j]); heights.append(np.percentile(z[ix], 80))
    if len(edges) < 8:
        return None
    b = np.array(edges); d = np.linalg.norm(b, axis=1)
    m = np.column_stack((b/np.maximum(d[:, None], 1.e-6), np.ones(len(b))))
    v = np.linalg.lstsq(m, d-radius, rcond=None)[0]
    if np.linalg.norm(v[:2]) > .018 or abs(v[2]) > tolerance or np.median(np.abs(m @ v-(d-radius))) > .005:
        return None
    return np.r_[c[:2]+v[:2], np.median(heights)], float(radius+v[2]), len(edges)


def _objects(obs):
    out = []
    for item in obs['instances']:
        a = _cloud(item)
        c = np.asarray(item['p'], dtype=float).reshape(3)
        if not np.isfinite(c).all():
            continue
        r = item.get('radius')
        if r is None or not np.isfinite(float(r)):
            r = np.percentile(np.linalg.norm(a[:, :2]-c[:2], axis=1), 90) if len(a) else .071
        r = float(np.clip(r, .055, .091))
        lip = _ring(a, c, r, band=.005)
        if lip is not None:
            c, r, _ = lip
        out.append((c, r))
    return out


def _quaternion(m):
    a,b,c = m[0]; d,e,f = m[1]; g,h,i = m[2]
    s = np.array([1+a+e+i, 1+a-e-i, 1-a+e-i, 1-a-e+i]); j = int(np.argmax(s))
    t = math.sqrt(max(1.e-12, s[j]))*2
    if j == 0: q = [t/4, (h-f)/t, (c-g)/t, (d-b)/t]
    elif j == 1: q = [(h-f)/t, t/4, (b+d)/t, (c+g)/t]
    elif j == 2: q = [(c-g)/t, (b+d)/t, t/4, (f+h)/t]
    else: q = [(d-b)/t, (c+g)/t, (f+h)/t, t/4]
    q = np.array(q); q /= np.linalg.norm(q)
    return (q if q[0] >= 0 else -q).tolist()


def _pose(c, r, side, ang, tilt, flip, deep):
    ang, tilt = math.radians(ang), math.radians(tilt)
    u = np.array([side*math.cos(ang), -math.sin(ang), 0.])
    st, ct = math.sin(tilt), math.cos(tilt)
    x = -st*u-ct*UP; y = (-side*flip)*(ct*u-st*UP)
    q = _quaternion(np.column_stack((x, y, np.cross(x,y))))
    tcp = c+u*(r-(.010 if deep else .0065))-UP*(.022 if deep else .016)
    return tcp-.145*x, q


def _angles(c, side):
    if c[1] > -.10 or side*c[0] < -.035:
        return (52, 82, 26, 0, 110, -27, 145, -62, 180)
    return (24, 0, 52, -28, 84, -65, 115, 160)


def _route(robot, arm, p, q, start=None):
    if start is None: v = robot.check_ik(arm, p, q, details=True)
    else: v = robot.check_ik(arm, p, q, start=start, details=True)
    return v['end'] if v['ok'] else None


def _planner(robot, variant=0):
    pc, tc = {}, {}
    def plan(source, dest, retry=False):
        c,r = source
        key = tuple(np.round(np.r_[c,r,dest],4))+(bool(retry),)
        if key in tc: return tc[key]
        sides = sorted((-1,1), key=lambda s: max(-s*c[0], -s*dest[0])-.12*s*(c[0]+dest[0]))
        for side in sides:
            if min(side*c[0],side*dest[0]) < -.245: continue
            arm = 'right' if side==1 else 'left'
            tilts = ((18,1),(5,1),(31,1),(18,-1),(31,-1))
            if variant >= 2: tilts = ((18,1),(31,1),(5,1),(18,-1),(31,-1))
            for tilt,flip in tilts:
                pk = tuple(np.round(np.r_[c,r],4))+(side,tilt,flip,bool(retry))
                if pk not in pc:
                    pick = None; angles = _angles(c,side)
                    if variant >= 2: angles = angles[1:3]+angles[:1]+angles[3:]
                    for ang in angles:
                        w,q = _pose(c,r,side,ang,tilt,flip,retry)
                        for lift in (.082,.064):
                            hi = w+lift*UP
                            j = _route(robot,arm,hi,q)
                            if j is None: continue
                            k = _route(robot,arm,w,q,j)
                            if k is None: continue
                            l = _route(robot,arm,hi,q,k)
                            if l is not None:
                                pick = (w,q,hi,l,ang); break
                        if pick is not None: break
                    pc[pk] = pick
                pick = pc[pk]
                if pick is None: continue
                w,q,hi,l,srcang = pick
                angles = _angles(dest,side)
                if variant: angles = (srcang,)+tuple(a for a in angles if a!=srcang)
                for ang in angles:
                    v,t = _pose(dest,r,side,ang,tilt,flip,retry)
                    for clearance in (.037,.023):
                        hover = v+clearance*UP
                        j = _route(robot,arm,hover,t,l)
                        if j is not None and _route(robot,arm,v,t,j) is not None:
                            tc[key] = (arm,w,q,hi,v,t,hover)
                            return tc[key]
        tc[key] = None
        return None
    return plan


def _layout(robot, objs):
    plan = _planner(robot); n = range(3)
    middle = sorted(n, key=lambda i: objs[i][0][0])[1]
    def build(b,base,reloc):
        ids = [i for i in n if i!=b]
        ids.sort(key=lambda i: -np.linalg.norm(objs[i][0][:2]-base[:2]))
        for i,j in (ids,ids[::-1]):
            d1 = base+.040*UP; d2 = base+.058*UP
            p = plan(objs[i],d1)
            if p is None: continue
            q = plan(objs[j],d2)
            if q is not None: return reloc+[(i,d1,p),(j,d2,q)]
        return None
    for b in [middle]+sorted((i for i in n if i!=middle), key=lambda i: abs(objs[i][0][0])):
        if b!=middle and abs(objs[b][0][0])>.205: continue
        instructions = build(b,objs[b][0],[])
        if instructions is not None: return b,objs[b][0].copy(),instructions
    b = middle; c,r = objs[b]
    for x,y in ((0.,-.18),(0.,-.24),(-.055,-.17),(.055,-.17),(0.,-.115)):
        base = np.array([x,y,c[2]])
        if min(np.linalg.norm(base[:2]-objs[i][0][:2])-objs[i][1]-r for i in n if i!=b) < .017: continue
        if np.linalg.norm(base[:2]-c[:2]) < .03: continue
        drop = base+.007*UP; route = plan(objs[b],drop)
        if route is not None:
            instructions = build(b,base,[(b,drop,route)])
            if instructions is not None: return b,base,instructions
    return None


def _execute(robot, cmd, src, dest):
    arm,w,q,hi,v,t,hover = cmd; c,r = src
    if robot.opening(arm)<.9: robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q):
        robot.retreat_home(arm); return 'approach_failed'
    if not robot.move('contact',arm,w,q,slow=True):
        robot.retreat_home(arm); return 'contact_failed'
    robot.gripper(arm,0); robot.steady_close(arm)
    def restore():
        if robot.move('recover_source',arm,hi,q) and robot.move('return_to_source',arm,w,q,slow=True):
            robot.gripper(arm,1); robot.move('source_clear',arm,hi,q)
            return robot.retreat_home(arm)
        return False
    if not robot.move('lift',arm,hi,q,slow=True):
        restore(); return 'lift_failed'
    a = _points(robot.observe_3d(reobserve=True))
    old = _ring(a,c,r); lifted = _ring(a,c+hi-w,r,band=.008)
    if old is not None and old[2]>=11 and lifted is None:
        return 'miss' if restore() else 'source_return_failed'
    if not robot.move('stack_hover',arm,hover,t,slow=True):
        restore(); return 'hover_failed'
    expected = dest+hover-v
    a = _points(robot.observe_3d(reobserve=True))
    ring = _ring(a,expected,r,band=.008); release = v.copy()
    if ring is not None and ring[2]>=9:
        corr = np.clip(expected-ring[0],[-.012,-.012,-.004],[.012,.012,.006])
        if robot.check_ik(arm,v+corr,t): release = v+corr
    if not robot.move('stack_release_position',arm,release,t,slow=True):
        restore(); return 'delivery_failed'
    robot.gripper(arm,1); robot.step_joint_delta(arm,[0.]*6)
    robot.move('stack_clear',arm,hover,t)
    return 'placed' if robot.retreat_home(arm) else 'retreat_failed'


def _top(a, base, r):
    for dz in (.050,.043,.036,.029,.022,.015,.008):
        ring = _ring(a,base+dz*UP,r,band=.0045)
        if ring is not None and ring[2]>=9 and abs(ring[1]-r)<.008: return ring[0]
    return None


def _local_lip(a, xy, z, r):
    # Use only this instance and height slice. Mid-spans provide a second
    # center seed when an off-axis depth fragment biases the instance pose.
    slab = a[np.abs(a[:,2]-z)<.0048]
    if len(slab)<40: return None
    slab = slab[np.linalg.norm(slab[:,:2]-xy,axis=1)<r+.047]
    if len(slab)<40: return None
    mid = np.mean(np.percentile(slab[:,:2],[4,96],axis=0),axis=0)
    best = None; score = -1.e6
    for seed in (xy,mid):
        fit = _ring(slab,np.r_[seed,z],r,band=.0049)
        if fit is None: continue
        c,rad,n = fit
        if n<10 or abs(rad-r)>.011 or np.linalg.norm(c[:2]-xy)>.045: continue
        s = n-180*abs(rad-r)
        if s>score: best,score = fit,s
    return best


def _survey(obs, base, r, floor_z):
    # A floor-level ring at a distinct XY, not the number of segments, is
    # the reason to pick again. Search downwards to use the outermost lip.
    found = []
    for item in obs['instances']:
        a = _cloud(item); xy = np.asarray(item['p'],dtype=float).reshape(3)[:2]
        if len(a)<48 or not np.isfinite(xy).all(): continue
        fit = None
        for dz in (.073,.066,.059,.052,.045,.038,.031,.024,.017,.010,.003,-.004,-.011,-.018):
            fit = _local_lip(a,xy,floor_z+dz,r)
            if fit is not None: break
        if fit is not None: found.append(fit)
    if len(found)<2: return None
    # Prefer the receiving site and, among close fits, its elevated rim.
    near = [f for f in found if np.linalg.norm(f[0][:2]-base[:2])<.105]
    if not near: return None
    target = max(near,key=lambda f: f[0][2]-.25*np.linalg.norm(f[0][:2]-base[:2]))
    loose = [f for f in found if abs(f[0][2]-floor_z)<.020 and np.linalg.norm(f[0][:2]-target[0][:2])>1.45*r]
    if not loose: return None
    loose.sort(key=lambda f: (-f[2], np.linalg.norm(f[0][:2]-target[0][:2])))
    return target,loose


def _finish(robot, obs, base, r, floor_z):
    # Both arms are parked by _execute. Do not disturb a single tower to
    # investigate weak or missing depth returns. Reconfirm loose rims after
    # a short settle before committing to a new grasp.
    for attempt in range(3):
        if robot.remaining_steps()<160: return 'sequence_ended' 
        survey = _survey(obs,base,r,floor_z)
        if survey is None: return 'stack_sequence_complete'
        for k in range(3): robot.step_joint_delta('right',[0.]*6)
        obs = robot.observe_3d(reobserve=True)
        confirmed = _survey(obs,base,r,floor_z)
        if confirmed is None: return 'stack_sequence_complete'
        target,loose = confirmed
        if np.linalg.norm(target[0][:2]-survey[0][0][:2])>.030: return 'unstable_receiving_rim'
        goal = target[0]+.040*UP
        plan = _planner(robot,variant=1+attempt); cmd = None
        for f in loose:
            if min(np.linalg.norm(f[0][:2]-h[0][:2]) for h in survey[1])>.026: continue
            src = f[:2]
            for deep in ((True,False) if attempt!=1 else (False,True)):
                cmd = plan(src,goal,retry=deep)
                if cmd is not None: break
            if cmd is not None: break
        if cmd is None: return 'no_confirmed_recovery_route'
        status = _execute(robot,cmd,src,goal)
        if status not in ('placed','miss'): return status
        base = np.r_[target[0][:2],floor_z]
        obs = robot.observe_3d(reobserve=True)
    return 'stack_sequence_complete' if _survey(obs,base,r,floor_z) is None else 'loose_rim_remaining'


def policy(robot,memory):
    obs = robot.observe_3d(); objs = _objects(obs)
    if len(objs)!=3: objs = _objects(robot.observe_3d(reobserve=True))
    if len(objs)!=3: return 'three_rims_not_resolved'
    layout = _layout(robot,objs)
    if layout is None: return 'no_connected_stack_route'
    b,base,ops = layout
    floor_z = float(np.median([o[0][2] for o in objs]))
    radius = float(np.median([o[1] for o in objs]))
    for arm in ('left','right'):
        if robot.opening(arm)<.9: robot.gripper(arm,1)
    top = None; fresh = None; count = 0
    for i,goal,cmd in ops:
        if robot.remaining_steps()<115: return 'terminal_action_reserve'
        src = objs[i]; dest = goal.copy()
        if fresh is not None:
            seen = _ring(fresh,src[0],src[1],band=.006)
            if seen is not None: src = seen[:2]
        if i!=b:
            if top is not None: dest = top+.040*UP
            elif count==0: dest = base+.040*UP
        if np.linalg.norm(src[0]-objs[i][0])>.003 or np.linalg.norm(dest-goal)>.003 or abs(src[1]-objs[i][1])>.003:
            p = _planner(robot)(src,dest)
            if p is not None: cmd = p
            else: src=objs[i]; dest=goal.copy()
        status = _execute(robot,cmd,src,dest)
        if status=='miss' and robot.remaining_steps()>165:
            p = _planner(robot,variant=1)(src,dest,retry=True)
            if p is not None: status = _execute(robot,p,src,dest)
        if status!='placed': return status
        obs = robot.observe_3d(reobserve=True); fresh = _points(obs)
        if i==b:
            ring = _ring(fresh,base,objs[b][1],band=.007)
            if ring is not None: base = ring[0]
        else:
            count += 1; top = _top(fresh,base,src[1])
            if top is None and count==1:
                low = _ring(fresh,base,objs[b][1],band=.005)
                if low is not None and low[2]>=11: top = low[0]
    return _finish(robot,obs,base,radius,floor_z)
