import math
import itertools
import numpy as np


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / max(float(np.linalg.norm(v)), 1e-10)


def matrix(q):
    w,x,y,z = unit(q)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)], [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)], [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def quaternion(r):
    # Choose the largest component to avoid division near a half turn.
    a,b,c = np.diag(r)
    t = [1+a+b+c, 1+a-b-c, 1-a+b-c, 1-a-b+c]
    k = int(np.argmax(t))
    s = 2*math.sqrt(max(t[k], 1e-10))
    i,j,h = (r[2,1]-r[1,2])/s, (r[0,2]-r[2,0])/s, (r[1,0]-r[0,1])/s
    u,v,w = (r[0,1]+r[1,0])/s, (r[0,2]+r[2,0])/s, (r[1,2]+r[2,1])/s
    q = unit(([s/4,i,j,h], [i,s/4,u,v], [j,u,s/4,w], [h,v,w,s/4])[k])
    return (q if q[0]>=0 else -q).tolist()


def rot(axis, angle):
    x,y,z = unit(axis)
    K = np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return np.eye(3) + math.sin(angle)*K + (1-math.cos(angle))*(K@K)


BASE = {'left':matrix([.613,-.3593,.6163,.3392]), 'right':matrix([.3814,-.6197,.3785,.572])}
TOOL = .145


def points(o):
    a = np.asarray(o.get('cloud', []), dtype=float).reshape(-1,3)
    return a[np.all(np.isfinite(a), axis=1)]


def xy(o):
    return np.asarray(o['p'][:2], dtype=float)


def basket_geom(o, table):
    p = xy(o)
    r = matrix(o['p'][3:7]) if len(o['p'])>=7 else np.eye(3)
    a = points(o)
    d = o.get('d')
    if d is not None and len(d)>=2 and min(d[:2])>.04:
        extent = np.asarray(d[:2],dtype=float)
    elif len(a)>4:
        uv = (a[:,:2]-p)@r[:2,:2]
        extent = np.maximum(np.ptp(uv, axis=0), .08)
    else:
        extent = np.array([.20,.16])
    rim = float(np.percentile(a[:,2],98)) if len(a)>4 else table+.075
    return {'p':p, 'axes':r[:2,:2], 'half':extent/2, 'rim':float(np.clip(rim,table+.045,table+.16))}


def inside(p,b):
    uv = (p-b['p'])@b['axes']
    return bool(np.all(np.abs(uv) < np.maximum(.025,b['half']-.008)))


def pick_geometry(o, table, retry):
    a = points(o)
    if len(a)<4:
        return None
    mean = a[:,:2].mean(0)
    v,e = np.linalg.eigh(np.cov((a[:,:2]-mean).T))
    uv = (a[:,:2]-mean)@e
    lo,hi = np.percentile(uv[:,1],[2,98])
    mid = .5*(hi+lo)
    if retry and hi-lo>.055:
        mid += .085*(hi-lo)
    band = abs(uv[:,1]-mid)<=.015
    if np.count_nonzero(band)>=5:
        p = mean + mid*e[:,1] + np.median(uv[band,0])*e[:,0]
    else:
        p = np.percentile(a[:,:2],[2,98],axis=0).mean(0)
    dist = np.linalg.norm(a[:,:2]-p,axis=1)
    if retry and np.min(dist)>.007:
        p = .25*p + .75*a[int(np.argmin(dist)),:2]
        dist = np.linalg.norm(a[:,:2]-p,axis=1)
    local = a[dist<=.015]
    if len(local)<15:
        local = a[dist<=.025]
    if len(local)<5:
        local = a
    top = float(np.percentile(local[:,2],90))
    h = max(0.,top-table)
    if h<.025:
        z = table + max(.012,min(.5*h,h-.006))
    else:
        z = table + max(.018,min(.55*h,h-.008))
    if retry:
        z = max(table+.010,z-.004)
    return np.r_[p,z], e[:,0], v[1]/max(v[0],1e-9)


def assign(items, baskets, locked):
    # Exact small matching: occupying a basket is stronger evidence than proximity.
    groups = {}
    for o in items:
        groups.setdefault(o['category'],[]).append(xy(o))
    free = [i for i in range(len(baskets)) if i not in locked.values()]
    cats = sorted([c for c in groups if c not in locked], key=lambda c:(-len(groups[c]),c))[:len(free)]
    best, out = float('inf'),dict(locked)
    for perm in itertools.permutations(free,len(cats)):
        cost = 0.
        for c,i in zip(cats,perm):
            b = baskets[i]
            for p in groups[c]:
                cost += np.linalg.norm(p-b['p']) - 2.*inside(p,b)
        if cost<best:
            best = cost
            out = dict(locked)
            out.update(zip(cats,perm))
    return out


def release_poses(robot, arm, griprot, b, shoulder, table):
    h = unit(b['p']-shoulder)
    axis = [h[1],-h[0],0]
    nominal = BASE[arm]
    variants = [(griprot,.48),(griprot,0.),(nominal,.58),(griprot,.80),(nominal,.85),(nominal,0.),(nominal,1.03)]
    valid = []
    seen = set()
    # Search the centre first, then a point slightly closer to the shoulder,
    # with the *held object*, not link6, constrained inside the opening.
    near = b['axes'] @ np.clip((-h*.030)@b['axes'], -b['half']*.32, b['half']*.32)
    for offset,extra in [(np.zeros(2),.048),(near,.040),(.65*near,.067)]:
        for raw, tilt in variants:
            R = rot(axis,tilt)@raw
            goal = np.r_[b['p']+offset, b['rim']+extra] - TOOL*R[:,0]
            q = quaternion(R)
            key = tuple(np.round(np.r_[goal,q],3))
            if key in seen:
                continue
            seen.add(key)
            chk = robot.check_ik(arm,goal.tolist(),q,details=True,kinematic=True)
            if chk['ok']:
                valid.append((goal.tolist(),q))
                if len(valid)>=4:
                    return valid
    return valid


def source_plans(robot,arm,geom,b,table,retry):
    tcp,minor,ratio = geom
    base = BASE[arm]
    theta = math.atan2(minor[1],minor[0])-math.atan2(base[1,1],base[0,1])
    angles = [theta,theta+math.pi,0.] if ratio>=1.4 else ([.65,0.,-.75] if retry else [0.,theta,theta+math.pi])
    opts=[]
    for k,yaw in enumerate(angles):
        R = rot([0,0,1],yaw)@base
        wrist = tcp-TOOL*R[:,0]
        high = wrist.copy()
        high[2] += max(.076, min(.15,b['rim']+.043-tcp[2]))
        q = quaternion(R)
        ik = robot.check_ik(arm,wrist.tolist(),q,kinematic=True,details=True)
        if not ik['ok']:
            continue
        if not robot.check_ik(arm,high.tolist(),q,kinematic=True,details=True)['ok']:
            continue
        penalty = 8. if (ratio>=1.4 and k==2) or (ratio<1.4 and k>0) else 0.
        opts.append((penalty+ik['joint_cost'],R,wrist,high,q))
    return sorted(opts,key=lambda p:p[0])


def policy(robot, memory):
    obs = robot.observe_3d()
    table = float(obs['z_table'])
    baskets=[]
    tracks=[]
    locked={}
    history=[]
    opened={'left':False,'right':False}
    away={'left':False,'right':False}
    spare_scans=0
    sy=1.
    side_x={'left':-.32,'right':.32}

    def ingest(inst, turn):
        nonlocal sy
        raw = sorted([o for o in inst if o['category']=='basket'],key=lambda o:tuple(xy(o)))
        for o in raw:
            if len(baskets)<3 and all(np.linalg.norm(xy(o)-b['p'])>.078 for b in baskets):
                baskets.append(basket_geom(o,table))
        objects=[o for o in inst if o['category']!='basket' and len(o.get('cloud',[]))>=4]
        used=set()
        for o in objects:
            js=[j for j,t in enumerate(tracks) if j not in used and t[0]['category']==o['category'] and np.linalg.norm(xy(t[0])-xy(o))<.044]
            if js:
                j=min(js,key=lambda k:np.linalg.norm(xy(tracks[k][0])-xy(o)))
                tracks[j]=(o,turn)
            else:
                j=len(tracks); tracks.append((o,turn))
            used.add(j)
        if turn<=1 and baskets:
            side_x['left']=min(b['p'][0] for b in baskets)-.07
            side_x['right']=max(b['p'][0] for b in baskets)+.07
            if objects:
                sy = 1. if np.mean([b['p'][1] for b in baskets])>=np.median([xy(o)[1] for o in objects]) else -1.

    for turn in range(40):
        if robot.remaining_steps()<20:
            break
        if turn:
            obs=robot.observe_3d(reobserve=True)
        ingest(obs['instances'],turn)
        tracks[:]=[t for t in tracks if turn-t[1]<=3]
        mapping=assign([t[0] for t in tracks],baskets,locked)
        jobs=[]
        for j,(o,last) in enumerate(tracks):
            c=o['category']; p=xy(o)
            if c not in mapping:
                continue
            i=mapping[c]; b=baskets[i]
            if inside(p,b):
                if c not in locked and last==turn and i not in locked.values():
                    locked[c]=i
                continue
            attempts=sum(1 for cat,place in history if cat==c and np.linalg.norm(place-p)<.040)
            if attempts>=3 or (attempts and last!=turn):
                continue
            cost=np.linalg.norm(p-b['p'])+.29*attempts+.11*(turn-last)
            cost+=.15*min(abs(p[0]-side_x[a])+abs(b['p'][0]-side_x[a]) for a in BASE)
            jobs.append((cost,j,i,attempts))
        if not jobs:
            if spare_scans>=2 or robot.remaining_steps()<65:
                break
            # A new view can reveal items hidden by the home grippers. Keep the
            # old basket geometry while one is partially blocked by an arm.
            changed=False
            for arm in ('left','right'):
                if away[arm]:
                    robot.retreat_home(arm); away[arm]=False; changed=True
            if not changed and baskets and robot.remaining_steps()>110:
                arm=('left','right')[spare_scans%2]
                b=min(baskets,key=lambda bb:abs(bb['p'][0]-side_x[arm]))
                goal=np.r_[b['p'][0],b['p'][1]-.095*sy,b['rim']+.18]
                q=quaternion(BASE[arm])
                if robot.check_ik(arm,goal.tolist(),q):
                    away[arm]=bool(robot.move('approach',arm,goal.tolist(),q))
            spare_scans+=1
            continue
        _,j,i,attempts=min(jobs)
        o,last=tracks[j]; b=baskets[i]; p=xy(o); cat=o['category']
        geom=pick_geometry(o,table,attempts)
        history.append((cat,p.copy()))
        if geom is None:
            continue
        arms=sorted(BASE,key=lambda a:abs(side_x[a]-p[0])+1.12*abs(side_x[a]-b['p'][0]))
        chosen=None
        for arm in arms:
            shoulder=np.array([side_x[arm],b['p'][1]-.39*sy])
            opts=source_plans(robot,arm,geom,b,table,attempts)
            for _,R,wrist,high,q in opts[:2]:
                dests=release_poses(robot,arm,R,b,shoulder,table)
                if not dests:
                    continue
                if not robot.check_ik(arm,high.tolist(),q):
                    continue
                if not opened[arm]:
                    robot.gripper(arm,1); opened[arm]=True
                if robot.move('approach',arm,high.tolist(),q):
                    chosen=(arm,wrist,high,q,dests); away[arm]=True; break
            if chosen is not None:
                break
        if chosen is None:
            continue
        arm,wrist,high,q,dests=chosen
        if not robot.move('contact',arm,wrist.tolist(),q):
            robot.retreat_home(arm); away[arm]=False; continue
        robot.preclose_servo(arm,wrist.tolist(),q,max_steps=6)
        robot.steady_close(arm); opened[arm]=False
        short=(wrist+np.array([0.,0.,.028])).tolist()
        lifted=robot.move('lift',arm,short,q,slow=True) and robot.move('lift',arm,high.tolist(),q)
        released=False
        if lifted and robot.opening(arm)>.004:
            for goal,dq in dests:
                if robot.move('transport',arm,goal,dq):
                    robot.gripper(arm,1); opened[arm]=True
                    locked[cat]=i; released=True
                    tracks.pop(j)
                    break
        if not released:
            # If transport failed, first bring the held object back over the
            # source. Never use an unsuccessful transport as a release signal.
            safe=robot.move('recover_above_source',arm,high.tolist(),q)
            if not safe:
                safe=robot.move('recover_above_source',arm,short,q)
            if not safe:
                return 'program_complete'
            robot.gripper(arm,1); opened[arm]=True
            robot.retreat_home(arm); away[arm]=False
    for arm in ('left','right'):
        if away[arm] and robot.remaining_steps()>8:
            robot.retreat_home(arm)
    return 'program_complete'
