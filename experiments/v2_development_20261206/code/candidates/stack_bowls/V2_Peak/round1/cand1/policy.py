import math
import numpy as np

UP = np.array([0.,0.,1.])


def quat(R):
    a,b,c = R[0]
    d,e,f = R[1]
    g,h,i = R[2]
    t = np.array([1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i])
    k = int(np.argmax(t))
    q = np.array(([t[0],h-f,c-g,d-b], [h-f,t[1],b+d,c+g], [c-g,b+d,t[2],f+h], [d-b,c+g,f+h,t[3]])[k])
    q /= np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def align(a,b):
    v = np.cross(a,b)
    x,y,z = v
    K = np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    return np.eye(3)+K+K.dot(K)/(1.+float(np.dot(a,b)))


def points(obj):
    a = np.asarray(obj.get('cloud',[]),float)
    if a.ndim!=2 or a.shape[1]!=3:
        return np.empty((0,3))
    return a[np.isfinite(a).all(axis=1)]


def lip(points_world, guess, r, wide=False):
    # A valid lip should have support around much of a circumference AND be a
    # boundary of the surface. A circle cutting through a bowl wall is not a lip.
    lim=.072 if wide else .061
    zlim=.100 if wide else .067
    P=points_world-guess
    P=P[(np.sum(P[:,:2]**2,axis=1)<(r+lim+.008)**2)&(np.abs(P[:,2])<zlim)]
    if len(P)<80:
        return None
    _,ix=np.unique(np.floor(P/.0032).astype(int),axis=0,return_index=True)
    P=P[ix]
    if len(P)<65:
        return None
    rng=np.random.default_rng(147)
    triples=rng.integers(len(P),size=(4200,3))
    A=P[triples[:,0]]
    B=P[triples[:,1]]-A
    C=P[triples[:,2]]-A
    N=np.cross(B,C)
    nn=np.sum(N*N,axis=1)
    ok=nn>.00000035
    if not ok.any():
        return None
    N,A,B,C,nn=N[ok],A[ok],B[ok],C[ok],nn[ok]
    off=(np.sum(B*B,axis=1)[:,None]*np.cross(C,N)+np.sum(C*C,axis=1)[:,None]*np.cross(N,B))/(2*nn[:,None])
    rad=np.linalg.norm(off,axis=1)
    ctr=A+off
    N/=np.sqrt(nn)[:,None]
    N[N[:,2]<0]*=-1
    ok=(np.abs(rad-r)<(.009 if wide else .0065))&(np.linalg.norm(ctr[:,:2],axis=1)<lim)&(np.abs(ctr[:,2])<(.069 if wide else .035))&(N[:,2]>(.18 if wide else .70))
    ids=np.flatnonzero(ok)
    if len(ids)>440:
        ids=rng.choice(ids,440,replace=False)
    candidates=[(np.array([0.,0.,h]),UP,r) for h in (0.,-.006,.006,-.012,.012)]
    candidates.extend((ctr[j],N[j],rad[j]) for j in ids)
    best=None
    value=-100.
    for c,n,ra in candidates:
        # Build an orthonormal 2-D frame in the hypothesized rim plane.
        axis=np.array([1.,0.,0.]) if abs(n[0])<.85 else np.array([0.,1.,0.])
        u=np.cross(n,axis)
        u/=np.linalg.norm(u)
        v=np.cross(n,u)
        D=P-c
        h=np.sum(D*n,axis=1)
        ds=np.sum(D*D,axis=1)-h*h
        edge=(np.abs(h)<.0032)&(ds>(ra-.0038)**2)&(ds<(ra+.0038)**2)
        if edge.sum()<30:
            continue
        def covered(mask):
            Q=D[mask]
            phi=np.arctan2(np.sum(Q*v,axis=1),np.sum(Q*u,axis=1))
            bins=(np.floor((phi+math.pi)*24/(2*math.pi)).astype(int))%24
            return np.count_nonzero(np.bincount(bins,minlength=24))
        support=covered(edge)
        if support<15:
            continue
        beyond=(h>.0055)&(h<.032)&(ds>(ra-.012)**2)&(ds<(ra+.012)**2)
        above_bins=covered(beyond)
        s=support-.85*above_bins-170.*abs(ra-r)-8.*np.linalg.norm(c)+.004*min(200,int(edge.sum()))
        if s>value and s>13.8 and above_bins<=8:
            value=s
            best=(c+guess,n.copy(),float(ra))
    return best


