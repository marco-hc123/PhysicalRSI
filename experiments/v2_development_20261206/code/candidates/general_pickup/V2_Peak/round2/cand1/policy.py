import math
import numpy as np
from collections import defaultdict


def words(s):
    return set(''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split())


def observe(robot, again, text):
    obs = robot.observe_3d(reobserve=again)
    best, rank = None, None
    for inst in obs['instances']:
        p = np.asarray(inst['cloud'], dtype=float)
        if p.ndim != 2 or p.shape[1] < 3:
            continue
        p = p[:, :3]
        p = p[np.all(np.isfinite(p), axis=1)]
        if len(p) < 3:
            continue
        name = words(inst.get('name', ''))
        cat = words(inst.get('category', ''))
        score = (len(text & (name | cat)), len(text & name))
        if best is None or score > rank:
            best, rank = p, score
    return best, float(obs['z_table'])


def component(p, table):
    pts = p[p[:, 2] > table + .004]
    if len(pts) < 24:
        return p
    cells = defaultdict(list)
    for i, cell in enumerate(np.floor(pts / .012).astype(int)):
        cells[tuple(cell)].append(i)
    dirs = [(i,j,k) for i in (-1,0,1) for j in (-1,0,1) for k in (-1,0,1) if i or j or k]
    largest = []
    while cells:
        key, ids = cells.popitem()
        stack = [key]
        while stack:
            x,y,z = stack.pop()
            for i,j,k in dirs:
                n = (x+i,y+j,z+k)
                ns = cells.pop(n, None)
                if ns is not None:
                    ids.extend(ns)
                    stack.append(n)
        if len(ids) > len(largest):
            largest = ids
    return pts[largest] if len(largest) >= 18 else pts


def frame(p):
    ctr = np.median(p[:, :2], axis=0)
    d = p[:, :2] - ctr
    _, axes = np.linalg.eigh(np.cov(d.T))
    a, b = axes[:, 1].copy(), axes[:, 0].copy()
    if a[np.argmax(abs(a))] < 0:
        a *= -1
    u, v = d @ a, d @ b
    lo, hi = np.percentile(u, [2,98])
    w = np.percentile(v,98) - np.percentile(v,2)
    return ctr,a,b,u,v,lo,max(.001,hi-lo),w


def local_top(p, site):
    dd = np.linalg.norm(p[:, :2]-site, axis=1)
    zs = p[dd <= .016,2]
    if len(zs) < 8:
        zs = p[np.argsort(dd)[:min(20,len(p))],2]
    return float(np.percentile(zs,90))


def rim_site(p, table, trial):
    top = np.percentile(p[:,2],98)
    lip = p[p[:,2] >= top-.024]
    center = (np.percentile(lip[:,:2],8,axis=0)+np.percentile(lip[:,:2],92,axis=0))*.5
    d = lip[:,:2]-center
    radial = np.percentile(np.linalg.norm(d,axis=1),55)
    pref = np.array([[0.,-1.],[-1.,.25],[1.,.4]])[trial%3]
    best = None
    for ang in np.linspace(-math.pi,math.pi,36,endpoint=False):
        n = np.array([math.cos(ang),math.sin(ang)])
        tangent = np.array([-n[1],n[0]])
        u, v = d@n, d@tangent
        seg = lip[(u>max(.007,.44*radial)) & (abs(v)<max(.008,.22*radial))]
        if len(seg)<4:
            continue
        high = np.percentile(seg[:,2],85)
        tip = seg[seg[:,2]>=high-.009]
        site = np.median(tip[:,:2],axis=0)
        rel = p[:,:2]-site
        off = abs(rel@n)
        block = (off>.024)&(off<.057)&(abs(rel@tangent)<.012)&(p[:,2]>high-.030)
        cost = .025*min(2.,np.count_nonzero(block)/max(5,len(seg))) + .55*abs(np.linalg.norm(site-center)-radial) + .7*(top-high) - .010*(pref@n)
        if best is None or cost < best[0]:
            best = (cost, np.r_[site,max(table+.009,high-(.018+.004*(trial%2)))],n)
    if best is None:
        return None
    return best[1], best[2]


