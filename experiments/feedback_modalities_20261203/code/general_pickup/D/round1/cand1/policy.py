import math
import numpy as np


def unit(a):
    return a / max(float(np.linalg.norm(a)), 1.e-12)


def basis(arm):
    raw = [.613,-.3593,.6163,.3392] if arm == 'left' else [.3814,-.6197,.3785,.572]
    w,x,y,z = unit(np.array(raw))
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def quaternion(r):
    a,b,c = np.diag(r)
    sizes = [1+a+b+c,1+a-b-c,1-a+b-c,1-a-b+c]
    i = int(np.argmax(sizes))
    t = math.sqrt(max(1.e-12,sizes[i]))
    if i == 0:
        q = [t*t,r[2,1]-r[1,2],r[0,2]-r[2,0],r[1,0]-r[0,1]]
    elif i == 1:
        q = [r[2,1]-r[1,2],t*t,r[0,1]+r[1,0],r[0,2]+r[2,0]]
    elif i == 2:
        q = [r[0,2]-r[2,0],r[0,1]+r[1,0],t*t,r[1,2]+r[2,1]]
    else:
        q = [r[1,0]-r[0,1],r[0,2]+r[2,0],r[1,2]+r[2,1],t*t]
    q = unit(np.array(q))
    return (q if q[0] >= 0 else -q).tolist()


def yaw(r,angle):
    c,s = math.cos(angle),math.sin(angle)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]]) @ r


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()) - {'the','a','by','pick','up','cm','object','10'}


def acquire(robot, fresh):
    obs = robot.observe_3d(reobserve=fresh)
    instr = words(robot.instruction())
    valid = []
    for k,obj in enumerate(obs['instances']):
        p = np.asarray(obj['cloud'],dtype=float)
        if p.ndim != 2 or p.shape[1] < 3:
            continue
        p = p[np.all(np.isfinite(p[:,:3]),axis=1),:3]
        if len(p) < 3:
            continue
        tags = words(obj.get('name','')) | words(obj.get('category',''))
        valid.append((len(tags & instr),-k,p,tags))
    if not valid:
        return None
    _,_,p,tags = max(valid,key=lambda v:v[:2])
    table = float(obs['z_table'])
    if not np.isfinite(table):
        table = .765
    return p,table,instr | tags


def grasp_sites(p,table,tags,retry):
    xy = p[:,:2]
    m = xy.mean(0)
    v,e = np.linalg.eigh(np.cov((xy-m).T))
    side,along = e[:,0],e[:,1]
    u = (xy-m) @ along
    w = (xy-m) @ side
    lo,hi = np.percentile(u,[2,98])
    length = max(.001,float(hi-lo))
    aspect = math.sqrt(max(v[1],0)/max(v[0],1.e-9))
    tool = bool(tags & {'whisk','shovel','opener','brush','spoon','fork','spatula','screwdriver','wrench','hammer','pliers','ladle','tongs','handle','handled'})
    profile = tool or (aspect > 2.15 and length > .065)
    med = np.median(xy,axis=0)
    oldz = float(np.clip(np.median(p[:,2])-.025,.785,.835))
    sites = []
    def local_z(pt):
        dist = np.linalg.norm(xy-pt,axis=1)
        ix = dist <= .014
        if ix.sum() < 5:
            ix = np.argsort(dist)[:min(12,len(dist))]
        top = float(np.percentile(p[ix,2],85))
        h = max(0.,top-table)
        return table + max(.010,min(.55*h,max(.010,h-.004)))
    if not profile and not retry:
        sites.append((med,oldz,False))
    candidates = []
    half = min(.017,max(.006,.082*length))
    for f in np.linspace(.17,.83,17):
        s = lo+f*length
        cut = abs(u-s) <= half
        if cut.sum() < 4:
            continue
        a,b = np.percentile(w[cut],[5,95])
        mid = (a+b)*.5
        width = b-a
        # Penalize both tapering sections and slices containing primarily empty space.
        widths = []
        for portion in (cut & (u<s),cut & (u>=s)):
            if portion.sum() >= 3:
                widths.append(float(np.ptp(np.percentile(w[portion],[5,95]))))
        taper = abs(widths[0]-widths[-1]) if widths else 0.
        count = np.histogram2d(u[cut],w[cut],bins=(4,5),range=((s-half,s+half),(a-1.e-6,b+1.e-6)))[0]
        fill = np.mean(count > 0)
        pt = m+s*along+mid*side
        cost = width + .55*taper + 1.3*max(0.,.012-width) + .020*(1-fill) + min(.030,.22*length)*abs(f-.5)
        candidates.append((cost,pt))
    if profile:
        for _,pt in sorted(candidates,key=lambda x:x[0]):
            if all(np.linalg.norm(pt-entry[0]) > min(.028,.16*length) for entry in sites):
                sites.append((pt,local_z(pt),True))
                if len(sites) >= 3:
                    break
        if retry and len(sites) > 1:
            sites[0],sites[1] = sites[1],sites[0]
    sites.append((med,local_z(med),aspect>1.25))
    if profile:
        sites.append((med,oldz,False))
    return [(np.array([pt[0],pt[1],z]),aligned) for pt,z,aligned in sites],side


