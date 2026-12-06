import math
import numpy as np

UP=np.array([0.,0.,1.])

def quat(R):
    a,b,c=R[0]; d,e,f=R[1]; g,h,i=R[2]
    t=np.array([1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i])
    k=int(np.argmax(t))
    q=np.array(([t[0],h-f,c-g,d-b],[h-f,t[1],b+d,c+g],[c-g,b+d,t[2],f+h],[d-b,c+g,f+h,t[3]])[k])
    q/=np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()

def align(a,b):
    x,y,z=np.cross(a,b)
    K=np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    return np.eye(3)+K+K.dot(K)/(1.+float(np.dot(a,b)))

def above(p,z):
    return p+z*UP

def points(o):
    P=np.asarray(o.get('cloud',[]),float)
    if P.ndim!=2 or P.shape[1]!=3:
        return np.empty((0,3))
    return P[np.isfinite(P).all(axis=1)]

def cloud(obs):
    ps=[points(o) for o in obs['instances']]
    return np.concatenate(ps) if ps else np.empty((0,3))

def lip(P,guess,r,wide=False,extra=False):
    lim=.072 if wide else .061
    P=P-guess
    P=P[(np.sum(P[:,:2]**2,axis=1)<(r+lim+.008)**2)&(np.abs(P[:,2])<(.108 if wide else .067))]
    if len(P)<80: return None
    _,ix=np.unique(np.floor(P/.0032).astype(int),axis=0,return_index=True)
    P=P[ix]
    if len(P)<65: return None
    rng=np.random.default_rng(147)
    tri=rng.integers(len(P),size=(4200,3))
    if extra:
        # Supplement uniform sampling with upper surface points from angular sectors.
        ang=(np.floor((np.arctan2(P[:,1],P[:,0])+math.pi)*40/(2*math.pi)).astype(int))%40
        ann=abs(np.linalg.norm(P[:,:2],axis=1)-r)<.035
        ids=[]
        for j in range(40):
            ss=np.flatnonzero(ann&(ang==j))
            if len(ss)>2:
                ids.extend(ss[P[ss,2]>=np.quantile(P[ss,2],.72)])
        if len(ids)>30:
            tri=np.vstack((tri,rng.choice(ids,size=(5200,3))))
    A=P[tri[:,0]]; B=P[tri[:,1]]-A; C=P[tri[:,2]]-A
    N=np.cross(B,C); nn=np.sum(N*N,axis=1); ok=nn>3.5e-7
    if not ok.any(): return None
    N,A,B,C,nn=N[ok],A[ok],B[ok],C[ok],nn[ok]
    off=(np.sum(B*B,axis=1)[:,None]*np.cross(C,N)+np.sum(C*C,axis=1)[:,None]*np.cross(N,B))/(2*nn[:,None])
    rad=np.linalg.norm(off,axis=1); ctr=A+off
    N/=np.sqrt(nn)[:,None]; N[N[:,2]<0]*=-1
    ok=(abs(rad-r)<(.009 if wide else .0065))&(np.linalg.norm(ctr[:,:2],axis=1)<lim)&(abs(ctr[:,2])<(.069 if wide else .035))&(N[:,2]>(.18 if wide else .70))
    ids=np.flatnonzero(ok); cap=600 if extra else 440
    if len(ids)>cap: ids=rng.choice(ids,cap,replace=False)
    candidates=[(np.array([0.,0.,h]),UP,r) for h in (0.,-.006,.006,-.012,.012)]
    candidates.extend((ctr[j],N[j],rad[j]) for j in ids)
    best=None; value=-100.
    for c,n,ra in candidates:
        D=P-c; h=np.sum(D*n,axis=1); ds=np.sum(D*D,axis=1)-h*h
        edge=(abs(h)<.0032)&(ds>(ra-.0038)**2)&(ds<(ra+.0038)**2)
        if edge.sum()<30: continue
        u=np.cross(n,[1.,0.,0.] if abs(n[0])<.85 else [0.,1.,0.]); u/=np.linalg.norm(u); v=np.cross(n,u)
        def covered(mask):
            Q=D[mask]; phi=np.arctan2(np.sum(Q*v,axis=1),np.sum(Q*u,axis=1))
            return np.count_nonzero(np.bincount((np.floor((phi+math.pi)*24/(2*math.pi)).astype(int))%24,minlength=24))
        support=covered(edge)
        if support<15: continue
        beyond=(h>.0055)&(h<(.049 if extra else .032))&(ds>(ra-.012)**2)&(ds<(ra+.012)**2)
        ab=covered(beyond)
        s=support-.85*ab-170.*abs(ra-r)-8.*np.linalg.norm(c)+.004*min(200,int(edge.sum()))
        if s>value and s>13.8 and ab<=8:
            best=(c+guess,n.copy(),float(ra)); value=s
    return best