def station(p, fr, mode, trial):
    ctr,a,b,u,v,lo,length,width = fr
    half = float(np.clip(.078*length,.008,.017))
    choices = []
    for f in np.linspace(.13,.87,23):
        s = lo + f*length
        seg = abs(u-s)<half
        vv = v[seg]
        if len(vv)<max(6,min(20,int(.018*len(u)))):
            continue
        low, high = np.percentile(vv,[5,95])
        w, mid = high-low, .5*(low+high)
        ww = [w]
        for shift in (-half,half):
            near = v[abs(u-s-shift)<half]
            if len(near)>=4:
                ww.append(np.percentile(near,95)-np.percentile(near,5))
        inside = np.mean(abs(vv-mid)<=max(.003,.32*w))
        if mode in ('solid','shell','upper'):
            goal = {'solid':.026,'shell':.039,'upper':.046}[mode]
            cost = .44*abs(w-goal) + 2.4*max(0.,w-.064) + .60*(max(ww)-min(ww))
            cost += .064*abs(f-.5) + (.080 if mode=='solid' else .019)*max(0.,.55-inside)
            if mode=='solid':
                cost -= .19*(np.percentile(p[seg,2],85)-np.median(p[:,2]))
        elif mode=='thin':
            cost = .35*abs(w-.016)+.25*(max(ww)-min(ww))+.028*abs(f-.5)+.008*max(0.,.45-inside)
        else:
            cost = max(w,.016)+.6*(max(ww)-w)+.017*abs(f-.5)
            cost += .9*max(0.,.012-w)+.022*max(0.,.45-inside)
        choices.append((cost,s,mid))
    if not choices:
        return ctr.copy()
    choices.sort()
    first = choices[0]
    alt = [c for c in choices if abs(c[1]-first[1])>min(.036,.13*length)]
    use = alt[0] if trial%2 and alt else first
    return ctr + a*use[1] + b*use[2]


def grasp(p, table, text, trial):
    fr = frame(p)
    ctr,a,b,u,v,lo,length,width = fr
    bottom,top = np.percentile(p[:,2],[2,98])
    h = top-bottom
    tool = length > 1.6*max(width,.006) and (h<.075 or length>.19)
    mode = 'shaft' if tool else 'basic'
    if h < .012 and top < table+.038:
        mode = 'thin'
    elif text & {'crimper','pliers','shears','tongs'}:
        mode = 'solid'
    elif text & {'trophy','goblet','chalice'} or (not tool and text & {'cup','bowl','mug'}):
        mode = 'rim'
    elif text & {'carton','box','brick'} and top-table>.060:
        mode = 'upper'
    elif text & {'shell','conch'}:
        mode = 'shell'
    elif not tool and trial and max(width,length)>.070:
        mode = 'shell'
    if mode in ('solid','rim','upper','shell'):
        p = component(p,table)
        top = np.percentile(p[:,2],98)
        if mode=='rim':
            res = rim_site(p,table,trial)
            if res is not None:
                return res[0],res[1],mode,top
            mode = 'upper'
        use = p
        if mode=='upper':
            roof = p[p[:,2]>=top-min(.033,max(.015,.25*(top-table)))]
            if len(roof)>=20:
                use = roof
        fr = frame(use)
        b = fr[2]
        site = station(use,fr,mode,trial)
        ztop = local_top(p,site)
        if mode=='upper':
            z = max(table+.016,ztop-(.022+.005*(trial%2)))
        elif mode=='solid':
            z = table+np.clip(.5*(ztop-table),.006,.030)-.001*(trial%2)
        else:
            z = table+np.clip(.37*(ztop-table),.008,.056)-.002*(trial%2)
        return np.r_[site,z],b,mode,top
    if mode=='basic' and trial==0:
        return np.r_[ctr,float(np.clip(np.median(p[:,2])-.025,.785,.835))],b,mode,top
    if mode=='thin':
        base = np.percentile(p[:,2],8)
        raised = p[p[:,2]>base+np.clip(.20*(top-base),.0006,.002)]
        if len(raised)>=12 and len(raised)>=.09*len(p) and trial!=3:
            p = raised
            fr = frame(p)
            b = fr[2]
    if mode=='basic':
        site = ctr.copy()
        seg = abs(u-(lo+.69*length))<.015
        if seg.sum()>=8:
            site += np.median(u[seg])*a+np.median(v[seg])*b
    else:
        site = station(p,fr,mode,trial)
    local = local_top(p,site)
    if mode=='thin':
        z = max(table+.001,min(table+.013,local-.0015))
    else:
        z = table+np.clip(.53*(local-table),.017,.10)-(.002 if trial else 0.)
    return np.r_[site,z],b,mode,top


def mul(q,r):
    a,b,c,d = q
    e,f,g,h = r
    return np.array([a*e-b*f-c*g-d*h,a*f+b*e+c*h-d*g,a*g-b*h+c*e+d*f,a*h+b*g-c*f+d*e])


def wrist(tcp,q):
    if q[0]<0:
        q = -q
    a,b,c,d = q
    axis = np.array([1-2*(c*c+d*d),2*(b*c+a*d),2*(b*d-a*c)])
    return tcp-.145*axis,q.tolist()