def bowls(obs, repair=False):
    out=[]
    for obj in obs['instances']:
        p=np.asarray(obj['p'],float).copy()
        if p.shape!=(3,) or not np.isfinite(p).all():
            continue
        cloud=points(obj)
        r=float(np.clip(obj.get('radius',.072),.058,.087))
        if len(cloud)>60:
            xy=cloud[:,:2]
            rr=np.linalg.norm(xy-p[:2],axis=1)
            good=(np.abs(cloud[:,2]-p[2])<.0065)&(abs(rr-r)<.016)
            if good.sum()>55:
                pts=xy[good]-p[:2]
                off=np.zeros(2)
                rad=r
                for _ in range(4):
                    dif=pts-off
                    ds=np.maximum(.001,np.linalg.norm(dif,axis=1))
                    err=ds-rad
                    J=np.column_stack((dif/ds[:,None],np.ones(len(ds))))
                    w=np.minimum(1.,.003/np.maximum(.0001,abs(err)))
                    inc=np.linalg.lstsq(J*w[:,None],err*w,rcond=None)[0]
                    off+=inc[:2]
                    rad+=inc[2]
                if np.linalg.norm(off)<.014 and abs(rad-r)<.013:
                    p[:2]+=off
                    r=float(rad)
        n=UP
        if repair:
            fit=lip(cloud[cloud[:,2]>float(obs['z_table'])+.009],p,r,True)
            if fit is not None:
                center,normal,rad=fit
                if normal[2]<.978 or np.linalg.norm(center[:2]-p[:2])>.007:
                    p,n,r=center,normal,rad
        out.append((p,r,n))
    return out


def side(arm):
    return 1 if arm=='right' else -1


def angles(arm,p):
    s=side(arm)
    a=math.degrees(math.atan2(max(.08,p[1]+.48),.36-s*p[0]))
    ideal=int(np.clip(15*round(a/15),15,120))
    return list(dict.fromkeys([ideal,45,80,15,105,-15,135,-45]))


def pose(arm,p,r,n,ang,tilt,flip,extra):
    s=side(arm)
    v=math.radians(ang)
    u=np.array([s*math.cos(v),-math.sin(v),0.])
    a=math.radians(tilt)
    x=-math.sin(a)*u-math.cos(a)*UP
    y=(math.cos(a)*u-math.sin(a)*UP)*(-s)*(-1 if flip else 1)
    R=np.column_stack((x,y,np.cross(x,y)))
    T=align(UP,n)
    tcp=(r-.009-extra*.002)*u-(.018+extra*.002)*UP
    return p+T.dot(tcp-.145*x),T.dot(R)


def above(p,z):
    return p+z*UP


def search(robot,src,dst,delta,cache,variant=0,short=False):
    p,r,n=src
    dest=above(dst[0],delta)
    def kin(arm,pt,q):
        key=(arm,)+tuple(np.round(pt,4))+tuple(np.round(q,4))
        if key not in cache:
            cache[key]=bool(robot.check_ik(arm,pt,q,details=True,kinematic=True)['ok'])
        return cache[key]
    def route(arm,pt,q,start=None):
        if start is None:
            return robot.check_ik(arm,pt,q,details=True)
        return robot.check_ik(arm,pt,q,start=start,details=True)
    arms=sorted(('left','right'),key=lambda a:max(abs(p[0]-.34*side(a)),abs(dest[0]-.34*side(a)))+.25*abs(p[0]-.34*side(a)))
    modes=[(29,False),(42,False),(15,False),(29,True),(5,False),(42,True)]
    if variant:
        modes=[(38,False),(23,False),(35,True),(10,False),(46,False)]
    if short:
        modes=modes[:3]
    for tilt,flip in modes:
        for arm in arms:
            s=side(arm)
            if min(s*p[0],s*dest[0])<-.235:
                continue
            aa=angles(arm,p)
            bb=angles(arm,dest)
            land=[]
            for b in list(dict.fromkeys(bb+aa[:1])):
                dp,D=pose(arm,dest,r,UP,b,tilt,flip,variant)
                dq=quat(D)
                if not kin(arm,dp,dq):
                    continue
                for clearance in (.042,.023):
                    hp=above(dp,clearance if delta>.02 else .075)
                    if kin(arm,hp,dq):
                        land.append((b,dp,dq,hp,D))
                        break
            if not land:
                continue
            for a in aa:
                wp,W=pose(arm,p,r,n,a,tilt,flip,variant)
                if n[2]<.98 and (wp+.145*W[:,0])[2]<p[2]-.017:
                    continue
                q=quat(W)
                if not kin(arm,wp,q):
                    continue
                for height in (.083,.060,.045):
                    high=above(wp,height)
                    if not kin(arm,high,q):
                        continue
                    approach=route(arm,high,q)
                    if not approach['ok']:
                        continue
                    contact=route(arm,wp,q,approach['end'])
                    if not contact['ok']:
                        continue
                    lift=route(arm,high,q,contact['end'])
                    if not lift['ok']:
                        continue
                    for b,dp,dq,hp,D in sorted(land,key=lambda v:abs(v[0]-a)):
                        hov=route(arm,hp,dq,lift['end'])
                        if hov['ok'] and route(arm,dp,dq,hov['end'])['ok']:
                            return arm,wp,q,high,hp,dq,dp,D,dest,r
                    break
    return None


