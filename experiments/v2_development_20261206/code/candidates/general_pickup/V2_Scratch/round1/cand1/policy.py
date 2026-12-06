import math
import numpy as np

def unit(v):
    v = np.asarray(v, dtype=float)
    return v / max(float(np.linalg.norm(v)), 1e-12)

def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()

def select_instance(instances, text):
    wanted = set(words(text)) - {'pick','up','the','by','cm','10','a','object'}
    def score(obj):
        name = words(obj.get('name',''))
        cat = words(obj.get('category',''))
        return 2 * len(wanted.intersection(name)) + len(wanted.intersection(cat))
    valid = [o for o in instances if o.get('cloud') is not None and len(o['cloud']) >= 3]
    return max(valid, key=score) if valid else None

def connected(c):
    # Remove isolated depth returns without requiring that a handle be densely sampled.
    ij = np.floor(c[:,:2] / .010).astype(int)
    cells, idx, counts = np.unique(ij, axis=0, return_inverse=True, return_counts=True)
    ids = {tuple(cell):i for i,cell in enumerate(cells)}
    seen = set(); best = []; best_n = 0
    for i in range(len(cells)):
        if i in seen:
            continue
        group = [i]; seen.add(i)
        for k in group:
            x,y = cells[k]
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    j = ids.get((x+dx,y+dy))
                    if j is not None and j not in seen:
                        seen.add(j); group.append(j)
        n = int(counts[group].sum())
        if n > best_n:
            best, best_n = group,n
    if best_n >= max(20,.30*len(c)):
        return c[np.isin(idx,best)]
    return c

def axes(xy):
    center = xy.mean(axis=0)
    _,v = np.linalg.eigh((xy-center).T @ (xy-center))
    return center, v[:,1], v[:,0]

