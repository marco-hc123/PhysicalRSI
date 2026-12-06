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
        name, cat = words(obj.get('name','')), words(obj.get('category',''))
        score = 2*len(instruction & (name | cat)) + .25*len(instruction & name)
        choices.append((score,-i,pts))
    return max(choices,key=lambda x:x[:2])[2] if choices else None


def geometry(pts,text):
    xy = pts[:,:2]
    low,high = np.percentile(xy,[1,99],axis=0)
    clean = np.clip(xy,low,high)
    origin = np.mean(clean,axis=0)
    ev,vec = np.linalg.eigh(np.cov(clean.T))
    v,u = vec[:,0],vec[:,1]
    a,b = (xy-origin) @ u,(xy-origin) @ v
    lo,hi = np.percentile(a,[2,98])
    length = hi-lo
    ratio = ev[1]/max(1e-10,ev[0])
    tool = bool(words(text) & {'whisk','shovel','opener','spoon','fork','spatula','brush','tool'})
    long = tool or (ratio>2.2 and length>.052)
    if words(text) & {'donut','figurine'}:
        long = False
    window = np.clip(.095*length,.008,.018)
    sections = []
    for f in (.5,.4,.6,.3,.7,.2,.8,.35,.65):
        s = lo+f*length
        mask = abs(a-s)<=window
        if mask.sum()<5: continue
        bl,bh = np.percentile(b[mask],[5,95])
        mid,width = (bl+bh)/2,bh-bl
        c = origin+s*u+mid*v
        gap = np.min(np.linalg.norm(xy[mask]-c,axis=1))
        score = abs(width-.016)*.45+max(0.,width-.045)+.022*abs(f-.5)+.65*min(.03,gap)
        if 'opener' in words(text):
            # Avoid the aperture: look for stock through the middle of the section,
            # not just a pair of edges at a suitable separation.
            ds = np.sort(np.linalg.norm(xy[mask]-c,axis=1))
            score += 1.8*float(np.mean(ds[:min(5,len(ds))])) + .65*max(0.,width-.031)
        sections.append((score,c))
    sites = []
    if not long: sites.append(np.median(xy,axis=0))
    for _,c in sorted(sections,key=lambda t:t[0]):
        if all(np.linalg.norm(c-old)>max(.009,min(.023,.13*length)) for old in sites): sites.append(c)
    median = np.median(xy,axis=0)
    if not sites or all(np.linalg.norm(median-old)>.006 for old in sites): sites.append(median)
    return sites,math.atan2(v[1],v[0]),long


def height(pts,c,table,long,attempt):
    if not long and attempt==0:
        return float(np.clip(np.median(pts[:,2])-.025,.785,.835))
    d = np.linalg.norm(pts[:,:2]-c,axis=1)
    near = pts[d<=.014,2]
    if len(near)<6: near = pts[np.argsort(d)[:min(20,len(pts))],2]
    top = float(np.percentile(near,85))
    floor = .012 if attempt==0 else .008
    z = max(table+.53*(top-table),top-.018) if long else table+.55*(top-table)
    return float(np.clip(z-(.004 if attempt else 0),table+floor,table+.081))


def product(p,q):
    a,b,c,d = p
    w,x,y,z = q
    return np.array([a*w-b*x-c*y-d*z,a*x+b*w+c*z-d*y,a*y-b*z+c*w+d*x,a*z+b*y-c*x+d*w])


def basequat(arm):
    q = np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    return q/np.linalg.norm(q)


def xaxis(q):
    w,x,y,z = q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])


def poses(arm,tcp,heading,align,offset,tilt):
    base = basequat(arm)
    w,x,y,z = base
    theta = heading-math.atan2(1-2*(x*x+z*z),2*(x*y-w*z)) if align else 0.
    theta += offset
    for t in sorted((theta,theta+math.pi),key=lambda t:-math.cos(t)):
        q = product([math.cos(t/2),0,0,math.sin(t/2)],base)
        q = product(q,[math.cos(tilt/2),0,math.sin(tilt/2),0])
        q /= np.linalg.norm(q)
        if q[0]<0: q = -q
        yield tcp-.145*xaxis(q),q.tolist()


