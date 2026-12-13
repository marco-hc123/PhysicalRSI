import math
import numpy as np


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / max(1.e-12, float(np.linalg.norm(v)))


def words(text):
    return set(''.join(c if c.isalnum() else ' ' for c in str(text).lower()).split())


def target(obs, lex):
    want = lex - words('pick up the a an by lift cm 10 object')
    def score(obj):
        return 2 * len(want & words(obj.get('name', ''))) + len(want & words(obj.get('category', '')))
    objs = (o for o in obs.get('instances', []) if o.get('cloud') is not None and len(o['cloud']) >= 3)
    obj = max(objs, key=score, default={})
    return obj.get('cloud') if score(obj) else None


def component(c):
    cells, inv, counts = np.unique(np.floor(c[:, :2]/.010).astype(int), axis=0, return_inverse=True, return_counts=True)
    todo = {tuple(v): i for i, v in enumerate(cells)}
    best, weight = [], 0
    while todo:
        _, i = todo.popitem()
        group = [i]
        for k in group:
            x, y = cells[k]
            for key in ((x+a, y+b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                j = todo.pop(key, None)
                if j is not None:
                    group.append(j)
        w = counts[group].sum()
        if w > weight:
            weight, best = w, group
    return c[np.isin(inv.reshape(-1), best)] if weight >= max(20, .30*len(c)) else c


def frame(xy):
    o = xy.mean(axis=0)
    _, v = np.linalg.eigh((xy-o).T @ (xy-o))
    return o, v[:, 1], v[:, 0]


def grasps(raw, table, lex, attempt):
    pan = bool(lex & words('pan skillet saucepan ladle'))
    vessel = bool(lex & words('cup trophy bowl mug goblet glass vase pot bucket pan saucepan skillet'))
    c = raw[(raw[:, 2] >= table-.012) & (raw[:, 2] < table+.55)]
    c = component(c if len(c) >= 15 else raw)
    raised = c[c[:, 2] > table+.005]
    if np.percentile(c[:, 2], 96) > table+.030 and len(raised) >= max(24, .40*len(c)):
        c = component(raised)
    _, ids = np.unique(np.floor(c/[.004, .004, .007]).astype(int), axis=0, return_index=True)
    g = c[ids] if len(c) >= 60 and len(ids) >= 35 else c
    tall = np.percentile(c[:, 2], 94)-table
    flat = tall < .013 or (tall < .033 and np.ptp(raw[:, 2]) < .008)
    compact = not vessel and np.linalg.norm(np.ptp(raw[:, :2], axis=0)) < .205
    ctr = np.median(c[:, :2], axis=0)
    out = []
    def add(loss, xy, z, n):
        nearby = c[np.linalg.norm(c[:, :2]-xy, axis=1) < .065, 2]
        clear = np.percentile(nearby, 97) if len(nearby) >= 5 else z+.015
        out.append((loss, np.array([xy[0], xy[1], z]), n, clear))
    if not flat:
        med = np.median(raw, axis=0)
        add(-1. if compact else .72, med[:2], np.clip(med[2]-.025, table+.020, table+.070), None)
    layers = [(g, 0.)]
    cap = g[g[:, 2] >= np.percentile(g[:, 2], 97)-.028]
    if tall > .070 and len(g) > 60 and len(cap) >= 25:
        layers.append((cap, .17 if pan else .02))
    depth = (.005, .008, .003, .006)[attempt]
    for pts, bias in layers:
        o, L, N = frame(pts[:, :2])
        a, b = (pts[:, :2]-o) @ L, (pts[:, :2]-o) @ N
        lo, hi = np.percentile(a, [1.5, 98.5]); span = hi-lo
        band = np.clip(.09*span, .008, .017)
        def cut(at):
            mask = abs(a-at) <= band
            if mask.sum() < 4:
                return None
            l, r = np.percentile(b[mask], [4, 96])
            return .5*(l+r), r-l, mask
        for f in (.50, .42, .58, .33, .67, .24, .76, .16, .84, .11, .89):
            at = lo+f*span
            left, mid, right = (cut(at+s) for s in (-band, 0., band))
            if any(v is None for v in (left, mid, right)):
                continue
            m, w, mask = mid
            slope = np.clip((right[0]-left[0])/(2*band), -.75, .75)
            xy = o+at*L+m*N
            near = pts[mask, 2]
            dist = np.linalg.norm(c[:, :2]-xy, axis=1)
            close = c[dist < np.clip(.55*w, .018, .037), 2]
            top = np.percentile(close, 89) if len(close) >= 7 else np.percentile(near, 85)
            top = max(top, np.percentile(near, 75)) if bias else top
            z = max(table+.013, top-np.clip(.009+.24*w, .012, .031))
            loss = bias + 6.5*abs(w-.026) + 22*max(0., w-.061) + .32*abs(f-.5)
            loss += 5.5*(abs(w-left[1])+abs(w-right[1])) + .09*abs(slope) + .09*(min(f, 1-f)<.15)
            loss += .13*(mask.sum()<8) + 10*max(0., .009-w) + .35*(len(close)<4)
            if flat:
                # An empty aperture has a plausible outline but little material at the proposed pinch.
                loss = 13*abs(w-.014) + 32*dist.min() + 8*(abs(w-left[1])+abs(w-right[1])) + .22*abs(f-.5)
                z = max(table-.002, np.percentile(near, 75)-depth)
            add(loss, xy, z, unit(N-slope*L))
    if vessel:
        lip = c[c[:, 2] >= np.percentile(c[:, 2], 97.5)-.023]
        center = np.percentile(lip[:, :2], [4, 96], axis=0).mean(axis=0)
        for i in range(12):
            ang = math.pi*i/6
            n = np.array([math.cos(ang), math.sin(ang)]); t = np.array([-n[1], n[0]])
            rad, lat = (lip[:, :2]-center) @ n, (lip[:, :2]-center) @ t
            front = (abs(lat)<.019) & (rad>.013)
            if front.sum() < 4:
                continue
            r = np.percentile(rad[front], 84); edge = front & (rad >= r-.009)
            xy = center+n*r+t*np.median(lat[edge])
            add((.31 if pan else -.38)+.08*n[1]+.09*(front.sum()<10)+1.5*abs(r-.05), xy, max(table+.013, np.percentile(lip[edge, 2], 83)-.019), n)
    _, _, n = frame(g[:, :2])
    z = np.percentile(c[:, 2], 83)
    add(.60 if flat else .44, ctr, max(table-.002, z-depth) if flat else max(table+.013, z-.018), n)
    return sorted(out, key=lambda e:e[0]), ctr, flat


def similar(a, b, tol):
    _, p, n, _ = a; _, v, m, _ = b
    aligned = n is m if n is None or m is None else abs(n @ m) > .89
    return aligned and np.linalg.norm(p[:2]-v[:2]) <= tol and abs(p[2]-v[2]) <= .018


def mul(a, b):
    w,x,y,z = a; v,i,j,k = b
    return np.array([w*v-x*i-y*j-z*k, w*i+x*v+y*k-z*j, w*j-x*k+y*v+z*i, w*k+x*j-y*i+z*v])


def shoulder(arm):
    return np.array([-.32 if arm=='left' else .32, -.48])


def wrists(robot, arm, item, mode, table, flat):
    _, tcp, n, clear = item
    base = unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    w,x,y,z = base
    base_ang = math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z))
    forward = unit(tcp[:2]-shoulder(arm)); cross = np.array([-forward[1], forward[0]])
    tilt, align, dz = mode
    axis = np.array([math.cos(base_ang), math.sin(base_ang)]) if n is None else n
    if align == 'reach':
        axis = cross
    if align == 'blend':
        axis = unit(axis + (cross if cross @ axis >= 0 else -cross))
    angle = math.atan2(axis[1], axis[0])
    tangent = np.array([-axis[1], axis[0]])
    direction = tangent if tangent @ forward >= 0 else -tangent
    tip = [math.cos(tilt/2), direction[1]*math.sin(tilt/2), -direction[0]*math.sin(tilt/2), 0.]
    target = tcp + [0., 0., dz]
    options = []
    for flip in ((0.,) if n is None and tilt==0. else (0., math.pi)):
        yaw = angle-base_ang+flip
        q = unit(mul(tip, mul([math.cos(yaw/2),0.,0.,math.sin(yaw/2)], base)))
        q = -q if q[0] < 0 else q
        w,x,y,z = q
        pos = target-.145*np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])
        ik = robot.check_ik(arm, pos.tolist(), q.tolist(), details=True, kinematic=True)
        if ik['ok']:
            h = pos.copy(); h[2] += max(.060, clear-target[2]+.038)
            if n is None:
                h[2] = max(h[2], table+.255)
            if flat:
                h[:2] -= .016*forward
                h[2] = pos[2]+.045
            options.append((ik['joint_cost'], pos, q, h.tolist()))
    return sorted(options, key=lambda e:e[0])


