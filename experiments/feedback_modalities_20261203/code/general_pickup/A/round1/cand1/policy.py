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
        # Penalize empty space at the proposed bite, as well as wide cross-sections.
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
    # On a second bite try a different cross-section, not just a replay of the miss.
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
