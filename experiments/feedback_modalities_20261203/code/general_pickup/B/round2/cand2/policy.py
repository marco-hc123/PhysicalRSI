import math
import numpy as np


def tokens(text):
    return set(''.join(c if c.isalnum() else ' ' for c in str(text).lower()).split()) - {'the','a','an','by','up','pick','cm','10','object'}


def perceive(robot, refresh):
    obs = robot.observe_3d(reobserve=refresh)
    words = tokens(robot.instruction())
    best = None
    for obj in obs.get('instances', []):
        c = np.asarray(obj.get('cloud', []), dtype=float)
        if c.ndim != 2 or c.shape[1] < 3:
            continue
        c = c[:, :3]
        c = c[np.isfinite(c).all(axis=1)]
        if not len(c):
            continue
        name = tokens(obj.get('name',''))
        cat = tokens(obj.get('category',''))
        score = (len(words & (name | cat)), len(words & name))
        if best is None or score > best[0]:
            best = (score, c)
    if best is None:
        return None
    return best[1], float(obs['z_table'])


def unit(q):
    a = np.asarray(q, dtype=float)
    return a / np.linalg.norm(a)


def basequat(arm):
    return unit([.613,-.3593,.6163,.3392] if arm == 'left' else [.3814,-.6197,.3785,.572])


def yawed(q, a):
    w,x,y,z = q
    c,s = math.cos(a/2), math.sin(a/2)
    return unit([c*w-s*z,c*x-s*y,c*y+s*x,c*z+s*w])


def axis_x(q):
    w,x,y,z = q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])


def jaw_angle(q):
    w,x,y,z = q
    return math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))


