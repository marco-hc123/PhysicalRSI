import math
import numpy as np


Z = np.array([0., 0., 1.])


def _cloud(item):
    a = np.asarray(item['cloud'], dtype=float).reshape(-1, 3)
    return a[np.isfinite(a).all(axis=1)]


def _points(obs):
    parts = [_cloud(v) for v in obs['instances']]
    return np.concatenate(parts) if parts else np.empty((0, 3))


def _ring(a, c, radius, band=.004, tolerance=.014):
    a = a[np.abs(a[:, 2]-c[2]) < band]
    if len(a) < 32: return None
    xy = a[:, :2]-c[:2]
    d = np.linalg.norm(xy, axis=1)
    keep = np.abs(d-radius) < tolerance
    xy, d, z = xy[keep], d[keep], a[keep, 2]
    if len(z) < 32: return None
    sectors = ((np.arctan2(xy[:, 1], xy[:, 0])+math.pi)*(16/(2*math.pi))).astype(int)%16
    edge, h = [], []
    for k in range(16):
        ix = np.flatnonzero(sectors == k)
        if len(ix) >= 3:
            j = ix[np.argsort(d[ix])[int(.7*(len(ix)-1))]]
            edge.append(xy[j]); h.append(np.percentile(z[ix], 80))
    if len(edge) < 8: return None
    b = np.array(edge); d = np.linalg.norm(b, axis=1)
    m = np.column_stack((b/np.maximum(d[:, None], 1e-6), np.ones(len(b))))
    v = np.linalg.lstsq(m, d-radius, rcond=None)[0]
    if np.linalg.norm(v[:2]) > .018 or abs(v[2]) > tolerance or np.median(np.abs(m@v-(d-radius))) > .005: return None
    return np.r_[c[:2]+v[:2], np.median(h)], float(radius+v[2]), len(b)


def _object(item):
    a = _cloud(item)
    c = np.asarray(item['p'], dtype=float).reshape(3)
    r = item.get('radius')
    if r is None or not np.isfinite(r):
        r = np.percentile(np.linalg.norm(a[:, :2]-c[:2], axis=1), 90) if len(a) else .071
    r = float(np.clip(r, .055, .091))
    lip = _ring(a, c, r, band=.005)
    return lip[:2] if lip is not None else (c.copy(), r)


def _quat(m):
    a,b,c = m[0]; d,e,f = m[1]; g,h,i = m[2]
    v = [1+a+e+i, 1+a-e-i, 1-a+e-i, 1-a-e+i]
    j = int(np.argmax(v)); t = 2*math.sqrt(max(1e-12,v[j]))
    if j==0: q = [t/4,(h-f)/t,(c-g)/t,(d-b)/t]
    elif j==1: q = [(h-f)/t,t/4,(b+d)/t,(c+g)/t]
    elif j==2: q = [(c-g)/t,(b+d)/t,t/4,(f+h)/t]
    else: q = [(d-b)/t,(c+g)/t,(f+h)/t,t/4]
    q = np.array(q)/np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def _pose(c, r, side, angle, tilt, flip, attempt):
    angle, tilt = math.radians(angle), math.radians(tilt)
    u = np.array([side*math.cos(angle),-math.sin(angle),0.])
    st,ct = math.sin(tilt),math.cos(tilt)
    x = -st*u-ct*Z; y = (-side*flip)*(ct*u-st*Z)
    q = _quat(np.column_stack((x,y,np.cross(x,y))))
    inset, depth = ((.0065,.016),(.010,.022),(.009,.019))[min(attempt,2)]
    return c+(r-inset)*u-depth*Z-.145*x, q


def _angles(c, side, attempt):
    if c[1]>-.10 or side*c[0]<-.035:
        a = (52,82,26,0,110,-27,145,-62,180)
    else:
        a = (24,0,52,-28,84,-65,115,160)
    if attempt==1: return (a[2],a[1])+a
    if attempt>=2: return (a[1],a[3])+a
    return a


def _route(robot,arm,p,q,start=None):
    if start is None: res = robot.check_ik(arm,p,q,details=True)
    else: res = robot.check_ik(arm,p,q,start=start,details=True)
    return res['end'] if res['ok'] else None