def exits(w, arm, central, table):
    back = unit(shoulder(arm)-w[:2])
    dzs = [max(table+.295-w[2], d) for d in (.14, .12, .106)] if central else [.158, .132, .109]
    return [(w + [s*back[0], s*back[1], d]).tolist() for d,s in [(dz,0.) for dz in dzs]+[(.126,.036),(.141,.065),(.114,.084),(.058,.021)]]


def route(robot, arm, h, w, q, goals):
    pre = robot.check_ik(arm, h, q, details=True)
    if not pre['ok']:
        return []
    at = robot.check_ik(arm, w, q, start=pre['end'], details=True)
    if not at['ok']:
        return []
    i = next((j for j,g in enumerate(goals) if robot.check_ik(arm, g, q, start=at['end'], details=True)['ok']), None)
    return [] if i is None else [goals[i]] + goals[:i] + goals[i+1:]


def approach(robot, items, ctr, flat, tried, table):
    modes = [(0.,'pinch',0.), (.37,'pinch',0.), (.56,'reach',0.), (.72,'pinch',0.)]
    if flat:
        # Bring the wrist back toward the shoulder without lowering one open jaw into the table.
        modes = [(.52,'blend',0.), (.46,'pinch',0.), (.70,'reach',0.), (0.,'pinch',0.), (.38,'pinch',.004), (.74,'blend',.004), (.58,'reach',.004)]
    for group in (items[:3], items[3:]):
        for mode in modes:
            for item in group:
                _,tcp,n,_ = item; offset = tcp.copy(); offset[:2] -= ctr
                central = n is None
                for arm in (('left','right') if tcp[0] <= 0 else ('right','left')):
                    for _,w,q,h in wrists(robot, arm, item, mode, table, flat):
                        if any(a==arm and np.linalg.norm(offset-v)<(.011 if flat else .017) and abs(q @ u)>.97 for a,v,u in tried):
                            continue
                        ql = q.tolist(); goals = exits(w, arm, central, table)
                        goals = goals if central else route(robot, arm, h, w.tolist(), ql, goals)
                        if goals and robot.move('approach', arm, h, ql):
                            tried.append((arm,offset,q))
                            return arm,w,ql,central,goals
    return None