def bowls(obs,repair=False):
    out=[]
    for o in obs['instances']:
        p=np.asarray(o['p'],float).copy()
        if p.shape!=(3,) or not np.isfinite(p).all(): continue
        r=float(np.clip(o.get('radius',.072),.058,.087)); P=points(o)
        if len(P)>60:
            xy=P[:,:2]; rr=np.linalg.norm(xy-p[:2],axis=1)
            good=(abs(P[:,2]-p[2])<.0065)&(abs(rr-r)<.016)
            if good.sum()>55:
                pts=xy[good]-p[:2]; off=np.zeros(2); rad=r
                for _ in range(4):
                    dif=pts-off; ds=np.maximum(.001,np.linalg.norm(dif,axis=1)); err=ds-rad
                    J=np.column_stack((dif/ds[:,None],np.ones(len(ds)))); w=np.minimum(1.,.003/np.maximum(.0001,abs(err)))
                    inc=np.linalg.lstsq(J*w[:,None],err*w,rcond=None)[0]; off+=inc[:2]; rad+=inc[2]
                if np.linalg.norm(off)<.014 and abs(rad-r)<.013: p[:2]+=off; r=float(rad)
        n=UP
        if repair:
            fit=lip(P[P[:,2]>obs['z_table']+.008],p,r,True,True)
            if fit is not None:
                p,n,r=fit
        out.append((p,r,n))
    return out

def side(a): return 1 if a=='right' else -1

def angles(arm,p):
    a=math.degrees(math.atan2(max(.08,p[1]+.48),.36-side(arm)*p[0]))
    ideal=int(np.clip(15*round(a/15),15,120))
    return list(dict.fromkeys([ideal,45,80,15,105,-15,135,-45]))

def pose(arm,p,r,n,ang,tilt,flip,extra):
    s=side(arm); v=math.radians(ang); u=np.array([s*math.cos(v),-math.sin(v),0.]); a=math.radians(tilt)
    x=-math.sin(a)*u-math.cos(a)*UP; y=(math.cos(a)*u-math.sin(a)*UP)*(-s)*(-1 if flip else 1)
    R=np.column_stack((x,y,np.cross(x,y))); T=align(UP,n)
    tcp=(r-.009-extra*.002)*u-(.018+extra*.002)*UP
    return p+T.dot(tcp-.145*x),T.dot(R)

def search(robot,src,dst,delta,cache,variant=0,short=False,avoid=None):
    p,r,n=src; dest=above(dst[0],delta)
    def kin(arm,pt,q):
        key=(arm,)+tuple(np.round(pt,4))+tuple(np.round(q,4))
        if key not in cache: cache[key]=bool(robot.check_ik(arm,pt,q,details=True,kinematic=True)['ok'])
        return cache[key]
    def route(arm,pt,q,start=None):
        if start is None: return robot.check_ik(arm,pt,q,details=True)
        return robot.check_ik(arm,pt,q,start=start,details=True)
    arms=sorted(('left','right'),key=lambda a:max(abs(p[0]-.34*side(a)),abs(dest[0]-.34*side(a)))+.25*abs(p[0]-.34*side(a)))
    modes=[(29,False),(42,False),(15,False),(29,True),(5,False),(42,True)] if not variant else [(38,False),(23,False),(35,True),(10,False),(46,False)]
    for tilt,flip in (modes[:3] if short else modes):
        for arm in arms:
            s=side(arm)
            if min(s*p[0],s*dest[0])<-.235: continue
            aa=angles(arm,p); bb=angles(arm,dest)
            if variant>1: aa=aa[2:]+aa[:2]
            if n[2]<.94 or avoid is not None:
                # Prefer the raised, exposed side when picking a leaning bowl.
                aa=list(dict.fromkeys(aa+[0,60,90,-75,160,-105,-135,180]))
                def merit(a):
                    w,W=pose(arm,p,r,n,a,tilt,flip,min(1,variant)); tip=w+.145*W[:,0]
                    return tip[2]+(.65*min(.23,np.linalg.norm(tip[:2]-avoid[:2])) if avoid is not None else 0.)
                aa.sort(key=merit,reverse=True)
            land=[]
            for b in list(dict.fromkeys(bb+aa[:1])):
                dp,D=pose(arm,dest,r,UP,b,tilt,flip,min(1,variant)); dq=quat(D)
                if not kin(arm,dp,dq): continue
                for clearance in (.042,.023):
                    hp=above(dp,clearance if delta>.02 else .075)
                    if kin(arm,hp,dq): land.append((b,dp,dq,hp,D)); break
            if not land: continue
            for a in aa:
                wp,W=pose(arm,p,r,n,a,tilt,flip,min(1,variant)); q=quat(W)
                if n[2]<.98 and (wp+.145*W[:,0])[2]<p[2]-.017: continue
                if not kin(arm,wp,q): continue
                for h in (.083,.060,.045):
                    high=above(wp,h)
                    if not kin(arm,high,q): continue
                    approach=route(arm,high,q)
                    if not approach['ok']: continue
                    contact=route(arm,wp,q,approach['end'])
                    if not contact['ok']: continue
                    lift=route(arm,high,q,contact['end'])
                    if not lift['ok']: continue
                    for b,dp,dq,hp,D in sorted(land,key=lambda v:abs(v[0]-a)):
                        hov=route(arm,hp,dq,lift['end'])
                        if hov['ok'] and route(arm,dp,dq,hov['end'])['ok']:
                            return arm,wp,q,high,hp,dq,dp,D,dest,r,W,p,n
                    break
    return None