def specs(pts,sites,heading,long,table,attempt):
    if attempt and len(sites)>1:
        j = min(attempt,len(sites)-1)
        sites = [sites[j]]+sites[:j]+sites[j+1:]
    align = long or attempt>0
    variants = [(0,align,0.,0.,.075),(0,align,0.,0.,.049),(1,align,0.,0.,.065),(0,align,0.,.22,.065),(0,align,0.,-.22,.065),(0,align,.33,0.,.060),(0,align,-.33,0.,.060),(2,align,0.,0.,.065),(0,False,0.,0.,.060),(1,False,0.,0.,.050)]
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
                if key not in seen:
                    seen.add(key)
                    yield arm,wrist.tolist(),q,hover.tolist()


def above(p,dz):
    return [p[0],p[1],p[2]+dz]


def kin(robot,arm,p,q):
    return robot.check_ik(arm,p,q,details=True,kinematic=True)['ok']


def descend(robot,spec,last):
    arm,wrist,q,hover = spec
    if last[0] and arm!=last[0]:
        robot.retreat_home(last[0])
        last[0] = None
    if not robot.move('approach',arm,hover,q): return False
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


def thin_specs(pts,sites,heading,table,attempt):
    # Pitch about the closing direction so the two tips stay at similar heights.
    # On retries vary both the location and the amount of vertical clearance.
    j0 = attempt % min(3,len(sites))
    sites = [sites[j0]]+sites[:j0]+sites[j0+1:]
    zs = []
    for c in sites:
        d = np.linalg.norm(pts[:,:2]-c,axis=1)
        near = pts[d<.012,2]
        if len(near)<5: near = pts[np.argsort(d)[:min(12,len(pts))],2]
        top = float(np.percentile(near,82))
        z = max(table+.007,top-.010,table+.47*(top-table))
        zs.append(np.clip(z+(0.,-.003,.004,-.002)[attempt%4],table+.003,table+.078))
    # (site, yaw offset, pitch, entry length, additional clearance, align)
    variants = [(0,0.,0.,.054,0.,True),(0,0.,.34,.050,0.,True),(0,0.,-.34,.050,0.,True),
                (1,0.,0.,.055,0.,True),(0,.32,0.,.040,0.,True),(0,-.32,0.,.040,0.,True),
                (0,0.,0.,.032,.006,False),(1,.25,.38,.040,.002,True),(1,-.25,-.38,.040,.002,True),
                (0,0.,.63,.035,.005,True),(0,0.,-.63,.035,.005,True),(2,0.,0.,.050,0.,True),
                (0,.78,0.,.055,.004,True),(0,-.78,0.,.055,.004,True),(1,0.,0.,.035,.006,False),
                (0,0.,0.,.085,.009,True),(0,0.,.42,.055,.006,False),(0,0.,-.42,.055,.006,False)]
    for idx,(j,off,tilt,h,dz,al) in enumerate(variants):
        if j>=len(sites): continue
        c = sites[j]
        tcp = np.r_[c,zs[j]+dz]
        arms = ('left','right') if c[0]<=0 else ('right','left')
        for arm in arms:
            for wrist,q in poses(arm,tcp,heading,al,off,tilt):
                hover = wrist-h*xaxis(q)
                yield idx,(arm,wrist.tolist(),q,hover.tolist())


def spec_key(spec):
    arm,w,q,h = spec
    return (arm,tuple(np.round(w,3)),tuple(np.round(q,3)),tuple(np.round(h,3)))


def raise_goals(w):
    return [[w[0]+dx,w[1]+dy,w[2]+dz] for dx,dy,dz in ((0,0,.144),(0,0,.122),(0,-.032,.132),(.032,0,.132),(-.032,0,.132),(0,.032,.132))]


