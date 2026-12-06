import math
import numpy as np


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()) - {'the','a','an','pick','up','lift','by','cm','10','object'}


def find_object(obs, instruction):
    items = []
    for obj in obs['instances']:
        cloud = np.asarray(obj['cloud'], dtype=float)
        if cloud.ndim == 2 and cloud.shape[1] >= 3:
            cloud = cloud[:, :3]
            cloud = cloud[np.isfinite(cloud).all(axis=1)]
            if len(cloud):
                items.append((obj, cloud))
    if not items:
        return None
    labels = [words(o.get('name','')) | words(o.get('category','')) for o, _ in items]
    wanted = words(instruction)
    def score(i):
        return sum(1.0 / sum(w in lab for lab in labels) for w in labels[i] & wanted)
    return items[max(range(len(items)), key=score)][1]


def rotation(q):
    w,x,y,z = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)], [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)], [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def quat(R):
    m = np.array([1+np.trace(R), 1+2*R[0,0]-np.trace(R), 1+2*R[1,1]-np.trace(R), 1+2*R[2,2]-np.trace(R)])
    i = int(np.argmax(m))
    a = .5 * math.sqrt(max(m[i], 1e-12))
    s = 4*a
    if i == 0:
        q = [a,(R[2,1]-R[1,2])/s,(R[0,2]-R[2,0])/s,(R[1,0]-R[0,1])/s]
    elif i == 1:
        q = [(R[2,1]-R[1,2])/s,a,(R[0,1]+R[1,0])/s,(R[0,2]+R[2,0])/s]
    elif i == 2:
        q = [(R[0,2]-R[2,0])/s,(R[0,1]+R[1,0])/s,a,(R[1,2]+R[2,1])/s]
    else:
        q = [(R[1,0]-R[0,1])/s,(R[0,2]+R[2,0])/s,(R[1,2]+R[2,1])/s,a]
    q = np.array(q) / np.linalg.norm(q)
    return (q if q[0] >= 0 else -q).tolist()


def geometry(cloud, table, attempt):
    xy = cloud[:, :2]
    origin = xy.mean(axis=0)
    _, vec = np.linalg.eigh((xy-origin).T @ (xy-origin))
    u, v = vec[:,1], vec[:,0]
    t, b = (xy-origin) @ u, (xy-origin) @ v
    lo, hi = np.percentile(t, [1,99])
    length = hi-lo
    width = np.percentile(b,98)-np.percentile(b,2)
    elongated = length > .145 and length > 1.65 * width
    thin = np.percentile(cloud[:,2],95)-np.percentile(cloud[:,2],5) < .012
    center = np.median(xy, axis=0)
    if elongated:
        # Compare physical slices of equal thickness; raw point counts alone favor broad blades.
        sections = []
        h = float(np.clip(.052*length,.008,.016))
        for f in np.linspace(.14,.86,25):
            s = lo + f*length
            widths, mids, counts = [], [], []
            for d in (-h,0,h):
                row = abs(t-(s+d)) <= h
                if row.sum() < 5:
                    break
                l,r = np.percentile(b[row], [5,95])
                widths.append(r-l)
                mids.append((r+l)*.5)
                counts.append(int(row.sum()))
            if len(widths) != 3:
                continue
            w = max(widths)
            cost = max(w,.015) + .55*(w-min(widths)) + .35*(max(mids)-min(mids)) + .027*abs(f-.50) + .016/math.sqrt(min(counts))
            sections.append((cost, s, mids[1]))
        if sections:
            sections.sort()
            best = sections[0]
            if attempt % 2:
                other = [a for a in sections if abs(a[1]-best[1]) > min(.04,.13*length) and a[0] < best[0]+.025]
                if other:
                    best = other[0]
            center = origin + u*best[1] + v*best[2]
    if thin and not elongated:
        s = .5*(lo+hi) + (0 if not attempt else .13*length)
        row = abs(t-s) < max(.008,.13*length)
        if row.sum() >= 5:
            center = origin + s*u + np.mean(np.percentile(b[row],[8,92]))*v
    traditional = not (elongated or thin)
    z = float(np.clip(np.median(cloud[:,2])-.025,.785,.835))
    if not traditional or attempt:
        dist = np.linalg.norm(xy-center,axis=1)
        near = dist <= max(.017,np.percentile(dist,min(100,100*min(15,len(dist))/len(dist))))
        top = float(np.percentile(cloud[near,2],88))
        z = table + float(np.clip(.55*(top-table), .009 if thin else .013, .082))
        if attempt:
            z = max(table+.007,z-.004)
    return np.r_[center,z], v, traditional, length > 1.4*max(width,.001)


def pose(arm,tcp,minor,aligned,flip,yaw,tilt):
    R = rotation([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    a = yaw
    if aligned:
        a += math.atan2(minor[1],minor[0])-math.atan2(R[1,1],R[0,1])
        a = (a+math.pi/2)%math.pi-math.pi/2
    a += flip*math.pi
    c,s = math.cos(a),math.sin(a)
    R = np.array([[c,-s,0],[s,c,0],[0,0,1]]) @ R
    if tilt:
        # Point the tool outward, moving the wrist back towards the shoulder.
        d = np.array([tcp[0]-(-.31 if arm=='left' else .31), tcp[1]+.40])
        d /= max(1e-9,np.linalg.norm(d))
        k = np.array([d[1],-d[0],0.])
        K = np.array([[0.,0.,k[1]],[0.,0.,-k[0]],[-k[1],k[0],0.]])
        R = (np.eye(3)+math.sin(tilt)*K+(1-math.cos(tilt))*(K@K)) @ R
    wrist = tcp-.145*R[:,0]
    return wrist,quat(R)


def get_contact(robot,tcp,minor,traditional,anis,attempt):
    arms = ('left','right') if tcp[0]<=0 else ('right','left')
    align = anis and (not traditional or attempt>0)
    # The first compact pose is unchanged. Low and tilted alternatives are for reach failures.
    modes = [(align,0,0,0,0),(align,1,0,0,1),(align,0,0,.28,1),(align,1,0,.28,1),(False,0,0,0,1),(False,0,0,.40,1),(align,0,.38,.36,1),(align,1,-.38,.36,1),(False,0,1.1,.48,1),(False,0,-1.1,.48,1),(False,1,0,.5,1)]
    for aligned,flip,yaw,tilt,low in modes:
        for arm in arms:
            if robot.remaining_steps() < 12:
                return None
            wrist,q = pose(arm,tcp,minor,aligned,flip,yaw,tilt)
            height = wrist[2]+.052 if low else max(1.02,wrist[2]+.06)
            app = [float(wrist[0]),float(wrist[1]),float(height)]
            pos = wrist.tolist()
            original = traditional and attempt==0 and not low
            if not original:
                if not robot.check_ik(arm,pos,q,details=True,kinematic=True)['ok']:
                    continue
                route = robot.check_ik(arm,app,q,details=True)
                if not route['ok'] or not robot.check_ik(arm,pos,q,start=route['end']):
                    continue
            if not robot.move('approach',arm,app,q):
                continue
            robot.gripper(arm,1)
            if robot.move('contact',arm,pos,q):
                return arm,wrist,q
    return None


def policy(robot,memory):
    instruction = robot.instruction()
    for attempt in range(3):
        obs = robot.observe_3d(reobserve=True) if attempt else robot.observe_3d()
        cloud = find_object(obs,instruction)
        if cloud is None:
            if attempt==0:
                continue
            return 'target_not_detected'
        tcp,minor,traditional,anis = geometry(cloud,float(obs['z_table']),attempt)
        result = get_contact(robot,tcp,minor,traditional,anis,attempt)
        if result is None:
            if robot.remaining_steps()>45 and attempt==0:
                continue
            return 'no_contact_route'
        arm,wrist,q = result
        robot.preclose_servo(arm,wrist.tolist(),q,max_steps=8)
        robot.gripper(arm,0)
        if not traditional and robot.remaining_steps()>30:
            robot.steady_close(arm)
        z = wrist[2]
        lifts = [max(1.06,z+(.14 if traditional else .163)),max(1.06,z+.12),1.06,z+.114]
        moved = False
        for h in dict.fromkeys(round(float(v),4) for v in lifts if v>z+.105):
            if robot.move('lift',arm,[float(wrist[0]),float(wrist[1]),h],q):
                moved = True
                break
        if (not moved or robot.opening(arm)>.045) and robot.remaining_steps()>12:
            # Raise a little farther and inwards if a straight lift was marginal.
            home_x = -.31 if arm=='left' else .31
            robot.move('lift',arm,[float(wrist[0]+.14*(home_x-wrist[0])),float(wrist[1]-.035),float(z+.18)],q)
        if attempt==2 or robot.remaining_steps()<45:
            return 'lift_attempted'
        robot.gripper(arm,1)
        robot.retreat_home(arm)
        if robot.remaining_steps()<32:
            return 'insufficient_regrasp_budget'
    return 'attempts_exhausted'