def lifted_prior(robot,plan):
    arm,wp,q,high,hp,dq,dp,D,dest,r,W,p,n=plan
    obs=robot.observe_3d(reobserve=True); P=cloud(obs); cg=p+high-wp
    # Do not mistake the rim left on the table for the one in hand.
    P=P[P[:,2]>max(obs['z_table']+.018,cg[2]-.059,p[2]+.013)]
    f=lip(P,cg,r,True,True)
    if f is None: return None
    c,v,_=f; T=D.dot(W.T); shift=T.dot(c-cg); v=T.dot(v)
    if np.linalg.norm(shift)>.061 or v[2]<.55: return None
    return shift,v

def centered(robot,plan,prior):
    arm,wp,q,high,hp,dq,dp,D,dest,r,W,p,n=plan
    obs=robot.observe_3d(reobserve=True); guess=dest+(hp-dp); P=cloud(obs)
    P=P[P[:,2]>max(obs['z_table']+.015,guess[2]-.059)]
    f=lip(P,guess,r)
    if f is None:
        g=guess if prior is None else guess+prior[0]
        f=lip(P,g,r,True,True)
        if f is not None and (np.linalg.norm(f[0][:2]-guess[:2])>.071 or f[0][2]<guess[2]-.044): f=None
    if f is None:
        if prior is None: return hp,dq,dp
        shift,n=prior
        # A bowl can settle in the fingers during travel. Discount the stale estimate.
        c=guess+.72*shift; n=.78*n+.22*UP; n/=np.linalg.norm(n)
    else: c,n,_=f
    err=guess-c
    if np.linalg.norm(err[:2])<.0075: err[:2]=0.
    err[2]=np.clip(err[2],-.014,.014) if abs(err[2])>.012 else 0.
    rotations=[np.eye(3)]
    if n[2]<math.cos(math.radians(10)):
        m=n+UP; m/=np.linalg.norm(m); rotations=[align(n,UP),align(n,m),np.eye(3)]
    for T in rotations:
        adj=hp+err+(T-np.eye(3)).dot(hp-c); low=adj+(dp-hp); orient=quat(T.dot(D))
        if np.linalg.norm(adj-hp)<.002 and np.linalg.norm(T-np.eye(3))<.02: continue
        a=robot.check_ik(arm,adj,orient,details=True)
        if a['ok']:
            b=robot.check_ik(arm,low,orient,start=a['end'],details=True)
            if b['ok'] and robot.check_ik(arm,adj,orient,start=b['end'],details=True)['ok']:
                if robot.move('center_over_rim',arm,adj,orient,slow=True): return adj,orient,low
                break
    return hp,dq,dp

