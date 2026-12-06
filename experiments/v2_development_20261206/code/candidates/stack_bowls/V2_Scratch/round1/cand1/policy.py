import math
import numpy as np

UP = np.array([0., 0., 1.])

def quat(M):
    a = np.array([1+np.trace(M), 1+2*M[0,0]-np.trace(M), 1+2*M[1,1]-np.trace(M), 1+2*M[2,2]-np.trace(M)])
    i = int(np.argmax(a))
    if i == 0:
        q = [a[0], M[2,1]-M[1,2], M[0,2]-M[2,0], M[1,0]-M[0,1]]
    elif i == 1:
        q = [M[2,1]-M[1,2], a[1], M[0,1]+M[1,0], M[0,2]+M[2,0]]
    elif i == 2:
        q = [M[0,2]-M[2,0], M[0,1]+M[1,0], a[2], M[1,2]+M[2,1]]
    else:
        q = [M[1,0]-M[0,1], M[0,2]+M[2,0], M[1,2]+M[2,1], a[3]]
    q = np.array(q)/np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()

def dist(a,b):
    return float(np.linalg.norm(a[:2]-b[:2]))

def read_scene(robot, refresh):
    obs = robot.observe_3d(reobserve=refresh)
    items = []
    for b in obs['instances']:
        c = np.array(b['p'], dtype=float).copy()
        if len(c)!=3 or not np.isfinite(c).all(): continue
        r = float(np.clip(b.get('radius',.075),.06,.09))
        pts = np.asarray(b['cloud'], dtype=float).reshape(-1,3)
        # Refine the projected rim without allowing gripper/table points to set the bounds.
        d = np.linalg.norm(pts[:,:2]-c[:2],axis=1)
        ring = pts[(d>.72*r)&(d<1.17*r)&(pts[:,2]>c[2]-.012)&(pts[:,2]<c[2]+.008)]
        if len(ring)>70:
            edges=[]
            off=ring[:,:2]-c[:2]
            phi=np.arctan2(off[:,1],off[:,0]); rr=np.linalg.norm(off,axis=1)
            for k in range(24):
                ang=(k+.5)*math.pi/12-math.pi
                sub=rr[np.abs(phi-ang)<math.pi/24]
                if len(sub)>=4:
                    edges.append((math.cos(ang),math.sin(ang),float(np.percentile(sub,85))))
            if len(edges)>=16:
                e=np.array(edges); A=np.column_stack([e[:,:2],np.ones(len(e))]); sol=np.linalg.lstsq(A,e[:,2],rcond=None)[0]
                if np.linalg.norm(sol[:2])<.012 and abs(sol[2]-r)<.013:
                    c[:2]+=sol[:2]; r=float(sol[2]); c[2]=float(np.percentile(ring[:,2],84))
        items.append((c,r))
    return items

def rim_pose(center,r,ang,tilt,sign,depth):
    radial=np.array([math.cos(ang),math.sin(ang),0.])
    ct=math.cos(tilt); st=math.sin(tilt)
    # Tool x follows the wall down and in; jaws close across it, not along the rim.
    x=-ct*UP-st*radial
    y=sign*(ct*radial-st*UP)
    R=np.column_stack((x,y,np.cross(x,y)))
    tcp=center+(r-.008-.18*depth)*radial-depth*UP
    return tcp-.145*x,quat(R)

def angdiff(x,y):
    return abs(math.atan2(math.sin(x-y),math.cos(x-y)))

def directions(c,side,variant):
    toward=math.atan2(-.50-c[1],side*.30-c[0]); outer=0. if side==1 else math.pi
    angles=[toward,outer-side*.70,-math.pi/2,outer,toward+side*.65,toward-side*.65,outer+side*.65,outer+math.pi,math.pi/2]
    if variant%3==1: angles=[outer-side*.70,toward+side*.40]+angles
    if variant%3==2: angles=[-math.pi/2,toward-side*.42]+angles
    out=[]
    for a in angles:
        if all(angdiff(a,b)>.14 for b in out):out.append(a)
    return out