def candidates(raw, table, text):
    lex = set(words(text))
    def has(s):
        return bool(lex.intersection(s.split()))
    tool = has('handled handle whisk spatula shovel spoon fork pan saucepan skillet hammer brush screwdriver ladle racket paddle knife wrench scoop toothbrush')
    pan = has('pan saucepan skillet ladle')
    rim = has('cup trophy bowl mug goblet glass vase pot bucket pan saucepan skillet')
    legacy = has('figurine donut doughnut crimper')
    c = raw[(raw[:,2] >= table-.012) & (raw[:,2] < table+.55)]
    if len(c) < 15:
        c = raw
    c = connected(c)
    zhigh = np.percentile(c[:,2],96)
    raised = c[c[:,2] > table+.005]
    if zhigh > table+.030 and len(raised) >= .40*len(c) and len(raised) >= 24:
        c = connected(raised)
    if len(c) >= 60:
        # Equalize sampling across visible surfaces for footprint estimation.
        grid = np.floor(c / [.004,.004,.007]).astype(int)
        _, ids = np.unique(grid,axis=0,return_index=True)
        if len(ids) >= 35:
            g = c[ids]
        else:
            g = c
    else:
        g = c
    center,L,N = axes(g[:,:2]); uv = (g[:,:2]-center) @ np.column_stack((L,N))
    length,width = np.percentile(uv,98,axis=0) - np.percentile(uv,2,axis=0)
    tall = np.percentile(c[:,2],94)-table
    result = []
    def add(loss,xy,z,normal,kind):
        tcp = np.array([xy[0],xy[1],z],dtype=float)
        if not np.all(np.isfinite(tcp)):
            return
        d = np.linalg.norm(c[:,:2]-xy,axis=1)
        around = c[d<.065,2]
        clear_z = float(np.percentile(around,97)) if len(around) >= 5 else float(z+.015)
        result.append((float(loss),tcp,None if normal is None else unit(normal),kind,clear_z))
    med = np.median(raw,axis=0)
    compact = not tool and not rim and length < .125 and width < .085 and tall < .12
    priority = -2.0 if legacy else (.02 if compact and width > .035 and length < 1.6*max(.01,width) else .64)
    add(priority,med[:2],np.clip(med[2]-.025,.785,.835),None,'original')
    def sections(points,bias,kind):
        xy = points[:,:2]
        origin,along,across = axes(xy)
        a = (xy-origin) @ along; b = (xy-origin) @ across
        lo,hi = np.percentile(a,[1.5,98.5]); size = hi-lo
        if size < .012:
            return
        band = np.clip(size*.09,.008,.017)
        def section(at):
            mask = np.abs(a-at)<=band
            if mask.sum() < 4:
                return None
            bl,bh = np.percentile(b[mask],[4,96]); return (bl+bh)*.5,bh-bl,mask
        for f in (.50,.42,.58,.33,.67,.24,.76,.16,.84,.11,.89):
            at = lo+f*size; sec = section(at)
            if sec is None:
                continue
            mid,w,mask = sec
            left = section(at-band); right = section(at+band)
            if left is None or right is None:
                continue
            slope = np.clip((right[0]-left[0])/(2*band),-.75,.75)
            norm = unit(across-slope*along)
            xy0 = origin+at*along+mid*across
            close = np.linalg.norm(c[:,:2]-xy0,axis=1) < np.clip(w*.55,.018,.037)
            near = points[mask,2]
            top = np.percentile(c[close,2],89) if close.sum() >= 7 else np.percentile(near,85)
            if kind == 'crown':
                top = max(top,np.percentile(near,75))
            # Use local surface height: a suspended handle need not be near the tabletop.
            z = max(table+.013,top-np.clip(.009+.24*w,.012,.031))
            if tall < .013:
                z = max(table+.009,min(z,top+.004))
            loss = bias + 6.5*abs(w-.026) + 22*max(0,w-.061) + .32*abs(f-.5)
            loss += 5.5*(abs(w-left[1])+abs(w-right[1])) + .09*abs(slope)
            loss += .09*(min(f,1-f)<.15) + .13*(mask.sum()<8) + 10*max(0,.009-w)
            if close.sum() < 4:
                loss += .35
            add(loss,xy0,z,norm,kind)
    sections(g,0.0,'slice')
    if tall > .070 and len(g)>60:
        peak = np.percentile(g[:,2],97)
        cap = g[g[:,2] >= peak-.028]
        if len(cap)>=25:
            sections(cap,.17 if tool else .02,'crown')
    # A wide hollow vessel cannot be pinched across its entire diameter. Put one finger inside.
    if rim or (width > .095 and not legacy):
        peak = np.percentile(c[:,2],97.5)
        lip = c[c[:,2]>=peak-.023]
        if len(lip)>=15:
            ctr = np.percentile(lip[:,:2],[4,96],axis=0).mean(axis=0)
            for i in range(12):
                t = i*math.pi/6; n = np.array([math.cos(t),math.sin(t)]); tangent = np.array([-n[1],n[0]])
                radial = (lip[:,:2]-ctr) @ n; lat = (lip[:,:2]-ctr) @ tangent
                front = (abs(lat)<.019) & (radial>.013)
                if front.sum()<4:
                    continue
                r = np.percentile(radial[front],84)
                edge = front & (radial>=r-.009)
                if edge.sum()<2:
                    continue
                xy0 = ctr+n*r+tangent*np.median(lat[edge]); top = np.percentile(lip[edge,2],83)
                base = -.38 if rim and not pan else (.31 if rim else .84)
                loss = base + .08*n[1] + .09*(front.sum()<10) + 1.5*abs(r-.05)
                add(loss,xy0,max(table+.013,top-.019),n,'rim')
    # Preserve a centered, cross-axis alternative even for fragmented or very sparse masks.
    add(.44,np.median(c[:,:2],axis=0),max(table+.013,np.percentile(c[:,2],83)-.018),N,'middle')
    result.sort(key=lambda e:e[0])
    return result, np.median(c[:,:2],axis=0)

def mul(a,b):
    w,x,y,z = a; v,i,j,k = b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j-x*k+y*v+z*i,w*k+x*j-y*i+z*v])

def wrist_pose(tcp,q):
    w,x,y,z = q
    shaft = np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])
    return tcp-.145*shaft