def thin_plan(robot,choices,last,blocked):
    complete = []
    partial = []
    backup = []
    for idx,spec in choices:
        arm,w,q,h = spec
        if spec_key(spec) in blocked or not kin(robot,arm,w,q): continue
        route = robot.check_ik(arm,h,q,details=True)
        if not route['ok']: continue
        path = robot.check_ik(arm,w,q,start=route['end'],details=True)
        switch = .55 if last[0] and last[0]!=arm else 0.
        penalty = .021*idx+switch
        if not path['ok']:
            backup.append((penalty+math.log1p(route['length']),spec,above(w,.135)))
            continue
        travel = float(route['length'])+float(path['length'])
        goals = raise_goals(w)
        for k,g in enumerate(goals):
            if not kin(robot,arm,g,q): continue
            lift = robot.check_ik(arm,g,q,start=path['end'],details=True)
            if lift['ok']:
                complete.append((penalty+.024*k+math.log1p(travel+float(lift['length'])),spec,g))
                break
        else:
            partial.append((penalty+math.log1p(travel),spec,goals[0]))
        if len(complete)>=5: break
    pool = complete or partial or backup
    if not pool: return None
    _,spec,goal = min(pool,key=lambda t:t[0])
    return spec,goal


def opener_policy(robot,pts,text,table):
    initial = float(np.median(pts[:,2]))
    last = [None]
    blocked = set()
    for attempt in range(4):
        sites,heading,_ = geometry(pts,text)
        choices = list(thin_specs(pts,sites,heading,table,attempt))
        reached = False
        for _ in range(4):
            if robot.remaining_steps()<14: return 'budget_limit'
            plan = thin_plan(robot,choices,last,blocked)
            if plan is None: break
            spec,goal = plan
            blocked.add(spec_key(spec))
            if descend(robot,spec,last):
                reached = True
                break
        if not reached:
            if last[0] and robot.remaining_steps()>40:
                robot.retreat_home(last[0])
                last[0] = None
            fresh = detect(robot.observe_3d(reobserve=True),text)
            if fresh is not None: pts = fresh
            continue
        arm,w,q,h = spec
        robot.preclose_servo(arm,w,q,max_steps=7)
        robot.gripper(arm,0)
        robot.steady_close(arm)
        lifted = False
        tested = set()
        for g in [goal]+raise_goals(w):
            key = tuple(np.round(g,4))
            if key in tested: continue
            tested.add(key)
            if robot.remaining_steps()<2: return 'budget_limit'
            if not robot.check_ik(arm,g,q): continue
            if robot.move('lift',arm,g,q):
                lifted = True
                goal = g
                break
        if not lifted:
            # Break a difficult loaded trajectory into withdrawal and raise.
            robot.move('lift',arm,h,q)
            for g in raise_goals(w):
                if robot.check_ik(arm,g,q) and robot.move('lift',arm,g,q):
                    goal,lifted = g,True
                    break
        fresh = detect(robot.observe_3d(reobserve=True),text)
        possibly_held = fresh is None or np.median(fresh[:,2])>initial+.022
        if possibly_held or not lifted:
            if lifted:
                robot.steady_close(arm)
                robot.move('lift',arm,above(goal,.060),q)
            robot.retreat_home(arm)
            last[0] = None
        if attempt==3 or robot.remaining_steps()<20: return 'lift_attempted'
        robot.gripper(arm,1)
        fresh = detect(robot.observe_3d(reobserve=True),text)
        if fresh is not None: pts = fresh
    return 'no_contact_route'


def policy(robot,memory):
    text = robot.instruction()
    obs = robot.observe_3d()
    pts = detect(obs,text)
    if pts is None:
        obs = robot.observe_3d(reobserve=True)
        pts = detect(obs,text)
    if pts is None: return 'target_not_detected'
    table = float(obs.get('z_table',.765))
    if not np.isfinite(table): table = .765
    if 'opener' in words(text): return opener_policy(robot,pts,text,table)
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