def execute(robot,plan):
    arm,wp,q,high,hp,dq,dp,D,dest,r,W,p,n=plan
    def go(label,pt,ori,slow=True): return robot.move(label,arm,pt,ori,slow=slow)
    if robot.opening(arm)<.9: robot.gripper(arm,1)
    if not go('approach',high,q,False) or not go('contact',wp,q):
        robot.retreat_home(arm); return False
    robot.preclose_servo(arm,wp,q,max_steps=6); robot.gripper(arm,0); robot.steady_close(arm)
    empty=robot.opening(arm)<.001
    if empty:
        robot.gripper(arm,1); go('empty_clear',high,q); robot.retreat_home(arm); return False
    ok=go('lift',high,q)
    if ok:
        prior=lifted_prior(robot,plan); ok=go('stack_hover',hp,dq)
    if ok:
        hp,dq,dp=centered(robot,plan,prior); ok=go('stack_release_position',dp,dq)
    if not ok:
        if go('recover_source',high,q) and go('recover_lower',wp,q):
            robot.gripper(arm,1); go('recover_clear',high,q); robot.retreat_home(arm)
        return False
    for _ in range(3): robot.step_joint_delta(arm,[0.]*6)
    robot.gripper(arm,1)
    if robot.opening(arm)<.85: robot.gripper(arm,1)
    if not go('stack_clear',hp,dq) and not go('stack_clear',above(dp,.024),dq):
        robot.retreat_home(arm); return False
    return bool(robot.retreat_home(arm))

def dist(a,b): return float(np.linalg.norm(a[0][:2]-b[0][:2]))

def choose(robot,items,cache):
    order=sorted(range(3),key=lambda j:abs(items[j][0][0])+.90*max(0.,items[j][0][1]+.18)+.16*sum(dist(items[j],b) for b in items)+1.5*(1.-items[j][2][2]))
    partial=None
    for rank,j in enumerate(order):
        base=items[j]
        if base[2][2]<.964: continue
        rest=sorted([items[k] for k in range(3) if k!=j],key=lambda v:-dist(v,base))
        first=search(robot,rest[0],base,.041,cache,short=(rank!=0))
        if first is None:
            rest.reverse(); first=search(robot,rest[0],base,.041,cache,short=True)
        if first is None: continue
        if partial is None: partial=(base,rest,[first,None])
        second=search(robot,rest[1],base,.061,cache,short=(rank!=0))
        if second is not None: return base,rest,[first,second]
    return partial

def groups(obs,anchors=()):
    items=bowls(obs,True); P=cloud(obs); P=P[P[:,2]>obs['z_table']+.008]
    # A tilted bowl touching the stack can share a single instance mask.
    # Only create an additional object from an independently supported rim.
    for a in anchors:
        if any(dist(a,v)<.055 for v in items): continue
        f=lip(P,a[0],a[1],True,True)
        if f is not None:
            c,n,r=f; items.append((c,r,n))
    out=[]
    for v in sorted(items,key=lambda x:-x[0][2]):
        if all(dist(v,u)>.063 for u in out): out.append(v)
    return out

def spare(robot,src,items,floor,cache,variant):
    x=src[0][0]; s=-1. if x<0 else 1.
    for cx,cy in ((0.,-.19),(-s*.125,-.14),(s*.18,-.11),(0.,-.28),(s*.22,-.22),(-s*.20,-.22)):
        base=(np.array([cx,cy,floor]),src[1],UP)
        if any(dist(v,base)<.165 for v in items): continue
        plan=search(robot,src,base,.008,cache,variant,True)
        if plan is not None: return plan,base
    return None,None

def salvage(robot,floor,anchors,cache):
    last=None; repeats=0
    for it in range(7):
        if robot.remaining_steps()<110: return 'terminal_action_reserve'
        obs=robot.observe_3d(reobserve=True); items=groups(obs,anchors)
        if len(items)<2: return 'one_rim_group'
        # Of two nearby groups, retain the existing upright stack as support.
        def basecost(v):
            h=np.clip(v[0][2]-floor,0.,.070)
            return 1.4*(1-v[2][2])-3.8*h+.28*abs(v[0][0])+.16*max(0.,v[0][1]+.18)
        order=sorted(range(len(items)),key=lambda j:basecost(items[j]))
        base=items[order[0]]; candidates=[items[j] for j in order[1:]]
        candidates.sort(key=lambda v:v[2][2]-.75*dist(v,base))
        src=candidates[0]
        if last is not None and dist(src,last)<.052: repeats+=1
        else: repeats=0
        plan=None
        if base[2][2]>.95 and repeats<2:
            for v in candidates:
                if dist(v,base)<.067: continue
                plan=search(robot,v,base,.039,cache,variant=(1+(repeats%2) if repeats else 0),avoid=base[0] if dist(v,base)<.185 else None)
                if plan is not None: src=v; break
        target=base
        if plan is None:
            if base[2][2]<.95: src=min(items,key=lambda v:v[2][2])
            plan,target=spare(robot,src,items,floor,cache,1+(it%2))
        if plan is None: return 'no_recovery_route'
        last=src
        ok=execute(robot,plan)
        anchors=items+([target] if ok else [])
        if not ok and robot.opening(plan[0])<.85: return 'recovery_motion_rejected'
    return 'recovery_exhausted'

