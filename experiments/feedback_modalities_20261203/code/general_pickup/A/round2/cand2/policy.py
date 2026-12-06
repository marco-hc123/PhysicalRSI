import math
import numpy as np


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()) - {'pick','up','lift','the','by','cm','10','a','an','object'}


def detect(obs, text):
    instruction = words(text)
    choices = []
    for i, obj in enumerate(obs.get('instances', [])):
        pts = np.asarray(obj.get('cloud', []), dtype=float)
        if pts.ndim != 2 or pts.shape[1] < 3:
            continue
        pts = pts[:, :3]
        pts = pts[np.isfinite(pts).all(axis=1)]
        if len(pts) < 3:
            continue
        name = words(obj.get('name', ''))
        cat = words(obj.get('category', ''))
        score = 2 * len(instruction & (name | cat)) + 0.25 * len(instruction & name)
        choices.append((score, -i, pts))
    return max(choices, key=lambda x: x[:2])[2] if choices else None


def geometry(pts, text):
    xy = pts[:, :2]
    low, high = np.percentile(xy, [1, 99], axis=0)
    clean = np.clip(xy, low, high)
    origin = np.mean(clean, axis=0)
    ev, vec = np.linalg.eigh(np.cov(clean.T))
    v, u = vec[:, 0], vec[:, 1]
    a, b = (xy-origin) @ u, (xy-origin) @ v
    lo, hi = np.percentile(a, [2, 98])
    length = hi-lo
    ratio = ev[1] / max(1e-10, ev[0])
    tool = bool(words(text) & {'whisk','shovel','opener','spoon','fork','spatula','brush','tool'})
    long = tool or (ratio > 2.2 and length > .052)
    if words(text) & {'donut','figurine'}:
        long = False
    window = np.clip(.095*length, .008, .018)
    sections = []
    for f in (.5, .4, .6, .3, .7, .2, .8, .35, .65):
        s = lo + f*length
        mask = abs(a-s) <= window
        if mask.sum() < 5:
            continue
        bl, bh = np.percentile(b[mask], [5,95])
        mid = (bl+bh)/2
        width = bh-bl
        c = origin + s*u + mid*v
        gap = np.min(np.linalg.norm(xy[mask]-c, axis=1))
        score = abs(width-.016)*.45 + max(0., width-.045) + .022*abs(f-.5) + .65*min(.03,gap)
        sections.append((score,c))
    sites = []
    if not long:
        sites.append(np.median(xy,axis=0))
    for _, c in sorted(sections,key=lambda t:t[0]):
        if all(np.linalg.norm(c-old) > max(.009,min(.023,.13*length)) for old in sites):
            sites.append(c)
    median = np.median(xy,axis=0)
    if not sites or all(np.linalg.norm(median-old) > .006 for old in sites):
        sites.append(median)
    return sites, math.atan2(v[1],v[0]), long


def height(pts, c, table, long, attempt):
    if not long and attempt == 0:
        return float(np.clip(np.median(pts[:,2])-.025, .785, .835))
    d = np.linalg.norm(pts[:,:2]-c, axis=1)
    near = pts[d<=.014,2]
    if len(near) < 6:
        near = pts[np.argsort(d)[:min(20,len(pts))],2]
    top = float(np.percentile(near,85))
    floor = .012 if attempt == 0 else .008
    if long:
        z = max(table+.53*(top-table), top-.018)
    else:
        z = table+.55*(top-table)
    return float(np.clip(z-(.004 if attempt else 0), table+floor, table+.081))


def product(p,q):
    a,b,c,d = p
    w,x,y,z = q
    return np.array([a*w-b*x-c*y-d*z, a*x+b*w+c*z-d*y, a*y-b*z+c*w+d*x, a*z+b*y-c*x+d*w])


def basequat(arm):
    q = np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    return q/np.linalg.norm(q)