def _planner(robot):
    pc = {}; tc = {}
    def plan(src, dest, attempt=0):
        c,r = src
        key = tuple(np.round(np.r_[c,r,dest],4))+(attempt,)
        if key in tc: return tc[key]
        sides = sorted((-1,1),key=lambda s: max(-s*c[0],-s*dest[0])-.12*s*(c[0]+dest[0])-(.32*s*c[0] if attempt else 0.))
        pitches = ((18,1),(5,1),(31,1),(18,-1),(31,-1))
        if attempt: pitches = ((28,1),(18,1),(8,1),(28,-1),(18,-1))
        for side in sides:
            if min(side*c[0],side*dest[0]) < -.245: continue
            arm = 'right' if side==1 else 'left'
            for tilt,flip in pitches:
                pk = tuple(np.round(np.r_[c,r],4))+(side,tilt,flip,attempt)
                if pk not in pc:
                    pick = None
                    for a in _angles(c,side,attempt):
                        w,q = _pose(c,r,side,a,tilt,flip,attempt)
                        for dz in (.082,.064):
                            hi = w+dz*Z
                            j = _route(robot,arm,hi,q)
                            if j is None: continue
                            k = _route(robot,arm,w,q,j)
                            if k is None: continue
                            l = _route(robot,arm,hi,q,k)
                            if l is not None:
                                pick = (w,q,hi,l); break
                        if pick is not None: break
                    pc[pk] = pick
                if pc[pk] is None: continue
                w,q,hi,l = pc[pk]
                for a in _angles(dest,side,0):
                    v,t = _pose(dest,r,side,a,tilt,flip,attempt)
                    for dz in (.037,.023):
                        hover = v+dz*Z
                        j = _route(robot,arm,hover,t,l)
                        if j is not None and _route(robot,arm,v,t,j) is not None:
                            tc[key] = (arm,w,q,hi,v,t,hover)
                            return tc[key]
        tc[key] = None
        return None
    return plan


def _layout(robot, objs):
    plan = _planner(robot); ids = range(3)
    mid = sorted(ids,key=lambda i: objs[i][0][0])[1]
    def build(b,base,reloc):
        other = sorted((i for i in ids if i!=b),key=lambda i: -np.linalg.norm(objs[i][0][:2]-base[:2]))
        for i,j in (other,other[::-1]):
            d = base+.040*Z; e = base+.058*Z
            p = plan(objs[i],d)
            if p is None: continue
            q = plan(objs[j],e)
            if q is not None: return b,base.copy(),reloc+[(i,d,p),(j,e,q)]
        return None
    for b in [mid]+sorted((i for i in ids if i!=mid),key=lambda i: abs(objs[i][0][0])):
        if b!=mid and abs(objs[b][0][0])>.205: continue
        layout = build(b,objs[b][0],[])
        if layout is not None: return layout
    c,r = objs[mid]
    for x,y in ((0.,-.18),(0.,-.24),(-.055,-.17),(.055,-.17),(0.,-.115)):
        base = np.array([x,y,c[2]])
        if np.linalg.norm(base[:2]-c[:2])<.03: continue
        if min(np.linalg.norm(base[:2]-objs[i][0][:2])-objs[i][1]-r for i in ids if i!=mid)<.017: continue
        drop = base+.007*Z; p = plan(objs[mid],drop)
        if p is not None:
            layout = build(mid,base,[(mid,drop,p)])
            if layout is not None: return layout
    return None


def _execute(robot,cmd,src,dest):
    arm,w,q,hi,v,t,hover = cmd; c,r = src
    if robot.opening(arm)<.9: robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q):
        robot.retreat_home(arm); return 'approach_failed'
    if not robot.move('contact',arm,w,q,slow=True):
        robot.retreat_home(arm); return 'contact_failed'
    robot.gripper(arm,0); robot.steady_close(arm)
    def restore():
        if robot.move('recover_source',arm,hi,q) and robot.move('return_to_source',arm,w,q,slow=True):
            robot.gripper(arm,1)
            robot.move('source_clear',arm,hi,q)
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
    lip = _ring(a,expected,r,band=.008)
    release = v.copy()
    if lip is not None and lip[2]>=9:
        corr = np.clip(expected-lip[0],[-.012,-.012,-.004],[.012,.012,.006])
        if robot.check_ik(arm,v+corr,t): release = v+corr
    if not robot.move('stack_release_position',arm,release,t,slow=True):
        restore(); return 'delivery_failed'
    robot.gripper(arm,1); robot.step_joint_delta(arm,[0.]*6)
    robot.move('stack_clear',arm,hover,t)
    return 'placed' if robot.retreat_home(arm) else 'retreat_failed'


def _top(a, base, r):
    for dz in (.050,.043,.036,.029,.022,.015,.008):
        ring = _ring(a,base+dz*Z,r,band=.0045)
        if ring is not None and ring[2]>=9 and abs(ring[1]-r)<.008: return ring[0]
    return None