def policy(robot,memory):
    obs=robot.observe_3d(); items=bowls(obs)
    if len(items)!=3:
        obs=robot.observe_3d(reobserve=True); items=bowls(obs)
    if len(items)!=3: return 'three_rims_not_resolved'
    floor=float(np.median([v[0][2] for v in items])); cache={}
    choice=choose(robot,items,cache)
    if choice is None or choice[2][1] is None:
        for j in sorted(range(3),key=lambda k:abs(items[k][0][0])):
            move,base=spare(robot,items[j],items,floor,cache,0)
            if move is None: continue
            rest=[v for k,v in enumerate(items) if k!=j]
            if any(search(robot,v,base,z,cache,short=True) is None for v,z in zip(rest,(.041,.061))): continue
            if not execute(robot,move): return salvage(robot,floor,items,cache) if robot.opening(move[0])>.85 else 'relocate_rejected'
            seen=bowls(robot.observe_3d(reobserve=True)); near=[v for v in seen if dist(v,base)<.058]
            if not near: return salvage(robot,floor,seen+[base],cache)
            choice=(min(near,key=lambda v:dist(v,base)),rest,[None,None]); break
    if choice is None: return 'no_transfer_plan'
    base,rest,plans=choice; floorbase=base
    for k in range(2):
        src=rest[k]; plan=plans[k]
        if plan is None: plan=search(robot,src,base,.041,cache)
        if plan is None: return salvage(robot,floor,[base]+rest,cache)
        if not execute(robot,plan):
            if robot.opening(plan[0])>.85: return salvage(robot,floor,[base]+rest,cache)
            return 'transfer_rejected'
        obs=robot.observe_3d(reobserve=True); seen=bowls(obs)
        missed=[v for v in seen if dist(v,base)>.099 and (k==1 or dist(v,rest[1])>.092)]
        if missed: return salvage(robot,floor,[base]+rest,cache)
        if k==0:
            near=[v for v in seen if dist(v,base)<.062]; top=max(near,key=lambda v:v[0][2]) if near else None
            xy=base[0][:2] if top is None else .72*top[0][:2]+.28*base[0][:2]
            dz=.020 if top is None else float(np.clip(top[0][2]-floorbase[0][2],.015,.034))
            newbase=(np.r_[xy,floorbase[0][2]+dz],base[1],UP)
            # Check for a shifted/leaning upper rim rather than using the centroid of a merged pair.
            P=cloud(obs); P=P[P[:,2]>floorbase[0][2]+.004]
            f=lip(P,newbase[0],src[1],True,True)
            if f is not None:
                c,n,r=f
                if n[2]<.943 or np.linalg.norm(c[:2]-base[0][:2])>.049:
                    return salvage(robot,floor,[base,(c,r,n),rest[1]],cache)
                if np.linalg.norm(c[:2]-xy)>.006 or abs(c[2]-newbase[0][2])>.007:
                    newbase=(np.r_[.8*c[:2]+.2*base[0][:2],np.clip(c[2],base[0][2]+.013,base[0][2]+.050)],r,UP)
            left=[v for v in seen if dist(v,rest[1])<.05]
            if left:
                updated=min(left,key=lambda v:dist(v,rest[1]))
                if dist(updated,rest[1])>.002 or abs(updated[0][2]-rest[1][0][2])>.003: plans[1]=None
                rest[1]=updated
            if dist(base,newbase)>.002 or abs(newbase[0][2]-base[0][2]-.020)>.003: plans[1]=None
            base=newbase
        elif any(dist(v,base)>.067 for v in seen): return salvage(robot,floor,[base]+rest,cache)
    return 'stack_sequence_complete'