def poses(arm,tcp,heading,align,offset,tilt):
    base = basequat(arm)
    w,x,y,z = base
    theta = heading - math.atan2(1-2*(x*x+z*z), 2*(x*y-w*z)) if align else 0.
    theta += offset
    angles = sorted((theta,theta+math.pi), key=lambda t:-math.cos(t))
    for t in angles:
        q = product([math.cos(t/2),0,0,math.sin(t/2)],base)
        q = product(q,[math.cos(tilt/2),0,math.sin(tilt/2),0])
        q /= np.linalg.norm(q)
        if q[0]<0: q = -q
        w,x,y,z = q
        axis = np.array([1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)])
        yield tcp-.145*axis, q.tolist()


def specs(pts,sites,heading,long,table,attempt):
    if attempt and len(sites)>1:
        j = min(attempt,len(sites)-1)
        sites = [sites[j]]+sites[:j]+sites[j+1:]
    align = long or attempt>0
    variants = [(0,align,0.,0.,.075), (0,align,0.,0.,.049),
                (1,align,0.,0.,.065), (0,align,0.,.22,.065),
                (0,align,0.,-.22,.065), (0,align,.33,0.,.060),
                (0,align,-.33,0.,.060), (2,align,0.,0.,.065),
                (0,False,0.,0.,.060), (1,False,0.,0.,.050)]
    seen = set()
    for j,al,off,tilt,h in variants:
        if j>=len(sites): continue
        c = sites[j]
        tcp = np.r_[c,height(pts,c,table,long,attempt)]
        arms = ('left','right') if c[0]<=0 else ('right','left')
        for arm in arms:
            for wrist,q in poses(arm,tcp,heading,al,off,tilt):
                hover = wrist.copy()
                hover[2] = max(1.02 if h>=.075 else wrist[2],wrist[2]+h)
                key = (arm,tuple(np.round(wrist,4)),tuple(np.round(q,3)),round(hover[2],3))
                if key in seen: continue
                seen.add(key)
                yield arm,wrist.tolist(),q,hover.tolist()


def above(pos,dz):
    return [pos[0],pos[1],pos[2]+dz]


def kin(robot,arm,pos,q):
    return robot.check_ik(arm,pos,q,details=True,kinematic=True)['ok']


def descend(robot,spec,last):
    arm,wrist,q,hover = spec
    if last[0] and arm!=last[0]:
        robot.retreat_home(last[0])
        last[0] = None
    if not robot.move('approach',arm,hover,q):
        return False
    last[0] = arm
    robot.gripper(arm,1)
    return robot.move('contact',arm,wrist,q)


def contact(robot,choices,last):
    backup = []
    misses = 0
    for spec in choices:
        arm,wrist,q,hover = spec
        if robot.remaining_steps()<16: return None
        if not kin(robot,arm,wrist,q): continue
        if not (kin(robot,arm,above(wrist,.155),q) or kin(robot,arm,above(wrist,.12),q)): continue
        route = robot.check_ik(arm,hover,q,details=True)
        if not route['ok']: continue
        path = robot.check_ik(arm,wrist,q,start=route['end'],details=True)
        if not path['ok']:
            if len(backup)<5: backup.append(spec)
            continue
        if descend(robot,spec,last): return spec
        misses += 1
        if misses>=4: break
    for spec in backup:
        if robot.remaining_steps()<16: break
        if descend(robot,spec,last): return spec
    return None


