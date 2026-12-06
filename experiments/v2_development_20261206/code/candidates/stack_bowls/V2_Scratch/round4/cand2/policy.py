import math
import numpy as np

Z = np.array([0., 0., 1.])

def unit(a):
    return a / max(1.e-10, np.linalg.norm(a))

def yaw(a):
    c,s = math.cos(a),math.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])

def quat(R):
    t = np.array([1+np.trace(R), 1+2*R[0,0]-np.trace(R), 1+2*R[1,1]-np.trace(R), 1+2*R[2,2]-np.trace(R)])
    k = int(np.argmax(t)); q = np.zeros(4); q[k] = .5*math.sqrt(max(t[k],1.e-10)); f = 4*q[k]
    if k == 0:
        q[1:] = np.array([R[2,1]-R[1,2],R[0,2]-R[2,0],R[1,0]-R[0,1]])/f
    else:
        i=k-1; j=(i+1)%3; h=(i+2)%3
        q[0]=(R[h,j]-R[j,h])/f; q[j+1]=(R[i,j]+R[j,i])/f; q[h+1]=(R[i,h]+R[h,i])/f
    return unit(q).tolist()

def bowl_model(b,table):
    p = np.array(b['p'],float).copy(); r=float(np.clip(b.get('radius',.077),.059,.091)); pts=np.asarray(b['cloud'],float).reshape(-1,3)
    if len(pts)<35: return (p,r)
    d=pts[:,:2]-p[:2]; rr=np.linalg.norm(d,axis=1)
    a=pts[(rr>.69*r)&(rr<1.30*r)&(pts[:,2]>table+.021)&(pts[:,2]<table+.16)]
    if len(a)<30:return (p,r)
    bins=(np.arctan2(a[:,1]-p[1],a[:,0]-p[0])*20/(2*np.pi)+20).astype(int)%20
    shell=None
    for z in np.arange(min(table+.153,a[:,2].max()), table+.023,-.003):
        m=(a[:,2]>=z-.0035)&(a[:,2]<=z+.002)
        if m.sum()>=25 and len(np.unique(bins[m]))>=10:
            shell=a[m];break
    if shell is not None:
        xy=shell[:,:2]-p[:2]; active=np.ones(len(xy),bool)
        for k in range(3):
            u=xy[active]; x=np.linalg.lstsq(np.column_stack((2*u,np.ones(len(u)))),(u*u).sum(axis=1),rcond=None)[0]; center=x[:2]; dist=np.linalg.norm(xy-center,axis=1); rad=np.median(dist[active]); active=abs(dist-rad)<.0038
            if active.sum()<20:break
        if np.linalg.norm(center)<.024 and .80*r<rad<1.21*r:
            p[:2]+=center; r=float(rad)
        p[2]=np.median(shell[:,2])
    return (p,r)

def models(obs):
    return [bowl_model(b,float(obs['z_table'])) for b in (obs.get('instances') or [])]

def xy_dist(a,b):return float(np.linalg.norm(a[:2]-b[:2]))

def initial_models(robot):
    # Only fuse observations made before any arm or gripper motion.
    frames=[]
    for look in range(4):
        obs=robot.observe_3d(reobserve=True) if look else robot.observe_3d()
        bs=models(obs)
        if len(bs)==3:return bs
        table=float(obs['z_table'])
        if len(bs)<3:
            frames.append([b for b in bs if table+.020<b[0][2]<table+.14 and np.all(np.isfinite(b[0])) and np.isfinite(b[1])])
    tracks=[]
    for frame in frames:
        used=set()
        for b in frame:
            candidates=[]
            for j,track in enumerate(tracks):
                if j in used:continue
                # Require consistency with the whole track, not just its latest member.
                if all(xy_dist(p,b[0])<.026 and abs(p[2]-b[0][2])<.018 and abs(r-b[1])<.013 for p,r in track):
                    candidates.append(j)
            if len(candidates)>1:return []
            if candidates:
                j=candidates[0];tracks[j].append(b)
            else:
                j=len(tracks);tracks.append([b])
            used.add(j)
    stable=[]
    for track in tracks:
        if len(track)>=2:
            stable.append(min(track,key=lambda b:sum(np.linalg.norm(b[0]-p)+abs(b[1]-r) for p,r in track)))
    if len(stable)!=3:return []
    for i,(p,r) in enumerate(stable):
        if any(xy_dist(p,c)<r+s-.018 for c,s in stable[:i]):return []
    return stable

def pause(robot,arm,n):
    for _ in range(n):robot.step_joint_delta(arm,[0.]*6)

