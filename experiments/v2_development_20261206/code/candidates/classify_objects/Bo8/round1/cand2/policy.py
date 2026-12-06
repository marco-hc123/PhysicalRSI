import math
import numpy as np
from collections import defaultdict


ARMS = ('left', 'right')
Q = {'left': np.array([.613, -.3593, .6163, .3392]), 'right': np.array([.3814, -.6197, .3785, .572])}


def unit(q):
    q = np.asarray(q, dtype=float)
    return q / max(np.linalg.norm(q), 1e-12)


def matrix(q):
    w, x, y, z = unit(q)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)], [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)], [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def yaw(q, a):
    c, s = math.cos(a/2), math.sin(a/2)
    w, x, y, z = unit(q)
    v = np.array([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])
    return v if v[0] >= 0 else -v


def xy(o):
    return np.asarray(o['p'][:2], dtype=float)


def cloud(o):
    a = np.asarray(o['cloud'], dtype=float).reshape(-1, 3)
    return a[np.all(np.isfinite(a), axis=1)]


def basket_info(o):
    r = matrix(o['p'][3:7])
    a = math.atan2(r[1,0], r[0,0]); c, s = math.cos(a), math.sin(a)
    f = np.array([[c, -s], [s, c]])
    d = np.asarray(o.get('d', []), dtype=float).ravel()[:2]
    if d.size != 2 or not np.all(d > .025):
        pts = cloud(o)
        d = np.diff(np.percentile((pts[:,:2]-xy(o)) @ f, [1,99], axis=0), axis=0)[0] if len(pts) >= 6 else np.array([.21,.16])
    return {'xy':xy(o), 'f':f, 'half':d/2}


def inside(o, b):
    return bool(np.all(np.abs((xy(o)-b['xy']) @ b['f']) < b['half']-.012))


def refresh(instances, bins):
    seen = [basket_info(o) for o in instances if o['category']=='basket']
    seen.sort(key=lambda b:tuple(b['xy']))
    pairs = sorted((float(np.linalg.norm(b['xy']-r['xy'])), i,j) for i,b in enumerate(seen) for j,r in enumerate(bins))
    used, updated = set(), set()
    for dist,i,j in pairs:
        if dist > .095: break
        if i not in used and j not in updated:
            bins[j] = seen[i]; used.add(i); updated.add(j)
    for i,b in enumerate(seen):
        if i not in used:
            updated.add(len(bins)); bins.append(b)
    return updated


def travel(o, b):
    a, t = xy(o), b['xy']
    cross = min(abs(a[0]),abs(t[0])) if a[0]*t[0] < 0 else 0.
    return float(np.linalg.norm(a-t) + 1.5*cross)


def assign(items, bins, mapping):
    free = sorted(set(range(len(bins)))-set(mapping.values()))
    groups = defaultdict(list)
    for o in items:
        if o['category'] not in mapping: groups[o['category']].append(o)
    if not free or not groups: return
    cats = sorted(groups, key=lambda k:(not any(inside(o,bins[j]) for o in groups[k] for j in free), -len(groups[k]), k))[:len(free)]
    states = {(): (0., ())}
    for k in cats:
        costs = {j:sum(0. if inside(o,bins[j]) else 2.+travel(o,bins[j]) for o in groups[k]) for j in free}
        nxt = {}
        for used,(v,seq) in states.items():
            for j in free:
                if j in used: continue
                key = tuple(sorted(used+(j,))); opt = (v+costs[j], seq+(j,))
                if key not in nxt or opt<nxt[key]: nxt[key]=opt
        states = dict(sorted(nxt.items(), key=lambda e:e[1])[:128])
    _, seq = min(states.values()); mapping.update(zip(cats,seq))


def grasp_target(pts, n):
    x = pts[:,:2]; m = x.mean(axis=0)
    vals, basis = np.linalg.eigh((x-m).T @ (x-m)/max(1,len(x)))
    uv = (x-m) @ basis
    lo, hi = np.percentile(uv[:,1], [2,98]); mid = .5*(lo+hi)
    if n >= 2:
        mid += float(np.clip(np.median(uv[:,1])-mid, -.013, .013))
    sel = np.abs(uv[:,1]-mid) <= .015
    if sel.sum() >= min(30,max(3,len(x)//4)):
        center = m+basis[:,1]*mid+basis[:,0]*np.median(uv[sel,0])
    else:
        center = np.percentile(x,[2,98],axis=0).mean(axis=0)
    dist = np.linalg.norm(x-center,axis=1)
    near = pts[dist<=.015]; near = pts[dist<=.025] if len(near)<15 else near
    if len(near)>=15:
        top = float(np.percentile(near[:,2],90)); h = max(0.,top-.765)
        if h<.025: z = float(np.clip(.765+.50*h,.777,max(.777,top-.006)))
        else: z = float(np.clip(.765+.55*h,.783,max(.783,top-.008)))
    else: z = float(np.clip(np.median(pts[:,2])-.025,.785,.835))
    if n: z=max(.776,z-.004)
    return np.r_[center,z], basis[:,0], vals[1]/max(1e-9,vals[0])


def releases(arm, b, pts, tcp, contents):
    sign = -1 if arm=='left' else 1
    middle = abs(b['xy'][0])<.1
    first = [sign*.065,-.035] if middle else [-.015,-.015]
    raw = [first,[first[0],first[1]-.02],[0,0],[sign*.032,-.012],[-sign*.038,.006],[0,.023],[sign*.047,.014]]
    # Clamp the estimated carried-object center, rather than the wrist, to the usable bin area.
    rad = float(np.percentile(np.linalg.norm(pts[:,:2]-tcp[:2],axis=1),85))
    lim = np.maximum(0., b['half']-np.clip(rad+.009,.023,.052))
    axis = matrix(Q[arm])[:,0]
    options = []; used = set()
    for i,off in enumerate(raw):
        local = (np.asarray(off)+axis[:2]*.145) @ b['f']
        p = b['xy'] + b['f'] @ np.clip(local,-lim,lim)
        k = tuple(np.round(p,3))
        if k in used: continue
        used.add(k)
        clearance = min([np.linalg.norm(p-other) for other in contents] or [.10])
        penalty = 2.*max(0.,min(.092,2*rad+.018)-clearance)
        z = (.99 if middle else 1.) + (.012 if contents else 0.)
        options.append((penalty+.002*i, np.r_[p-axis[:2]*.145, z]))
    options.sort(key=lambda pair:pair[0])
    dests = [v for _,v in options]
    return dests+[d+np.array([0,0,.018]) for d in dests[:2]]


def feasible(robot,arm,p,q):
    return robot.check_ik(arm,p.tolist(),q.tolist(),kinematic=True,details=True)['ok']


def pickup_options(robot,arm,tcp,minor,ratio,n):
    base = matrix(Q[arm]); aligned = ratio>=1.4
    delta = math.atan2(minor[1],minor[0])-math.atan2(base[1,1],base[0,1])
    delta = (delta+math.pi/2)%math.pi-math.pi/2
    angles = [delta,delta+math.pi,0.] if aligned else [0., .35 if n%2 else -.35]
    if aligned and n>=1: angles.append(delta*.6)
    opts = []; seen=set()
    for i,a in enumerate(angles):
        key = round(math.sin(a),3),round(math.cos(a),3)
        if key in seen: continue
        seen.add(key); q = yaw(Q[arm],a); w = tcp-matrix(q)[:,0]*.145
        high = w.copy(); high[2]=max(1.02,w[2]+.08)
        test = robot.check_ik(arm,w.tolist(),q.tolist(),details=True,kinematic=True)
        if not test['ok']: continue
        if not feasible(robot,arm,high,q): continue
        rank = (int(i>=2) if aligned else int(i>0),test['joint_cost'])
        opts.append((rank,w,high,q.tolist()))
    opts.sort(key=lambda e:e[0]); return opts


def move(robot,phase,arm,p,q,slow=False):
    return robot.move(phase,arm,np.asarray(p,dtype=float).tolist(),list(q),slow=slow)


def recover(robot,arm,high,w,q):
    if robot.opening(arm)<.82:
        if not move(robot,'recover_above_source',arm,high,q):
            if not move(robot,'recover_above_source',arm,w+np.array([0,0,.03]),q): return False
        robot.gripper(arm,1)
    robot.retreat_home(arm); return True


def execute(robot,o,b,items,n):
    pts=cloud(o)
    if len(pts)<2: return 'miss'
    tcp, minor, ratio = grasp_target(pts,n)
    contents=[xy(k) for k in items if inside(k,b)]
    pref = 'left' if tcp[0]+b['xy'][0]<0 else 'right'
    order = [pref, 'right' if pref=='left' else 'left']
    plans = []
    for arm in order:
        dests = releases(arm,b,pts,tcp,contents)
        dq = unit(Q[arm]); ok=[]; rest=[]
        for d in dests:
            if feasible(robot,arm,d,dq): ok.append(d)
            else: rest.append(d)
        plans.append((not bool(ok),arm,ok+rest,dq.tolist()))
    plans.sort(key=lambda t:t[0])
    for _,arm,dests,dq in plans:
        opts=pickup_options(robot,arm,tcp,minor,ratio,n)
        for _,w,high,q in opts:
            if not move(robot,'approach',arm,high,q): continue
            robot.gripper(arm,1)
            if not move(robot,'contact',arm,w,q):
                robot.retreat_home(arm); continue
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8); robot.steady_close(arm)
            if move(robot,'lift',arm,w+np.array([0,0,.03]),q,True) and move(robot,'lift',arm,high,q):
                if robot.opening(arm)<.012:
                    robot.gripper(arm,1); robot.retreat_home(arm); return 'miss'
                for d in dests:
                    if move(robot,'transport',arm,d,dq):
                        robot.gripper(arm,1); robot.retreat_home(arm); return 'released'
            return 'miss' if recover(robot,arm,high,w,q) else 'blocked'
    return 'miss'


def policy(robot,memory):
    bins=[]; mapping={}; history=[]; idle=0
    initial_steps=robot.remaining_steps()
    for t in range(32):
        if robot.remaining_steps()<25 or initial_steps-robot.remaining_steps()>1075: break
        obs=robot.observe_3d(reobserve=bool(t)); objs=obs['instances']
        current=refresh(objs,bins)
        items=[o for o in objs if o['category']!='basket']
        assign(items,bins,mapping)
        todo=[]
        for o in items:
            k=o['category']
            if k not in mapping: continue
            j=mapping[k]; b=bins[j]
            if inside(o,b): continue
            p=xy(o)
            past=[r for r in history if r[0]==k and np.linalg.norm(r[1]-p)<.030]
            n=len(past)
            if n>=3: continue
            score=travel(o,b)+.38*n+(.18 if j not in current else 0.)
            if n and t-past[-1][2]<=1: score+=.18
            todo.append((score,o,b,n))
        if not todo:
            idle+=1
            if idle>=2: break
            continue
        idle=0; _,o,b,n=min(todo,key=lambda e:e[0])
        history.append((o['category'],xy(o).copy(),t))
        if execute(robot,o,b,items,n)=='blocked': return 'recovery_stopped'
    state=robot.observe_3d()['state']
    for arm in ARMS:
        if robot.opening(arm)<.82: robot.gripper(arm,1)
        if np.max(np.abs(np.asarray(state[arm+'_arm_joint_state'])-np.asarray(state['initial'][arm])))>.08:
            robot.retreat_home(arm)
    return 'program_complete'