def pose(arm,tcp,minor,align,extra,tilt):
    q = np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    q /= np.linalg.norm(q)
    a,b,c,d = q
    ang = extra
    if align:
        ang += math.atan2(minor[1],minor[0])-math.atan2(1-2*(b*b+d*d),2*(b*c-a*d))
    q = mul([math.cos(ang/2),0.,0.,math.sin(ang/2)],q)
    if tilt:
        h = tcp[:2]-np.array([-.29 if arm=='left' else .29,-.46])
        h /= max(1e-6,np.linalg.norm(h))
        k = math.sin(tilt/2)
        q = mul([math.cos(tilt/2),h[1]*k,-h[0]*k,0.],q)
    return wrist(tcp,q)


def level_pose(tcp,minor,offset,pitch):
    yaw = math.atan2(minor[1],minor[0])-math.pi/2+offset
    t = (math.pi/2+pitch)*.5
    q = mul([math.cos(yaw/2),0.,0.,math.sin(yaw/2)],[math.cos(t),0.,math.sin(t),0.])
    return wrist(tcp,q)


def descend(robot,item,slow):
    arm, app, w, q = item
    if robot.remaining_steps()<16:
        return None
    if robot.move('approach',arm,app,q):
        robot.gripper(arm,1)
        if robot.move('contact',arm,w,q,slow=slow):
            return arm,w,q
        robot.retreat_home(arm)
    return None


def low_contact(robot,tcp,minor,trial):
    # Search heights as well as angles. A rejected near-table pose should
    # not exclude the same grasp just a few millimeters higher.
    arms = ('left','right') if tcp[0]<=0 else ('right','left')
    pi = math.pi
    dzs = [0.,.004,.008,.012,.016,.021,.028,.038,.050]
    for group in range(2):
        opts = []
        for ia,arm in enumerate(arms):
            poses = []
            if group==0:
                for yaw in [0.,pi]:
                    for tilt in [0.,.24]:
                        poses.append((*pose(arm,tcp,minor,True,yaw,tilt),.22*tilt))
                    for bend in [0.,-.22,.22]:
                        poses.append((*level_pose(tcp,minor,yaw,bend),.16*abs(bend)))
            else:
                for yaw in [.38,-.38,pi+.38,pi-.38,pi/2,-pi/2]:
                    for tilt in [0.,.40]:
                        poses.append((*pose(arm,tcp,minor,True,yaw,tilt),.14+.20*tilt))
                poses.append((*pose(arm,tcp,minor,False,0.,0.),.24))
            for w,q,pen in poses:
                app = w+np.array([0.,0.,.085])
                ap = robot.check_ik(arm,app,q,kinematic=True,details=True)
                if not ap['ok']:
                    app[2] -= .026
                    ap = robot.check_ik(arm,app,q,kinematic=True,details=True)
                if not ap['ok']:
                    continue
                for idx,dz in enumerate(dzs):
                    land = w+[0.,0.,dz]
                    co = robot.check_ik(arm,land,q,kinematic=True,details=True)
                    if co['ok']:
                        score = 90.*dz+pen+.12*ia+.18*(.6*co['joint_cost']+.4*ap['joint_cost'])
                        opts.append((score,arm,app,w,q,idx))
                        break
        for _,arm,app,w,q,idx in sorted(opts,key=lambda it:it[0])[:12]:
            ap = robot.check_ik(arm,app,q,details=True)
            if not ap['ok']:
                continue
            # The warm start at the hover sometimes permits a lower pose
            # than the initial kinematic test from home.
            levels = sorted(set([0., max(0.,dzs[idx]-.002)] + dzs[idx:]))
            for dz in levels:
                land = w+np.array([0.,0.,dz])
                co = robot.check_ik(arm,land,q,start=ap['end'],details=True)
                if not co['ok']:
                    continue
                down = None
                if dz>.002:
                    # A nearby reachable pose gives the local joint change
                    # corresponding to a small, level vertical adjustment.
                    up = robot.check_ik(arm,land+[0.,0.,.016],q,start=co['end'],details=True)
                    if up['ok']:
                        d = np.asarray(co['end'])-np.asarray(up['end'])
                        d = (d+pi)%(2*pi)-pi
                        if d.shape==(6,) and np.max(abs(d))<.34:
                            down = d/.016
                res = descend(robot,(arm,app,land,q),True)
                if res is not None:
                    return res, dz, down
                if robot.remaining_steps()<24:
                    return None
                break
    # Last resort: stage from the native arm orientation and let the move
    # planner solve the descent from the actual approach state.
    for arm in arms:
        w,q = pose(arm,tcp,minor,False,0.,0.)
        dz = .018 if trial%2==0 else .025
        land = w+[0.,0.,dz]
        res = descend(robot,(arm,land+[0.,0.,.065],land,q),True)
        if res is not None:
            return res,dz,None
    return None


