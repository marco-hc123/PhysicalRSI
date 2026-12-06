import math
import numpy as np


def words(s):
    s = ''.join(c.lower() if c.isalnum() else ' ' for c in str(s))
    return s.split()


def detect(robot, fresh, identity=None):
    obs = robot.observe_3d(reobserve=fresh)
    table = float(obs['z_table'])
    ins = words(robot.instruction())
    text = ' ' + ' '.join(ins) + ' '
    iw = set(ins)
    skip = {'the','a','an','of','object','item','pick','up','lift','blockobject'}
    best = None
    for obj in obs['instances']:
        c = np.asarray(obj['cloud'], dtype=float)
        if c.size == 0:
            continue
        c = c.reshape(-1,3)
        c = c[np.isfinite(c).all(axis=1)]
        if not len(c):
            continue
        above = c[c[:,2] > table + .002]
        if len(above) >= max(8,.18*len(c)):
            c = above
        name = str(obj.get('name',''))
        cat = str(obj.get('category',''))
        key = (name,cat)
        tokens = (set(words(name)) | set(words(cat))) - skip
        score = 2 * len(iw & tokens)
        for label in (name,cat):
            p = ' '.join(words(label))
            if p and (' '+p+' ') in text and p not in skip:
                score += 1 + .2*len(p.split())
        if identity is not None and key == identity:
            score += 10
        x = float(np.median(c[:,0]))
        if 'leftmost' in iw or 'on the left ' in text:
            score -= .5*x
        if 'rightmost' in iw or 'on the right ' in text:
            score += .5*x
        if best is None or score > best[0]:
            best = (score,c,table,key)
    return None if best is None else best[1:]


def geometry(c, table, attempt):
    xy = c[:,:2]
    origin = np.median(xy,axis=0)
    bounds = np.percentile(xy,[1,99],axis=0)
    clean = np.clip(xy,bounds[0],bounds[1])
    rel = clean-clean.mean(axis=0)
    vals,vec = np.linalg.eigh(rel.T @ rel / max(1,len(rel)))
    uv = (xy-origin) @ vec
    lo,hi = np.percentile(uv,[2,98],axis=0)
    length = hi[1]-lo[1]
    mid = .5*(hi[1]+lo[1])
    # Examine slices across the long dimension. Prefer the middle unless
    # an off-center slice has a substantially more graspable width.
    best = None
    for frac in (0.,-.18,.18,-.30,.30):
        u = mid+frac*length
        band = np.abs(uv[:,1]-u) <= max(.009,min(.019,.12*length))
        if band.sum() < max(5,min(24,.02*len(c))):
            continue
        a,b = np.percentile(uv[band,0],[3,97])
        width = b-a
        cost = max(0.,width-.071) + abs(frac)*.046
        if best is None or cost < best[0]:
            best = (cost,u,(a+b)*.5,width)
    if best is None:
        center = .5*(lo+hi)
        width = hi[0]-lo[0]
    else:
        center = np.array([best[2],best[1]])
        width = best[3]
    if attempt and width > .089:
        # On a broad hollow object, retry on one wall rather than spanning it.
        d = np.linalg.norm(uv-center,axis=1)
        if np.percentile(d,8) > .024:
            center[0] += .46*width
    pt = origin + vec @ center
    dist = np.linalg.norm(xy-pt,axis=1)
    local = c[dist<=.019]
    if len(local)<8:
        local = c[dist<=.033]
    top = float(np.percentile((local if len(local)>=8 else c)[:,2],90))
    h = max(.012,top-table)
    pinch = float(np.clip((.47 if attempt else .56)*h,.017 if attempt else .018,.105))
    tcp = np.array([pt[0],pt[1],table+pinch])
    ratio = float(vals[1]/max(1e-9,vals[0]))
    return tcp,vec[:,0],ratio,float(np.percentile(c[:,2],96))


def axes(q):
    w,x,y,z=q
    forward=np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])
    jaw=np.array([2*(x*y-w*z),1-2*(x*x+z*z)])
    return forward,jaw


def yaw(q,ang):
    w,x,y,z=q
    a=math.cos(ang*.5); b=math.sin(ang*.5)
    v=np.array([a*w-b*z,a*x-b*y,a*y+b*x,a*z+b*w])
    return v if v[0]>=0 else -v


def poses(robot, arm, tcp, minor, ratio, top, table, attempt):
    base=np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    base/=np.linalg.norm(base)
    _,jaw=axes(base)
    ang=math.atan2(minor[1],minor[0])-math.atan2(jaw[1],jaw[0])
    ang=(ang+math.pi*.5)%math.pi-math.pi*.5
    if ratio>=1.45:
        angles=[ang,ang-math.copysign(math.pi,ang),0.]
    elif attempt:
        angles=[ang if abs(ang)>.4 else math.copysign(.68,ang),0.]
    else:
        angles=[0.]
    options=[]
    seen=[]
    for i,a in enumerate(angles):
        if any(abs(a-old)<.06 for old in seen):
            continue
        seen.append(a)
        q=yaw(base,a)
        forward,_=axes(q)
        w=tcp-.145*forward
        pre=w.copy()
        pre[2]=max(table+.255,w[2]+.064,top+.032-.145*forward[2])
        quat=q.tolist()
        ik=robot.check_ik(arm,w.tolist(),quat,details=True,kinematic=True)
        if not ik['ok']:
            continue
        score=(3 if i==2 else 0)+.12*float(ik['joint_cost'])+.08*abs(a)
        options.append((score,w,pre,quat))
    return sorted(options,key=lambda t:t[0])


def execute(robot, data, attempt):
    c,table,_=data
    tcp,minor,ratio,top=geometry(c,table,attempt)
    arms=('left','right') if tcp[0]<=0 else ('right','left')
    for arm in arms:
        approached=False
        for _,w,pre,q in poses(robot,arm,tcp,minor,ratio,top,table,attempt):
            if robot.remaining_steps()<12:
                return 'budget',arm
            if not robot.move('approach',arm,pre.tolist(),q):
                continue
            approached=True
            robot.gripper(arm,1)
            if not robot.move('contact',arm,w.tolist(),q):
                continue
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8)
            robot.gripper(arm,0)
            desired=[max(w[2]+.146,table+.295),w[2]+.13,w[2]+.113]
            for z in desired:
                if robot.move('lift',arm,[float(w[0]),float(w[1]),float(z)],q,slow=True):
                    return 'lifted',arm
            return 'lift_plan_rejected',arm
        if approached:
            robot.retreat_home(arm)
    return 'no_grasp_route',None


def policy(robot,memory):
    data=detect(robot,False)
    if data is None:
        data=detect(robot,True)
    if data is None:
        return 'target_not_detected'
    original=float(np.percentile(data[0][:,2],85))
    for attempt in range(2):
        status,arm=execute(robot,data,attempt)
        if attempt or robot.remaining_steps()<42:
            return 'program_complete' if status=='lifted' else status
        new=detect(robot,True,data[2])
        if new is None or new[2]!=data[2]:
            return 'program_complete' if status=='lifted' else status
        if float(np.percentile(new[0][:,2],85))>original+.052:
            return 'program_complete'
        if arm is not None:
            robot.gripper(arm,1)
            robot.retreat_home(arm)
            after=detect(robot,True,data[2])
            if after is not None and after[2]==data[2]:
                new=after
        data=new
    return 'program_complete'