def lift(robot, arm, w, q, central, goals):
    for p in goals:
        if robot.move('lift', arm, p, q, slow=not central):
            break
    back = unit(shoulder(arm)-w[:2])
    for d,s in ((.144,.042),(.182,.065),(.213,.085)):
        if robot.remaining_steps() < 5 or (p[2]-w[2] >= .10 and robot.opening(arm) <= .002):
            break
        p = (w+[s*back[0],s*back[1],d]).tolist()
        robot.move('lift', arm, p, q, slow=True)


def policy(robot, memory):
    lex = words(robot.instruction()); tried = []; status = 'target_not_detected'
    for attempt in range(4):
        if robot.remaining_steps() < 26:
            break
        obs = robot.observe_3d(reobserve=True) if attempt else robot.observe_3d()
        pts = target(obs, lex)
        if pts is None:
            continue
        raw = np.asarray(pts, dtype=float)[:, :3]; raw = raw[np.isfinite(raw).all(axis=1)]
        table = float(obs['z_table'])
        if len(raw)<3 or not np.isfinite(table):
            continue
        proposals,ctr,flat = grasps(raw, table, lex, attempt)
        items = []
        for item in proposals:
            if not any(similar(item,b,.009 if flat else .022) for b in items):
                items.append(item)
            if len(items)>=7:
                break
        plan = approach(robot, items, ctr, flat, tried, table)
        if plan is None:
            status = 'approach_plans_rejected'
            continue
        arm,w,q,central,goals = plan
        robot.gripper(arm, 1)
        if robot.move('contact', arm, w.tolist(), q, slow=not central):
            robot.preclose_servo(arm, w.tolist(), q, max_steps=8)
            robot.gripper(arm, 0)
            if not central and robot.remaining_steps()>20:
                robot.steady_close(arm)
            lift(robot, arm, w, q, central, goals)
            status = 'lift_unconfirmed'
        else:
            status = 'contact_plan_rejected'
        robot.gripper(arm, 1)
        if not robot.retreat_home(arm):
            return 'retreat_rejected'
    return status