def contact(robot,tcp,minor,mode,top,trial):
    arms = ('left','right') if tcp[0]<=0 else ('right','left')
    legacy = mode in ('basic','shaft')
    align = mode!='basic' or trial>0
    if not align:
        for arm in arms:
            w,q = pose(arm,tcp,minor,False,0.,0.)
            app = w.copy()
            app[2] = max(1.02,w[2]+.06)
            res = descend(robot,(arm,app,w,q),False)
            if res is not None:
                return res
    pi = math.pi
    fine = [0.,pi] if align else [0.,pi/2,-pi/2,pi]
    groups = [(fine,[0.,.32] if legacy else [0.,.16,.32])]
    if legacy:
        groups += [(fine,[.55,.72]),([.48,-.48,pi+.48,pi-.48],[.20,.53])]
    else:
        groups += [([.28,-.28,pi+.28,pi-.28],[.0,.24]),(fine,[.46,.60])]
    groups += [([pi/2,-pi/2],[0.,.50])]
    fallback = None
    for offsets,tilts in groups:
        options = []
        for ia,arm in enumerate(arms):
            for extra in offsets:
                for tilt in tilts:
                    w,q = pose(arm,tcp,minor,align,extra,tilt)
                    app = w.copy()
                    app[2] += (.065 if tilt<.5 else .05) if legacy else np.clip(top-tcp[2]+.048,.062,.145)
                    co = robot.check_ik(arm,w,q,details=True,kinematic=True)
                    if not co['ok']:
                        continue
                    ap = robot.check_ik(arm,app,q,details=True,kinematic=True)
                    if not ap['ok']:
                        continue
                    cost = .6*co['joint_cost']+.4*ap['joint_cost']+.45*ia+(.28 if legacy else 5.)*tilt
                    options.append((cost,(arm,app,w,q)))
        for _,item in sorted(options,key=lambda t:t[0])[:10]:
            arm,app,w,q = item
            ap = robot.check_ik(arm,app,q,details=True)
            if not ap['ok']:
                continue
            if fallback is None:
                fallback = item
            if robot.check_ik(arm,w,q,start=ap['end'],details=True)['ok']:
                res = descend(robot,item,not legacy)
                if res is not None:
                    return res
                if robot.remaining_steps()<22:
                    return None
    if fallback is not None and robot.remaining_steps()>=25:
        return descend(robot,fallback,not legacy)
    return None


def lift(robot,arm,w,q,slow):
    zs = list(dict.fromkeys(round(float(z),4) for z in [max(1.06,w[2]+.14),max(1.06,w[2]+.12),w[2]+.115]))
    inward = np.array([-.29 if arm=='left' else .29,-.46])-w[:2]
    inward /= max(.001,np.linalg.norm(inward))
    for back,z in [(0.,h) for h in zs]+[(.045,w[2]+.14),(.08,w[2]+.125)]:
        if robot.remaining_steps()<2:
            return
        xy = w[:2]+back*inward
        if robot.move('lift',arm,[*xy,z],q,slow=slow):
            if robot.opening(arm)>.025 and robot.remaining_steps()>8:
                robot.move('lift',arm,[*(xy+.035*inward),z+.05],q,slow=True)
            return


def policy(robot, memory):
    text = words(robot.instruction())
    last = None
    for trial in range(4):
        if robot.remaining_steps()<20:
            break
        p,table = observe(robot,trial>0,text)
        if p is None:
            p,table = observe(robot,True,text)
        if p is None:
            if last is None:
                continue
            p,table = last
        last = p,table
        tcp,minor,mode,top = grasp(p,table,text,trial)
        dz,down = 0.,None
        if mode=='thin' or (mode=='solid' and tcp[2]<table+.032):
            out = low_contact(robot,tcp,minor,trial)
            if out is None:
                continue
            res,dz,down = out
        else:
            res = contact(robot,tcp,minor,mode,top,trial)
        if res is None:
            continue
        arm,w,q = res
        shift = min(dz,.007+.003*min(trial,2))
        servo = w.copy()
        if down is None:
            servo[2] -= shift
        robot.preclose_servo(arm,servo,q,max_steps=min(8,max(1,robot.remaining_steps()-8)))
        if down is not None and shift>.001 and robot.remaining_steps()>16:
            n = int(math.ceil(shift/.0035))
            delta = np.clip(down*(shift/n),-.065,.065).tolist()
            for _ in range(n):
                robot.step_joint_delta(arm,delta)
        robot.gripper(arm,0)
        if (mode!='basic' or trial) and robot.remaining_steps()>16:
            robot.steady_close(arm)
        lift(robot,arm,w,q,mode not in ('basic','shaft'))
        if trial==3 or robot.remaining_steps()<36:
            break
        robot.gripper(arm,1)
        if not robot.retreat_home(arm):
            break
    return 'attempts_complete'