def centered(robot,arm,hp,dq,dp,D,dest,r):
    # Remove the supporting tower by height before testing rim hypotheses.
    obs=robot.observe_3d(reobserve=True)
    cs=[points(o) for o in obs['instances']]
    if not cs:
        return hp,dq,dp
    guess=dest+(hp-dp)
    cloud=np.concatenate(cs,axis=0)
    cloud=cloud[cloud[:,2]>max(obs['z_table']+.015,guess[2]-.059)]
    fit=lip(cloud,guess,r)
    if fit is None:
        return hp,dq,dp
    c,n,_=fit
    err=guess-c
    # Allow for small systematic depth bias on the rounded lip.
    if np.linalg.norm(err[:2])<.0075:
        err[:2]=0.
    err[2]=np.clip(err[2],-.014,.014) if abs(err[2])>.012 else 0.
    rotations=[np.eye(3)]
    if n[2]<math.cos(math.radians(11)):
        rotations.insert(0,align(n,UP))
    for T in rotations:
        adj=hp+err+(T-np.eye(3)).dot(hp-c)
        low=adj+(dp-hp)
        orient=quat(T.dot(D))
        if np.linalg.norm(adj-hp)<.002 and n[2]>.99:
            break
        # Check both the corrected descent and the exit before committing.
        a=robot.check_ik(arm,adj,orient,details=True)
        if a['ok']:
            b=robot.check_ik(arm,low,orient,start=a['end'],details=True)
            if b['ok'] and robot.check_ik(arm,adj,orient,start=b['end'],details=True)['ok']:
                if robot.move('center_over_rim',arm,adj,orient,slow=True):
                    return adj,orient,low
                break
    return hp,dq,dp


def execute(robot,plan):
    arm,wp,q,high,hp,dq,dp,D,dest,r=plan
    def go(label,p,orient,slow=True):
        return robot.move(label,arm,p,orient,slow=slow)
    if robot.opening(arm)<.9:
        robot.gripper(arm,1)
    if not go('approach',high,q,False) or not go('contact',wp,q):
        robot.retreat_home(arm)
        return False
    robot.preclose_servo(arm,wp,q,max_steps=6)
    robot.gripper(arm,0)
    robot.steady_close(arm)
    ok=go('lift',high,q) and go('stack_hover',hp,dq)
    if ok:
        hp,dq,dp=centered(robot,arm,hp,dq,dp,D,dest,r)
        ok=go('stack_release_position',dp,dq)
    if not ok:
        if go('recover_source',high,q) and go('recover_lower',wp,q):
            robot.gripper(arm,1)
            go('recover_clear',high,q)
            robot.retreat_home(arm)
        return False
    for _ in range(3):
        robot.step_joint_delta(arm,[0.]*6)
    robot.gripper(arm,1)
    if robot.opening(arm)<.85:
        robot.gripper(arm,1)
    if not go('stack_clear',hp,dq) and not go('stack_clear',above(dp,.024),dq):
        robot.retreat_home(arm)
        return False
    return bool(robot.retreat_home(arm))


def dist(a,b):
    return float(np.linalg.norm(a[0][:2]-b[0][:2]))