def opener_sites(pts, used):
    xy = pts[:,:2]
    lo, hi = np.percentile(xy,[1,99],axis=0)
    clipped = np.clip(xy,lo,hi)
    center = clipped.mean(axis=0)
    _, axes = np.linalg.eigh(np.cov(clipped.T))
    u, v = axes[:,1], axes[:,0]
    a,b = (xy-center)@u, (xy-center)@v
    l,r = np.percentile(a,[2,98])
    span = r-l
    band = np.clip(span*.068,.005,.012)
    raw = []
    for f in (.50,.41,.59,.32,.68,.23,.77,.15,.85):
        s = l+f*span
        m = abs(a-s)<=band
        if m.sum()<3: continue
        bl,bh = np.percentile(b[m],[6,94])
        width = bh-bl
        c0 = center+s*u+(bl+bh)*.5*v
        # If the pinch center is a hole, propose an actual patch on its rim.
        d = np.linalg.norm(xy-c0,axis=1)
        ix = np.argsort(d)[:min(len(d),5)]
        gap = float(d[ix[0]])
        c = c0 if gap<.004 else xy[ix[0]].copy()
        patch = xy[np.linalg.norm(xy-c,axis=1)<.006]
        if len(patch)>=3: c = .65*c+.35*np.median(patch,axis=0)
        score = .48*abs(width-.017)+1.2*max(0.,width-.036)+.019*abs(f-.50)+gap*.9
        raw.append((score,c))
    if not raw:
        raw.append((0.,xy[np.argmin(np.linalg.norm(xy-np.median(xy,axis=0),axis=1))]))
    raw.sort(key=lambda t:t[0]+sum(.034*math.exp(-float(np.sum((t[1]-c)**2))/(2*.014**2)) for c in used))
    sites = []
    for _,c in raw:
        if all(np.linalg.norm(c-h) > np.clip(.095*span,.006,.014) for h in sites):
            sites.append(c)
    return sites, math.atan2(v[1],v[0])


def opener_plan(robot,pts,table,used,blocked,previous):
    sites,yaw = opener_sites(pts,used)
    n = len(used)
    tcps = []
    for c in sites[:4]:
        d = np.linalg.norm(pts[:,:2]-c,axis=1)
        near = pts[d<.013,2]
        if len(near)<4: near = pts[np.argsort(d)[:min(12,len(d))],2]
        top = float(np.percentile(near,82))
        floor = (.009,.006,.013)[n%3]
        z = np.clip(max(table+.52*(top-table),top-.019)-(.003 if n%3==1 else 0.),table+floor,table+.09)
        tcps.append(np.r_[c,z])
    best = None
    best_cost = float('inf')
    feasible = 0
    # Expand from square pinches to oblique pinches. Tilt about the closing axis
    # moves the wrist away from a reach limit without lowering just one finger.
    variants = [(0.,0.,.072),(.35,0.,.051),(-.38,0.,.054),(0.,.30,.062),(0.,-.30,.062),(.77,.20,.05),(-.77,-.20,.05),(None,0.,.055),(.40,-.50,.042),(-.40,.50,.042),(1.27,0.,.04),(None,.46,.044),(None,-.46,.044)]
    for k,(off,tilt,h) in enumerate(variants):
        for j,tcp in enumerate(tcps):
            arms = ('left','right') if tcp[0]<=0 else ('right','left')
            if previous is not None: arms = (previous,'left' if previous=='right' else 'right')
            for arm in arms:
                for w,q in poses(arm,tcp,yaw,off is not None,off or 0.,tilt):
                    wrist = w.tolist()
                    key = (arm,tuple(np.round(w,2)),tuple(np.round(q,2)))
                    if key in blocked: continue
                    if not kin(robot,arm,wrist,q): continue
                    dz = .147
                    if not kin(robot,arm,above(w,dz),q):
                        dz = .116
                        if not kin(robot,arm,above(w,dz),q): continue
                    hover = above(w,h)
                    app = robot.check_ik(arm,hover,q,details=True)
                    if not app['ok']: continue
                    for eps in (0.,.009,.020):
                        contact_pos = above(w,eps)
                        down = robot.check_ik(arm,contact_pos,q,start=app['end'],details=True)
                        if not down['ok']: continue
                        up = robot.check_ik(arm,above(w,dz),q,start=down['end'],details=True)
                        length = max(0.,float(app['length'])) + max(0.,float(down['length']))
                        cost = math.log1p(length) + .30*j + .13*k + 30*eps + (.5 if dz<.12 else 0.) + (0. if up['ok'] else 3.)
                        if arm!=previous and previous is not None: cost += .55
                        if cost<best_cost:
                            best = (arm,wrist,q,hover,contact_pos,dz,key,tcp[:2].copy())
                            best_cost = cost
                        if up['ok']: feasible += 1
                        break
                    if feasible>=5: return best
        if best is not None and (feasible>=2 or k>=3): break
    return best