def route(robot,arm,p,q,start=None):
    if start is None:return robot.check_ik(arm,p,q,details=True)
    return robot.check_ik(arm,p,q,details=True,start=start)

def make_plan(robot,item,dest,on_table,variant):
    c,r=item
    depth=(.020,.024,.017)[variant%3]
    arms=sorted((('left',-1),('right',1)),key=lambda t:abs(c[0]-.28*t[1])+.7*abs(dest[0]-.28*t[1]))
    for td in ((30,16,43,3) if variant%2==0 else (38,23,10,0)):
        tilt=math.radians(td)
        for arm,side in arms:
            sa=directions(c,side,variant); da=directions(dest,side,0)
            # Retain both finger orderings. The less twisted one is usually sufficient.
            tried={}; suitable={}
            def kin(key,p,q):
                if key not in tried: tried[key]=bool(robot.check_ik(arm,p,q,details=True,kinematic=True)['ok'])
                return tried[key]
            def targets(sign):
                if sign in suitable:return suitable[sign]
                out=[]
                aa=[]
                for a in da+sa:
                    if not any(angdiff(a,b)<.035 for b in aa): aa.append(a)
                for a in aa:
                    w,q=rim_pose(dest,r,a,tilt,sign,depth)
                    if not kin(('d',a,sign),w,q):continue
                    for h in ((.068,.042) if on_table else (.040,.024)):
                        v=w+UP*h
                        if kin(('h',a,sign,h),v,q):
                            out.append((a,w,q,v));break
                suitable[sign]=out
                return out
            for a in sa:
                y0=math.atan2(.51,-.86) if side<0 else math.atan2(-.42,-.91)
                pref=1 if math.cos(a-y0)>0 else -1
                for sign in (pref,-pref):
                    w,q=rim_pose(c,r,a,tilt,sign,depth)
                    if not kin(('s',a,sign),w,q):continue
                    opts=targets(sign)
                    if not opts:continue
                    for h in (.077,.052,.036):
                        hi=w+UP*h
                        A=route(robot,arm,hi,q)
                        if not A['ok']:continue
                        B=route(robot,arm,w,q,A['end'])
                        if not B['ok']:continue
                        L=route(robot,arm,hi,q,B['end'])
                        if not L['ok']:continue
                        for b,v,dq,hover in sorted(opts,key=lambda o:angdiff(o[0],a)):
                            D=route(robot,arm,hover,dq,L['end'])
                            if D['ok'] and robot.check_ik(arm,v,dq,start=D['end']):
                                return arm,w,q,hi,v,dq,hover,angdiff(a,b)
                        break
    return None

def pause(robot,arm,n):
    for _ in range(n): robot.step_joint_delta(arm,[0.]*6)

def execute(robot,plan):
    arm,w,q,hi,v,dq,hover,turn=plan
    def move(label,pos,rot):return robot.move(label,arm,pos,rot,slow=True)
    def home():return robot.retreat_home(arm)
    def recover():
        if move('recover_above_source',hi,q):move('recover_lower',w+.006*UP,q)
        robot.gripper(arm,1); pause(robot,arm,2); move('recover_clear',hi,q); return home()
    robot.gripper(arm,1)
    if not robot.move('approach',arm,hi,q):return False,home()
    if not move('contact',w,q):return False,home()
    robot.preclose_servo(arm,w,q,max_steps=5)
    robot.gripper(arm,0); robot.steady_close(arm)
    if not move('lift',hi,q):return False,recover()
    if robot.opening(arm)<.007:
        return False,recover()
    # Short translations reduce the swing of a bowl supported at just one edge.
    if turn<.10 and dist(hi,hover)>.16:
        n=min(5,int(math.ceil(dist(hi,hover)/.10)))
        for i in range(1,n):
            waypoint=hi+(hover-hi)*(i/n)
            if not move('carry',waypoint,q):break
    if not move('stack_hover',hover,dq):return False,recover()
    if not move('stack_release_position',v,dq):return False,recover()
    robot.preclose_servo(arm,v,dq,max_steps=4)
    pause(robot,arm,3); robot.gripper(arm,1); pause(robot,arm,3)
    cleared=move('stack_clear',hover,dq)
    if not cleared:move('stack_clear_short',v+.022*UP,dq)
    return True,home()