def delivery(robot,arm,start,hi,R,center,dest,pitch,radial,quick=False):
    e=radial; v=np.cross(Z,e); B=np.column_stack((e,v,Z)); side=1 if arm=='right' else -1
    toward=np.array([side*.33,-.48])-dest[:2]
    adj=math.atan2(toward[1],toward[0])-math.atan2(e[1],e[0]); adj=(adj+np.pi)%(2*np.pi)-np.pi
    angles=[0.,adj,adj+.58,adj-.58,1.2,-1.2,2.35,-2.35,math.pi]
    if quick:angles=angles[:4]
    for frac in ([1.,.55,0.] if abs(pitch)>.08 else [1.]):
        t=-pitch*frac; c,s=math.cos(t),math.sin(t); level=B@np.array([[c,0.,-s],[0.,1.,0.],[s,0.,c]])@B.T
        used=set()
        for a in angles:
            key=round((a+math.pi)%(2*math.pi),1)
            if key in used:continue
            used.add(key); A=yaw(a)@level; q=quat(A@R); pos=dest+A@(hi-center)+Z*(.025*abs(math.sin(pitch*(1-frac))))
            for dz in (.047,.021):
                hover=pos+Z*dz
                path=robot.check_ik(arm,hover,q,details=True,start=start) if start is not None else robot.check_ik(arm,hover,q,details=True)
                if path['ok'] and robot.check_ik(arm,pos,q,start=path['end']):return (hover,pos,q)
    return None

def plan(robot,b,dest,trial):
    p,r=b
    def armcost(arm):
        x=.33 if arm=='right' else -.33
        return abs(x-p[0])+abs(x-dest[0])*.75
    arms=sorted(('left','right'),key=armcost)
    for offset in ([0.,-.76,.76,-1.48,1.48,2.65] if trial%2==0 else [.52,-.55,0.,1.32,-1.32,2.9]):
        for arm in arms:
            side=1 if arm=='right' else -1
            if side*p[0]<-.26 or side*dest[0]<-.22:continue
            direction=np.array([.39*side,-.45])-p[:2]; a=math.atan2(direction[1],direction[0])+offset
            e=np.array([math.cos(a),math.sin(a),0.]); inset=.007 if trial%2==0 else .010; depth=.013 if trial%2==0 else .017
            tcp=p+(r-inset)*e-depth*Z
            for tilt in ((32,17,45) if trial%2==0 else (40,24,10)):
                t=np.deg2rad(tilt); x=-math.sin(t)*e-math.cos(t)*Z; j=math.cos(t)*e-math.sin(t)*Z
                ref=np.array([-.91,-.42,0.]) if side>0 else np.array([-.86,.51,0.]); sign=1 if ref@j>=0 else -1
                for flip in (sign,-sign):
                    y=j*flip; R=np.column_stack((x,y,np.cross(x,y))); q=quat(R); w=tcp-.145*x
                    if not robot.check_ik(arm,w,q,kinematic=True,details=True)['ok']:continue
                    for dz in (.094,.067):
                        hi=w+dz*Z; pre=robot.check_ik(arm,hi,q,details=True)
                        if not pre['ok'] or not robot.check_ik(arm,w,q,start=pre['end']):continue
                        route=delivery(robot,arm,pre['end'],hi,R,p+Z*dz,dest,0.,e,True)
                        if route is not None:return arm,R,q,w,hi,e,tcp,route
    return None