def sites(cloud, table):
    xy = cloud[:,:2]
    ctr = np.median(xy,axis=0)
    off = xy-xy.mean(axis=0)
    val, vec = np.linalg.eigh(off.T @ off / max(1,len(xy)))
    major, minor = vec[:,1], vec[:,0]
    u,v = (xy-ctr) @ major, (xy-ctr) @ minor
    lo,hi = np.percentile(u,[2,98])
    length = max(.001,hi-lo)
    zlo,zhi = np.percentile(cloud[:,2],[3,97])
    thin = zhi-zlo < .016
    long = length > .055 and val[1] > 2.25*max(1e-8,val[0]) and zhi-zlo < .85*length
    compact = not long and not thin
    angle = math.atan2(minor[1],minor[0])
    original = (ctr, float(np.clip(np.median(cloud[:,2])-.025,.785,.835)), angle)
    band = float(np.clip(.085*length,.007,.017))
    choices = []
    for f in (.50,.42,.58,.34,.66,.26,.74,.18,.82):
        pos = lo+f*length
        mask = np.abs(u-pos) <= band
        if mask.sum() < max(5,min(18,len(u)//45)):
            continue
        vl,vh = np.percentile(v[mask],[6,94])
        vm = .5*(vl+vh)
        width = max(.002,vh-vl)
        um = np.median(u[mask])
        center = ctr + um*major + vm*minor
        top = float(np.percentile(cloud[mask,2],88))
        floor = min(table,top)
        depth = max(floor+(.005 if thin else .010),top-float(np.clip(.40*width,.004,.019)))
        before = mask & (u < um)
        after = mask & (u >= um)
        slope = 0.
        if before.sum() >= 5 and after.sum() >= 5:
            slope = float(np.clip((np.median(v[after])-np.median(v[before]))/max(.003,np.median(u[after])-np.median(u[before])),-.55,.55))
        tangent = major + slope*minor
        cross = math.atan2(tangent[0],-tangent[1])
        nearest = np.min(np.linalg.norm(xy-center,axis=1))
        score = 1.7*max(0.,width-.031)/.030 + .30*abs(width-.023)/.023 + .95*abs(f-.5) + max(0.,nearest-.007)/.011
        score += .20*max(0.,.019-(top-floor))/.019
        choices.append((score,(center,float(depth),cross)))
    ordered = []
    for _,p in sorted(choices,key=lambda a:a[0]):
        if all(np.linalg.norm(p[0]-a[0]) > max(.012 if thin else .014,.125*length) for a in ordered):
            ordered.append(p)
    if not ordered:
        ordered.append((ctr, float(max(min(table,zhi)+.005,zhi-.004)),angle) if thin else original)
    return original, ordered, compact, thin


def hover(w, legacy=False, low=False):
    z = w[2]+(.048 if low else .078)
    if legacy:
        z = max(1.02,w[2]+.06)
    return [float(w[0]),float(w[1]),float(z)]


def inclined(robot, points, arms, trial, thin):
    # Rotation about the horizontal closing axis displaces the wrist by many
    # centimeters without changing the chosen pair of opposing contact sides.
    # Index, tilt from vertically down in degrees, jaw skew, staging height.
    families = [(0,32,0,.009),(0,48,0,.011),(0,46,24,.012),(0,46,-24,.012),
                (1,44,0,.012),(0,60,0,.016),(0,55,50,.015),(0,55,-50,.015),
                (2,35,0,.010),(0,58,86,.018),(1,60,28,.015),(1,60,-28,.015),
                (0,15,0,.018),(0,0,0,.021)]
    if trial == 1:
        families = [families[1],families[3],families[2]] + families[4:] + families[:1]
    elif trial >= 2:
        families = families[4:]+families[:4]
    backup = None
    for idx,tilt,skew,stage in families:
        xy,z,ang = points[idx % len(points)]
        z += (0. if trial == 0 else (-.002 if trial == 1 else .002)) if thin else 0.
        batch = []
        for flip in (0.,math.pi):
            yaw = ang + math.radians(skew) + flip - math.pi/2
            for sign in ((1,-1) if tilt else (1,)):
                pitch = math.radians(90+sign*tilt)
                q = yawed([math.cos(pitch/2),0.,math.sin(pitch/2),0.],yaw).tolist()
                axis = axis_x(q)
                w = np.r_[xy,z]-.145*axis
                c = w+np.array([0.,0.,stage])
                for pref,arm in enumerate(arms):
                    ik = robot.check_ik(arm,c.tolist(),q,kinematic=True,details=True)
                    if ik['ok']:
                        batch.append((float(ik['joint_cost'])+.08*pref,arm,w,c,q,axis))
        for _,arm,w,c,q,axis in sorted(batch,key=lambda a:a[0]):
            for dz,back in ((.048,.018),(.027,.008)):
                h = c + np.array([-back*axis[0],-back*axis[1],dz])
                route = robot.check_ik(arm,h.tolist(),q,details=True)
                if not route['ok']:
                    continue
                if robot.check_ik(arm,c.tolist(),q,start=route['end'],details=True)['ok']:
                    if robot.move('approach',arm,h.tolist(),q):
                        return arm,w,c,q,'inclined'
                elif backup is None:
                    # A higher staging point may be reachable even when the
                    # nominal contact route from hover has no planner solution.
                    raised = c + np.array([0.,0.,.009])
                    if robot.check_ik(arm,raised.tolist(),q,start=route['end'],details=True)['ok']:
                        backup = (arm,w,raised,q,h)
        if backup is not None and not batch:
            arm,w,c,q,h = backup
            backup = None
            if robot.move('approach',arm,h.tolist(),q):
                return arm,w,c,q,'inclined'
    if backup is not None:
        arm,w,c,q,h = backup
        if robot.move('approach',arm,h.tolist(),q):
            return arm,w,c,q,'inclined'
    return None


def prepare(robot, original, candidates, compact, thin, trial):
    center,depth,_ = original
    arms = ('left','right') if center[0] <= 0 else ('right','left')
    if compact and trial == 0:
        for arm in arms:
            q = basequat(arm)
            w = np.r_[center,depth]-.145*axis_x(q)
            h = hover(w,True)
            if robot.check_ik(arm,h,q.tolist()) and robot.move('approach',arm,h,q.tolist()):
                return arm,w,w,q.tolist(),'legacy'
    first = (max(0,trial-1) if compact else trial) % len(candidates)
    points = candidates[first:]+candidates[:first]
    if thin:
        result = inclined(robot,points,arms,trial,True)
        if result is not None:
            return result
    families = [(0,0.,0.,False),(0,0.,.010,True),(0,.35,0.,True),(0,-.35,.006,False),(1,0.,0.,False),(1,0.,.010,True),(0,.78,.008,True),(0,-.78,.008,True),(2,0.,.008,True),(0,1.50,.013,True)]
    backup = []
    for idx,offset,extra,low in families:
        xy,z,ang = points[idx % len(points)]
        batch = []
        for pref,arm in enumerate(arms):
            for flip in (0.,math.pi):
                ref = unit([1,0,1,0]) if extra == 0 else basequat(arm)
                q = yawed(ref,ang+flip+offset-jaw_angle(ref))
                wrist = np.r_[xy,z]-.145*axis_x(q)
                contact = wrist+np.array([0.,0.,extra])
                ik = robot.check_ik(arm,contact.tolist(),q.tolist(),kinematic=True,details=True)
                if ik['ok']:
                    batch.append((float(ik['joint_cost'])+.10*pref,arm,wrist,contact,q.tolist()))
        for _,arm,w,c,q in sorted(batch,key=lambda b:b[0]):
            h = hover(c,low=low)
            route = robot.check_ik(arm,h,q,details=True)
            if not route['ok']:
                continue
            if len(backup) < 3:
                backup.append((arm,w,c,q,h))
            if not robot.check_ik(arm,c.tolist(),q,start=route['end'],details=True)['ok']:
                continue
            if robot.move('approach',arm,h,q):
                return arm,w,c,q,'vertical'
    for arm,w,c,q,h in backup:
        if robot.move('approach',arm,h,q):
            return arm,w,c,q,'vertical'
    if not thin:
        return inclined(robot,points,arms,trial,False)
    return None


def lift(robot, arm, w, q, mode):
    if mode == 'legacy':
        heights = [max(1.06,w[2]+.14),max(1.06,w[2]+.12),1.06]
    else:
        heights = [w[2]+.164,w[2]+.144,w[2]+.122]
    for z in dict.fromkeys(round(float(h),4) for h in heights if h>w[2]+.104):
        if robot.remaining_steps() < 2:
            return
        if robot.move('lift',arm,[float(w[0]),float(w[1]),z],q,slow=mode!='legacy'):
            if robot.opening(arm) > .04 and robot.remaining_steps() > 8:
                if not robot.move('lift',arm,[float(w[0]),float(w[1]),float(w[2]+.207)],q,slow=True) and mode == 'inclined':
                    a = axis_x(q)
                    robot.move('lift',arm,(w+np.array([-.055*a[0],-.055*a[1],.194])).tolist(),q,slow=True)
            return
    if robot.remaining_steps() < 5:
        return
    # Pull back while rising when the vertical line terminates outside reach.
    d = np.array([(-.32 if arm == 'left' else .32)-w[0],-.44-w[1]])
    d = d/max(.001,np.linalg.norm(d))
    for back,dz in ((.046,.144),(.080,.121),(.055,.060)):
        p = w+np.r_[back*d,dz]
        if robot.remaining_steps() < 3:
            return
        if robot.move('lift',arm,p.tolist(),q,slow=True):
            if robot.remaining_steps() > 5:
                robot.move('lift',arm,(w+np.r_[.11*d,.178]).tolist(),q,slow=True)
            return


def policy(robot, memory):
    view = perceive(robot,False)
    if view is None:
        view = perceive(robot,True)
    if view is None:
        return 'target_not_detected'
    for trial in range(3):
        original,choices,compact,thin = sites(*view)
        plan = prepare(robot,original,choices,compact,thin,trial)
        if plan is None:
            if trial == 0 and robot.remaining_steps() > 55:
                update = perceive(robot,True)
                if update is not None:
                    view = update
                    continue
            return 'approach_plans_rejected'
        arm,w,c,q,mode = plan
        robot.gripper(arm,1)
        made_contact = robot.move('contact',arm,c.tolist(),q)
        if not made_contact and mode == 'inclined' and robot.remaining_steps() > 30:
            raised = c+np.array([0.,0.,.009])
            made_contact = robot.move('contact',arm,raised.tolist(),q,slow=True)
            if made_contact:
                c = raised
        if made_contact:
            robot.preclose_servo(arm,w.tolist(),q,max_steps={'legacy':8,'vertical':11,'inclined':14}[mode])
            robot.gripper(arm,0)
            if mode != 'legacy' and robot.remaining_steps() > 24:
                robot.steady_close(arm)
            lift(robot,arm,w,q,mode)
        if trial == 2 or robot.remaining_steps() < 42:
            return 'attempt_complete'
        if made_contact and robot.opening(arm) > .04:
            robot.move('contact',arm,c.tolist(),q,slow=True)
        robot.gripper(arm,1)
        robot.retreat_home(arm)
        if robot.remaining_steps() < 30:
            return 'retry_budget_exhausted'
        update = perceive(robot,True)
        if update is None:
            return 'target_not_redetected'
        view = update
    return 'attempt_complete'