def choose(robot,items,cache):
    order=sorted(range(3),key=lambda j:abs(items[j][0][0])+.90*max(0.,items[j][0][1]+.18)+.16*sum(dist(items[j],b) for b in items)+1.5*(1.-items[j][2][2]))
    partial=None
    for rank,j in enumerate(order):
        base=items[j]
        if base[2][2]<.964:
            continue
        rest=sorted([items[k] for k in range(3) if k!=j],key=lambda v:-dist(v,base))
        first=search(robot,rest[0],base,.041,cache,short=(rank!=0))
        if first is None:
            rest.reverse()
            first=search(robot,rest[0],base,.041,cache,short=True)
        if first is None:
            continue
        if partial is None:
            partial=(base,rest,[first,None])
        second=search(robot,rest[1],base,.061,cache,short=(rank!=0))
        if second is not None:
            return base,rest,[first,second]
    return partial


def separate(items):
    return len(items)==3 and min(dist(items[i],items[j]) for i,j in ((0,1),(1,2),(2,0)))>.108


def policy(robot,memory):
    obs=robot.observe_3d()
    items=bowls(obs)
    if len(items)!=3:
        items=bowls(robot.observe_3d(reobserve=True))
    if len(items)!=3:
        return 'three_rims_not_resolved'
    cache={}
    for cycle in range(3):
        choice=choose(robot,items,cache)
        if (choice is None or choice[2][1] is None) and robot.remaining_steps()>570:
            done=False
            for cx,cy in ((0.,-.19),(.015,-.255),(-.07,-.18)):
                if min(np.linalg.norm(v[0][:2]-[cx,cy]) for v in items)<.155:
                    continue
                for j in sorted(range(3),key=lambda k:abs(items[k][0][0]-cx)):
                    p,r,_=items[j]
                    base=(np.array([cx,cy,p[2]]),r,UP)
                    rest=[v for k,v in enumerate(items) if k!=j]
                    relocate=search(robot,items[j],base,.008,cache,short=True)
                    if relocate is None:
                        continue
                    plans=[search(robot,v,base,z,cache,short=True) for v,z in zip(rest,(.041,.061))]
                    if any(v is None for v in plans):
                        continue
                    if not execute(robot,relocate):
                        return 'base_transfer_rejected'
                    seen=bowls(robot.observe_3d(reobserve=True))
                    near=[v for v in seen if dist(v,base)<.062]
                    if not near:
                        return 'relocated_base_not_observed'
                    base=min(near,key=lambda v:dist(v,base))
                    choice=(base,rest,[None,None])
                    done=True
                    break
                if done:
                    break
        if choice is None:
            return 'no_transfer_plan'
        base,rest,plans=choice
        floorbase=base
        restart=False
        for k in range(2):
            src=rest[k]
            plan=plans[k]
            for attempt in range(3):
                if robot.remaining_steps()<115:
                    return 'terminal_action_reserve'
                if plan is None:
                    plan=search(robot,src,base,.041,cache,variant=attempt%2)
                if plan is None or not execute(robot,plan):
                    return 'transfer_rejected'
                obs=robot.observe_3d(reobserve=True)
                seen=bowls(obs)
                if separate(seen) and (k==1 or attempt>0) and robot.remaining_steps()>240 and cycle<2:
                    items=bowls(obs,True)
                    restart=True
                    break
                missed=[v for v in seen if dist(v,base)>.102 and (k==1 or dist(v,rest[1])>.095) and abs(v[0][2]-src[0][2])<.053]
                if missed:
                    if attempt==2:
                        return 'bowl_still_separate'
                    target=min(missed,key=lambda v:dist(v,src))
                    src=min(bowls(obs,True),key=lambda v:dist(v,target))
                    plan=None
                    continue
                if k==0:
                    near=[v for v in seen if dist(v,base)<.055]
                    top=max(near,key=lambda v:v[0][2]) if near else None
                    xy=base[0][:2] if top is None else .72*top[0][:2]+.28*base[0][:2]
                    dz=.020 if top is None else float(np.clip(top[0][2]-floorbase[0][2],.015,.034))
                    newbase=(np.r_[xy,floorbase[0][2]+dz],base[1],UP)
                    left=[v for v in seen if dist(v,rest[1])<.045]
                    if left:
                        updated=min(left,key=lambda v:dist(v,rest[1]))
                        if dist(updated,rest[1])>.002 or abs(updated[0][2]-rest[1][0][2])>.003:
                            plans[1]=None
                        rest[1]=updated
                    if dist(base,newbase)>.002 or abs(dz-.020)>.003:
                        plans[1]=None
                    base=newbase
                break
            if restart:
                break
        if not restart:
            return 'stack_sequence_complete'
    return 'stack_recovery_exhausted'