def held_model(obs,b,e,tcp,dz,narrow):
    p,r=b; v=np.cross(Z,e); B=np.column_stack((e,v,Z)); nominal=p+dz*Z; clouds=[]
    floor=p[2]+.028 if narrow else p[2]-.020
    missing=(None,0.) if narrow else (nominal,0.)
    for item in (obs.get('instances') or []):
        a=np.asarray(item['cloud'],float).reshape(-1,3); d=(a-nominal)@B
        m=(abs(d[:,0])<r+.077)&(abs(d[:,1])<r+.024)&(d[:,2]<.055)&(d[:,2]>-.154)&(a[:,2]>floor)
        if m.sum()>25:clouds.append(d[m])
    if not clouds:return missing
    data=np.concatenate(clouds); data=data[::max(1,len(data)//5000)]; X,Y,H=data.T; pivot=B.T@(tcp-p)
    def expected(t):
        c,s=math.cos(t),math.sin(t); u,w=pivot[0],pivot[2]
        return np.array([u-c*u+s*w,0.,w-s*u-c*w])
    best=-1.; sol=None
    for deg in (-16,-6,0,8,18,28,38,48,58,68):
        t=math.radians(deg); c,s=math.cos(t),math.sin(t); o=expected(t)
        for du in (0.,-.011,.011):
            for dh in (0.,-.011,.011):
                ox,oz=o[0]+du,o[2]+dh; plane=-s*(X-ox)+c*(H-oz); sel=abs(plane)<.0065
                if sel.sum()<24:continue
                U=c*(X[sel]-ox)+s*(H[sel]-oz); V=Y[sel]; D=plane[sel]
                for oy in (0.,-.010,.010):
                    rad=np.hypot(U,V-oy); err=np.hypot(D,rad-r); m=err<.007
                    if m.sum()<20:continue
                    ang=((np.arctan2(V[m]-oy,U[m])+np.pi)*24/(2*np.pi)).astype(int)%24
                    quality=np.zeros(24); np.maximum.at(quality,ang,1.-(err[m]/.008)**2)
                    score=quality.sum()-19*(abs(du)+abs(oy)+abs(dh))-.006*abs(deg)
                    if score>best:best=score;sol=(np.array([ox,oy,oz]),t)
    if best<(14.0 if narrow else 10.8):return missing
    return nominal+B@sol[0],sol[1]

def transfer(robot,b,dest,trial):
    pl=plan(robot,b,dest,trial)
    if pl is None:return 'no_plan'
    arm,R,q,w,hi,e,tcp,original=pl
    def mv(tag,pos,ori):return robot.move(tag,arm,pos,ori,slow=True)
    def clear():
        robot.gripper(arm,1);pause(robot,arm,3);return robot.retreat_home(arm)
    if not robot.move('approach',arm,hi,q):clear();return 'approach_failed'
    robot.gripper(arm,1)
    if not mv('contact',w,q):clear();return 'contact_failed'
    robot.preclose_servo(arm,w,q,max_steps=4);robot.gripper(arm,0);robot.steady_close(arm);pause(robot,arm,3)
    if not mv('lift',hi,q):clear();return 'lift_failed'
    pause(robot,arm,3)
    narrow=robot.opening(arm)<.009
    dz=hi[2]-w[2]; obs=robot.observe_3d(reobserve=True); center,t=held_model(obs,b,e,tcp,dz,narrow)
    if center is None:clear();return 'empty'
    route=delivery(robot,arm,None,hi,R,center,dest,t,e) if abs(t)>.005 or np.linalg.norm(center-b[0]-dz*Z)>.002 else original
    if route is None:route=original
    hover,pos,dq=route
    if not mv('stack_hover',hover,dq) or not mv('stack_release_position',pos,dq):
        if mv('recover_source',hi,q):mv('lower_source',w+Z*.012,q)
        clear();return 'delivery_failed'
    pause(robot,arm,4);robot.gripper(arm,1);pause(robot,arm,6)
    if not mv('stack_clear',hover,dq):
        robot.retreat_home(arm);return 'placed'
    pause(robot,arm,2);robot.retreat_home(arm);return 'placed'

def policy(robot,memory):
    bs=initial_models(robot)
    if len(bs)!=3:return 'three_rims_not_resolved'
    site=np.array([0.,-.175]); idx=min(range(3),key=lambda i:1.15*abs(bs[i][0][0])+.68*abs(bs[i][0][1]-site[1])-1.3*bs[i][1]); base=bs.pop(idx); top=base[0].copy()
    if abs(top[0])>.125 or top[1]>-.069:
        candidates=[site+np.array([x,y]) for x in (0.,-.065,.065,-.10,.10) for y in (0.,-.055,.04)]
        sites=[s for s in candidates if all(xy_dist(s,b[0])>.173 for b in bs)]
        if sites:
            s=min(sites,key=lambda x:np.linalg.norm(x-site)); dst=np.r_[s,top[2]+.009]
            result=transfer(robot,base,dst,0)
            fresh=models(robot.observe_3d(reobserve=True)); pool=[b for b in fresh if all(xy_dist(b[0],o[0])>.095 for o in bs)]
            if pool:base=min(pool,key=lambda b:xy_dist(b[0],dst if result=='placed' else top));top=base[0].copy()
            elif result=='placed':top=dst.copy();top[2]-=.009
    pending=[(b,0) for b in sorted(bs,key=lambda b:(-round(b[1],2),xy_dist(b[0],top)))]
    for _ in range(9):
        if not pending:return 'stack_sequence_complete'
        if robot.remaining_steps()<115:return 'terminal_action_reserve'
        bowl,tries=pending.pop(0); dest=top.copy();dest[2]+=.031
        result=transfer(robot,bowl,dest,tries)
        scene=models(robot.observe_3d(reobserve=True)); near=[b for b in scene if xy_dist(b[0],top)<.070]; loose=[b for b in scene if xy_dist(b[0],top)>=.070]
        for i,(other,n) in enumerate(pending):
            if loose:
                k=min(range(len(loose)),key=lambda j:xy_dist(loose[j][0],other[0]))
                if xy_dist(loose[k][0],other[0])<.115:pending[i]=(loose.pop(k),n)
        if near:
            real=max(near,key=lambda b:b[0][2])[0];top[:2]=real[:2]
            top[2]=max(top[2]-.003,real[2])
        if loose or result!='placed':
            retry=min(loose,key=lambda b:xy_dist(b[0],bowl[0])) if loose else bowl
            if tries>=2:return 'loose_rim_unresolved'
            pending.append((retry,tries+1))
        else:
            top[2]=max(top[2],dest[2]-.019)
    return 'stack_attempt_limit'