def opener_policy(robot,pts,table,text):
    initial_z = float(np.median(pts[:,2]))
    used,blocked = [],set()
    last = None
    for trial in range(9):
        if robot.remaining_steps()<15: break
        plan = opener_plan(robot,pts,table,used,blocked,last)
        if plan is None:
            if last is not None and robot.remaining_steps()>25:
                robot.retreat_home(last)
                last = None
                fresh = detect(robot.observe_3d(reobserve=True),text)
                if fresh is not None: pts = fresh
                continue
            return 'no_contact_route'
        arm,wrist,q,hover,pre,dz,key,c = plan
        blocked.add(key)
        # Plan from the current state; avoid an unplanned home transit on a switch.
        last = arm
        if not robot.move('approach',arm,hover,q): continue
        robot.gripper(arm,1)
        if not robot.move('contact',arm,pre,q): continue
        robot.preclose_servo(arm,wrist,q,max_steps=7)
        robot.gripper(arm,0)
        robot.steady_close(arm)
        used.append(c)
        goal = above(wrist,dz)
        ok = robot.move('lift',arm,goal,q)
        if not ok and robot.remaining_steps()>8:
            if robot.move('lift',arm,above(wrist,.048),q):
                goal = above(wrist,.125)
                ok = robot.move('lift',arm,goal,q)
        if robot.remaining_steps()<4: break
        fresh = detect(robot.observe_3d(reobserve=True),text)
        elevated = fresh is not None and np.median(fresh[:,2])>initial_z+.035
        if elevated or (fresh is None and ok):
            robot.steady_close(arm)
            for extra in (.050,.025):
                p = above(goal,extra)
                if kin(robot,arm,p,q) and robot.move('lift',arm,p,q): break
            if robot.remaining_steps()<8: break
            fresh = detect(robot.observe_3d(reobserve=True),text)
            if fresh is None or np.median(fresh[:,2])>initial_z+.09:
                return 'lift_attempted'
        if robot.remaining_steps()<17: break
        robot.gripper(arm,1)
        if not ok or elevated:
            robot.retreat_home(arm)
            last = None
        fresh = detect(robot.observe_3d(reobserve=True),text)
        if fresh is not None: pts = fresh
    return 'lift_attempted'


def policy(robot,memory):
    text = robot.instruction()
    obs = robot.observe_3d()
    pts = detect(obs,text)
    if pts is None:
        obs = robot.observe_3d(reobserve=True)
        pts = detect(obs,text)
    if pts is None: return 'target_not_detected'
    table = float(obs.get('z_table',.765))
    if not np.isfinite(table): table=.765
    if 'opener' in words(text): return opener_policy(robot,pts,table,text)
    initial_z = float(np.median(pts[:,2]))
    last = [None]
    for attempt in range(4):
        sites,heading,long = geometry(pts,text)
        spec = contact(robot,specs(pts,sites,heading,long,table,attempt),last)
        if spec is None: return 'no_contact_route'
        arm,wrist,q,_ = spec
        robot.preclose_servo(arm,wrist,q,max_steps=8)
        robot.gripper(arm,0)
        if long: robot.steady_close(arm)
        lifted = False
        for dz in (.155,.131,.115):
            goal = above(wrist,dz)
            if robot.move('lift',arm,goal,q):
                lifted = True
                break
        if robot.remaining_steps()<4: return 'budget_limit'
        obs = robot.observe_3d(reobserve=True)
        new = detect(obs,text)
        if lifted and (new is None or np.median(new[:,2])>initial_z+.035):
            robot.steady_close(arm)
            robot.move('lift',arm,above(goal,.055),q)
        if robot.remaining_steps()<24 or attempt==3: return 'lift_attempted'
        robot.gripper(arm,1)
        if not lifted or new is None or np.median(new[:,2])>initial_z+.035:
            robot.retreat_home(arm)
            last[0] = None
        obs = robot.observe_3d(reobserve=True)
        new = detect(obs,text)
        if new is not None: pts = new
    return 'lift_attempted'