def _loose(obs,base,r):
    # Only regrasp a separate bowl on the table. A second lip in the
    # receiving cluster is not a loose bowl. All tests are made at home.
    near = False; found = []
    for item in obs['instances']:
        c,rr = _object(item); a = _cloud(item)
        dist = np.linalg.norm(c[:2]-base[:2])
        if dist < .85*r:
            near = True; continue
        if dist < 1.55*r or len(a)<80: continue
        # Start the elevation search at the calibrated height of an upright
        # bowl on the table, not at the highest point in a noisy instance.
        c = c.copy(); c[2] = base[2]
        ok = False
        for dz in (.015,.009,.003,-.003,-.009,-.015):
            lip = _ring(a,c+dz*Z,r,band=.0045)
            if lip is not None and lip[2]>=10 and abs(lip[1]-r)<.009:
                found.append(lip[:2]); ok=True; break
        if ok: continue
        # Compact, table-height silhouettes can survive occlusion of part
        # of the lip. Do not use this fallback on tall or merged clusters.
        lo,hi = np.percentile(a,[.5,99.5],axis=0); span = hi-lo
        if (.037<span[2]<.072 and abs(hi[2]-base[2])<.018 and
                np.all(span[:2]>1.60*r) and np.all(span[:2]<2.22*r)):
            ctr = np.r_[.5*(lo[:2]+hi[:2]),hi[2]]
            if np.linalg.norm(ctr[:2]-c[:2])<.020:
                found.append((ctr,float(np.clip(.25*sum(span[:2]),r-.005,r+.005))))
    return found if near else []


def policy(robot,memory):
    obs = robot.observe_3d()
    if len(obs['instances'])!=3: obs = robot.observe_3d(reobserve=True)
    if len(obs['instances'])!=3: return 'three_rims_not_resolved'
    objs = [_object(item) for item in obs['instances']]
    layout = _layout(robot,objs)
    if layout is None: return 'no_connected_stack_route'
    b,base,ops = layout
    fresh = None; top = None; count = 0; used = set()
    for i,goal,cmd in ops:
        if robot.remaining_steps()<120: return 'terminal_action_reserve'
        src = objs[i]; dest = goal.copy()
        if fresh is not None:
            seen = _ring(fresh,src[0],src[1],band=.006)
            if seen is not None: src = seen[:2]
        if i!=b:
            if top is not None: dest = top+.040*Z
            elif count==0: dest = base+.040*Z
        if np.linalg.norm(src[0]-objs[i][0])>.003 or np.linalg.norm(dest-goal)>.003 or abs(src[1]-objs[i][1])>.003:
            p = _planner(robot)(src,dest)
            if p is not None: cmd = p
            else: src=objs[i]; dest=goal.copy()
        used.add(cmd[0]); status = _execute(robot,cmd,src,dest)
        if status in ('miss','approach_failed','contact_failed') and robot.remaining_steps()>165:
            cmd = _planner(robot)(src,dest,1)
            if cmd is not None:
                used.add(cmd[0]); status = _execute(robot,cmd,src,dest)
        if status!='placed': return status
        obs = robot.observe_3d(reobserve=True); fresh = _points(obs)
        if i==b:
            lip = _ring(fresh,base,objs[b][1],band=.007)
            if lip is not None: base = lip[0]
        else:
            count += 1; top = _top(fresh,base,src[1])
    # Nominal motion is done. If a bowl slipped during transit it may
    # no longer be at its source. Use its observed center, never replay a
    # pick at an empty original location. Cap repetitions and action cost.
    history = []; r = float(np.median([o[1] for o in objs]))
    for k in range(3):
        loose = _loose(obs,base,r)
        if not loose: break
        if robot.remaining_steps()<155: return 'recovery_action_reserve'
        def repeats(src):
            return sum(np.linalg.norm(src[0][:2]-v)<.075 for v in history)
        loose.sort(key=lambda src: (repeats(src),-np.linalg.norm(src[0][:2]-base[:2])))
        src = loose[0]; attempt = min(2,1+repeats(src))
        top = _top(_points(obs),base,r)
        if top is None: top = base+(.019 if len(loose)==1 else 0.)*Z
        dest = top+.040*Z
        cmd = _planner(robot)(src,dest,attempt)
        if cmd is None: return 'loose_bowl_route_unavailable'
        used.add(cmd[0]); status = _execute(robot,cmd,src,dest)
        if status not in ('placed','miss'): return status
        history.append(src[0][:2].copy()); obs = robot.observe_3d(reobserve=True)
    # Every used arm has already opened and returned on its release path.
    for arm in ('left','right'):
        if arm not in used and robot.remaining_steps()>25:
            if robot.opening(arm)<.9: robot.gripper(arm,1)
            if not robot.retreat_home(arm): return 'retreat_failed'
    return 'separate_bowl_remaining' if _loose(obs,base,r) else 'stack_sequence_complete'