def policy(robot,memory):
    scene=read_scene(robot,False)
    if len(scene)!=3:scene=read_scene(robot,True)
    if len(scene)!=3:return 'three_bowls_not_resolved'
    floor_rim=float(np.median([x[0][2] for x in scene]))
    # Bring the base forward only if there isn't already a suitable receiving bowl.
    site=np.array([0.,-.185,floor_rim]); base=min(scene,key=lambda x:dist(x[0],site))
    center=base[0].copy(); centered=False
    if abs(center[0])>.115 or center[1]>-.065:
        sites=[np.array([x,y,floor_rim+.009]) for x in (0.,-.045,.045) for y in (-.185,-.235,-.14)]
        def cost(s):
            gap=min(dist(s,other[0]) for other in scene if other is not base)
            return dist(s,site)+4.*max(0.,.192-gap)
        for s in sorted(sites,key=cost):
            if any(dist(s,b[0])<.163 for b in scene if b is not base):continue
            plan=make_plan(robot,base,s,True,0)
            if plan is None:continue
            ok,at_home=execute(robot,plan)
            if not at_home:return 'retreat_rejected'
            fresh=read_scene(robot,True)
            if fresh:
                prior=[x for x in scene if x is not base]
                free=[x for x in fresh if all(dist(x[0],j[0])>.085 for j in prior)]
                if free:center=min(free,key=lambda x:dist(x[0],s) if ok else dist(x[0],center))[0].copy()
                elif ok and any(dist(x[0],s)<.06 for x in fresh):center=s.copy()
                scene=fresh
            centered=True;break
    # Only rims still separate from the tower are queued. Re-associate after every retreat.
    failures=[]; passes=0
    while passes<8 and robot.remaining_steps()>105:
        near=[x for x in scene if dist(x[0],center)<.067]
        if near:
            b=min(near,key=lambda x:dist(x[0],center)); center[:2]=b[0][:2]
        separate=[x for x in scene if dist(x[0],center)>.058]
        if not separate:
            if near:return 'single_tower_observed'
            return 'rims_unresolved'
        def tries(x):return sum(dist(x[0],p)<.095 for p in failures)
        separate.sort(key=lambda x:(tries(x),dist(x[0],center)))
        top=max([floor_rim]+[x[0][2] for x in near]); top=min(top,floor_rim+.047)
        if len(separate)==1:top=max(top,floor_rim+.015)
        dest=center.copy(); dest[2]=top+.037
        selected=None
        for obj in separate:
            k=tries(obj)
            selected=make_plan(robot,obj,dest,False,k)
            if selected is not None:break
        if selected is None:
            if not centered and len(separate)>=2 and near:
                s=site.copy(); s[2]=floor_rim+.009
                if dist(s,center)>.055 and all(dist(s,o[0])>.17 for o in separate):
                    plan=make_plan(robot,near[0],s,True,1)
                    if plan is not None:
                        done,at_home=execute(robot,plan)
                        if not at_home:return 'retreat_rejected'
                        if done:center=s.copy()
                        centered=True;scene=read_scene(robot,True);passes+=1;continue
            return 'no_complete_route'
        old=obj[0].copy(); done,at_home=execute(robot,selected);passes+=1
        if not at_home:return 'retreat_rejected'
        fresh=read_scene(robot,True)
        if not fresh:return 'rims_unresolved'
        failures.append(old)
        # If the bowl slipped en route, vary the next grasp at its new center as well.
        unmatched=[x for x in fresh if dist(x[0],center)>.058 and all(dist(x[0],j[0])>.085 for j in separate if j is not obj)]
        if unmatched:
            moved=min(unmatched,key=lambda x:dist(x[0],old))[0]
            if dist(moved,old)>=.095:failures.append(moved.copy())
        scene=fresh
    return 'action_reserve_or_retry_limit'