def poses(robot,arm,item,mode):
    _,tcp,n,kind,clear_z = item
    base = unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    w,x,y,z = base
    base_angle = math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))
    delta = 0. if n is None else math.atan2(n[1],n[0])-base_angle
    if mode==0:
        angles = [delta] if n is None else [delta,delta+math.pi]
        tilt = 0.
    elif mode==1:
        angles = [delta,delta+math.pi]; tilt = .37
    else:
        angles = [delta+.48,delta+math.pi-.48,0.0,math.pi]; tilt = .17
    forward = unit(tcp[:2]-np.array([-.32 if arm=='left' else .32,-.48]))
    tip = np.array([math.cos(tilt/2),forward[1]*math.sin(tilt/2),-forward[0]*math.sin(tilt/2),0])
    options=[]
    for ang in angles:
        q = unit(mul(tip,mul([math.cos(ang/2),0.,0.,math.sin(ang/2)],base)))
        if q[0]<0:
            q=-q
        wrist=wrist_pose(tcp,q); q=q.tolist()
        ik=robot.check_ik(arm,wrist.tolist(),q,details=True,kinematic=True)
        if not ik['ok']:
            continue
        if kind=='original' and mode==0:
            hover=max(1.02,wrist[2]+.06)
        else:
            hover=max(wrist[2]+.060,clear_z+(wrist[2]-tcp[2])+.038)
        options.append((ik['joint_cost'],wrist,q,hover))
    options.sort(key=lambda x:x[0]); return options

def similar(a,b):
    p,n = a; v,m = b
    if np.linalg.norm(p[:2]-v[:2])>.022 or abs(p[2]-v[2])>.018:
        return False
    if n is None or m is None:
        return n is None and m is None
    return abs(np.dot(n,m))>.89

def approach(robot,items):
    # Test the aligned and wrist-flipped solutions first. Tilt is useful at the far reach limit.
    for group in (items[:3],items[3:7]):
        for mode in (0,1,2):
            for item,sig in group:
                tcp=item[1]
                for arm in (('left','right') if tcp[0]<=0 else ('right','left')):
                    for _,w,q,h in poses(robot,arm,item,mode):
                        heights = [h] if mode==0 else [h,max(w[2]+.038,h-.027)]
                        for zh in heights:
                            if robot.move('approach',arm,[float(w[0]),float(w[1]),float(zh)],q):
                                return arm,w,q,item,sig
    return None

def policy(robot,memory):
    text=robot.instruction().lower(); tried=[]; status='target_not_detected'
    for attempt in range(4):
        if robot.remaining_steps()<26:
            break
        obs=robot.observe_3d(reobserve=True) if attempt else robot.observe_3d()
        obj=select_instance(obs['instances'],text)
        if obj is None:
            status='target_not_detected'; continue
        raw=np.asarray(obj['cloud'],dtype=float)[:,:3]; raw=raw[np.isfinite(raw).all(axis=1)]
        if len(raw)<3:
            continue
        table=float(obs['z_table']); proposals,ctr=candidates(raw,table,text)
        items=[]; redundant=[]
        for item in proposals:
            p=item[1].copy(); p[:2]-=ctr; sig=(p,item[2])
            if any(similar(sig,s) for s in tried):
                redundant.append((item,sig)); continue
            if not any(similar(sig,s) for _,s in items):
                items.append((item,sig))
            if len(items)>=7:
                break
        if not items:
            items=redundant[:2]
        plan=approach(robot,items)
        if plan is None:
            status='approach_plans_rejected'; break
        arm,w,q,item,sig=plan; tried.append(sig)
        robot.gripper(arm,1)
        original=item[3]=='original'
        if robot.move('contact',arm,w.tolist(),q,slow=not original):
            robot.preclose_servo(arm,w.tolist(),q,max_steps=8)
            robot.gripper(arm,0)
            if not original and robot.remaining_steps()>20:
                robot.steady_close(arm)
            # Shorter lifts serve as planning fallbacks; a still-occupied hand can lift farther.
            lifted=False
            for dz in ((.14,.12,.106) if original else (.158,.132,.109)):
                zh=max(1.06,w[2]+dz) if original else w[2]+dz
                if robot.move('lift',arm,[float(w[0]),float(w[1]),float(zh)],q,slow=not original):
                    lifted=True; break
            if robot.opening(arm)>.012 or not lifted:
                for extra,dy in ((.211,0.),(.205,-.035),(.239,-.050)):
                    if robot.remaining_steps()<5:
                        break
                    ok=robot.move('lift',arm,[float(w[0]),float(w[1]+dy),float(w[2]+extra)],q,slow=True)
                    if ok and robot.opening(arm)<.012:
                        break
            status='lift_unconfirmed'
        else:
            status='contact_plan_rejected'
        if robot.remaining_steps()<27:
            break
        robot.gripper(arm,1)
        robot.retreat_home(arm)
    return status