def orientations(arm,side,aligned,mode):
    base = basis(arm)
    d = math.atan2(side[1],side[0])-math.atan2(base[1,1],base[0,1])
    if mode == 0:
        return [yaw(base,d),yaw(base,d+math.pi)] if aligned else [base]
    if mode == 1:
        return [base,yaw(base,math.pi)] if aligned else [yaw(base,d),yaw(base,d+math.pi)]
    if mode == 2:
        return [yaw(base,d+a) for a in (.40,-.40,math.pi+.40,math.pi-.40)]
    # Offset the wrist back from a hard-to-reach contact without moving the fingertip goal.
    sign = 1. if arm == 'left' else -1.
    out = []
    for y in (.30,-.30):
        down = unit(np.array([.25*sign,y,-1.]))
        flat = np.r_[side,0.]
        across = unit(flat-down*np.dot(flat,down))
        for ax in (across,-across):
            out.append(np.column_stack((down,ax,np.cross(down,ax))))
    return out


def execute(robot,arm,wrist,q,lifts):
    robot.preclose_servo(arm,wrist.tolist(),q,max_steps=8)
    robot.gripper(arm,0)
    for z in lifts:
        if robot.move('lift',arm,[float(wrist[0]),float(wrist[1]),float(z)],q):
            return True
    return False


def attempt(robot,sites,side,first):
    moved = None
    for mode,idx in ([(0,i) for i in range(len(sites))] + [(k,i) for k in (1,2,3) for i in range(min(2,len(sites)))]):
        tcp,aligned = sites[idx]
        pref = 'left' if tcp[0]<=0 else 'right'
        arms = (pref,'right' if pref=='left' else 'left')
        baseline = first and mode==0 and idx==0 and not aligned
        for arm in arms:
            if robot.remaining_steps() < 12:
                return moved,False
            options = []
            for r in orientations(arm,side,aligned,mode):
                wrist = tcp-.145*r[:,0]
                q = quaternion(r)
                if baseline:
                    options.append((0.,wrist,q))
                else:
                    test = robot.check_ik(arm,wrist.tolist(),q,details=True,kinematic=True)
                    if test['ok']:
                        options.append((float(test['joint_cost']),wrist,q))
            for _,wrist,q in sorted(options,key=lambda x:x[0]):
                wz = float(wrist[2])
                heights = [max(1.02,wz+.06)]
                if not baseline:
                    heights.append(wz+.048)
                lifts = list(dict.fromkeys(round(h,4) for h in (max(1.06,wz+.145),max(1.06,wz+.12),wz+.116) if h>wz+.105))
                for az in heights:
                    above = [float(wrist[0]),float(wrist[1]),az]
                    if not baseline:
                        plan = robot.check_ik(arm,above,q,details=True)
                        if not plan['ok']:
                            continue
                        if not robot.check_ik(arm,wrist.tolist(),q,start=plan['end'],details=True)['ok']:
                            continue
                    if moved is not None and moved != arm:
                        robot.retreat_home(moved)
                        moved = None
                    if not robot.move('approach',arm,above,q):
                        continue
                    moved = arm
                    robot.gripper(arm,1)
                    if robot.move('contact',arm,wrist.tolist(),q):
                        return arm,execute(robot,arm,wrist,q,lifts)
                    if robot.remaining_steps() < 18:
                        return arm,False
    return moved,False


def policy(robot,memory):
    obs = acquire(robot,False)
    if obs is None:
        obs = acquire(robot,True)
    if obs is None:
        return 'target_not_detected'
    for i in range(2):
        p,table,tags = obs
        sites,side = grasp_sites(p,table,tags,i>0)
        arm,lifted = attempt(robot,sites,side,i==0)
        if i==1 or arm is None or robot.remaining_steps() < 64:
            return 'program_complete' if lifted else 'plans_rejected'
        # A successful lift terminates natively. If still running, clear the view before retargeting.
        robot.gripper(arm,1)
        if not robot.retreat_home(arm) or robot.remaining_steps()<42:
            return 'program_complete' if lifted else 'retry_budget_exhausted'
        obs = acquire(robot,True)
        if obs is None:
            return 'target_not_detected'
    return 'program_complete'
