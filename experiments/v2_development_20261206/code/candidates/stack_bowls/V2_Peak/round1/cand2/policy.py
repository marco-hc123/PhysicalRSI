import math
import numpy as np

UP = np.array([0.,0.,1.])

def quat(R):
    a,b,c=R[0]; d,e,f=R[1]; g,h,i=R[2]
    t=np.array([1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]); k=int(np.argmax(t))
    q=np.array(([t[0],h-f,c-g,d-b],[h-f,t[1],b+d,c+g],[c-g,b+d,t[2],f+h],[d-b,c+g,f+h,t[3]])[k]); q/=np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()

def swing(a,b):
    v=np.cross(a,b); x,y,z=v
    K=np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    return np.eye(3)+K+K@K/max(.00001,1.+float(a@b))

def read(robot,fresh=False):
    obs=robot.observe_3d(reobserve=fresh); out=[]
    for o in obs['instances']:
        p=np.asarray(o['p'],float).copy()
        if p.shape!=(3,) or not np.isfinite(p).all(): continue
        pts=np.asarray(o.get('cloud',[]),float)
        if pts.ndim==2 and pts.shape[1]>=3:
            pts=pts[:,:3]; pts=pts[np.isfinite(pts).all(axis=1)]
        else: pts=np.empty((0,3))
        rad=o.get('radius',.072); r=float(np.clip(rad,.058,.087)) if rad is not None and np.isfinite(rad) else .072
        if len(pts)>60:
            xy=pts[:,:2]-p[:2]; rr=np.linalg.norm(xy,axis=1)
            sel=(abs(pts[:,2]-p[2])<.0065)&(abs(rr-r)<.016)
            if sel.sum()>55:
                xy=xy[sel]; off=np.zeros(2); rr=r
                for _ in range(4):
                    dif=xy-off; ds=np.maximum(.001,np.linalg.norm(dif,axis=1)); er=ds-rr
                    J=np.column_stack((dif/ds[:,None],np.ones(len(ds))))
                    w=np.minimum(1.,.003/np.maximum(.0001,abs(er)))
                    inc=np.linalg.lstsq(J*w[:,None],er*w,rcond=None)[0]; off+=inc[:2]; rr+=inc[2]
                if np.linalg.norm(off)<.014 and abs(rr-r)<.013: p[:2]+=off; r=float(rr)
        out.append({'p':p,'r':r,'pts':pts,'n':UP})
    return out

def marker(p,r): return {'p':np.array(p,float),'r':r,'n':UP,'pts':np.empty((0,3))}

def dist(a,b): return float(np.linalg.norm(a['p'][:2]-b['p'][:2]))

def rim_fit(pts,guess,r,air):
    # Fit an actual circular boundary, not the bounding box of the hand + dish.
    # Require angular coverage and visible bowl surface behind the circle plane.
    if len(pts)<90: return None
    lim=.052 if air else .077
    a=pts[(np.linalg.norm(pts[:,:2]-guess[:2],axis=1)<r+lim)&(abs(pts[:,2]-guess[2])<(.083 if air else .12))]
    if len(a)<90: return None
    rng=np.random.default_rng(127); a=a[rng.choice(len(a),min(1250,len(a)),replace=False)]
    m=len(a); ntrial=740 if air else 1250
    ids=rng.integers(0,m,(ntrial,3)); o=a[ids[:,0]]; u=a[ids[:,1]]-o; v=a[ids[:,2]]-o; cross=np.cross(u,v); mag=np.linalg.norm(cross,axis=1)
    centers=o+(np.sum(u*u,axis=1)[:,None]*np.cross(v,cross)+np.sum(v*v,axis=1)[:,None]*np.cross(cross,u))/(2*np.maximum(1.e-15,mag[:,None]**2)); radii=np.linalg.norm(centers-o,axis=1)
    keep=(mag>.0007)&(abs(radii-r)<.008)&(np.linalg.norm(centers[:,:2]-guess[:2],axis=1)<lim)&(abs(centers[:,2]-guess[2])<(.032 if air else .080))
    best=None; bs=-1.e9
    for j in np.flatnonzero(keep):
        c=centers[j]; n=cross[j]/mag[j]; n=n if n[2]>=0 else -n
        if air and n[2]<.83: continue
        dif=a-c; h=np.sum(dif*n,axis=1); rho=np.sqrt(np.maximum(0.,np.sum(dif*dif,axis=1)-h*h))
        body=(rho<r+.007)&(abs(h)<.064)
        if body.sum()<60: continue
        plus=((h>.006)&body).sum(); minus=((h<-.006)&body).sum()
        if not air and n[2]<.35 and plus>minus: n=-n; h=-h; plus,minus=minus,plus
        if plus>.27*body.sum() or minus<.15*body.sum(): continue
        rim=(abs(h)<.0033)&(abs(rho-radii[j])<.0042)
        if rim.sum()<24: continue
        e=u[j]/np.linalg.norm(u[j]); f=np.cross(n,e); rays=dif[rim]
        sec=np.floor((np.arctan2(rays@f,rays@e)+math.pi)*16/(2*math.pi)).astype(int)%16
        coverage=np.count_nonzero(np.bincount(sec,minlength=16)>=2)
        if coverage<(12 if air else 10): continue
        score=coverage*.75+16*rim.sum()/body.sum()-20*plus/body.sum()-170*abs(radii[j]-r)
        if score>bs: best=(c.copy(),n.copy()); bs=score
    return best

def recover_geometry(scene,refs):
    for b in scene:
        ref=min(refs,key=lambda v:dist(v,b))
        r=ref['r'] if abs(ref['r']-b['r'])<.013 else b['r']
        fit=rim_fit(b['pts'],b['p'],r,False)
        if fit is not None:
            c,n=fit
            if n[2]<.973:
                b['p']=c; b['n']=n; b['r']=r
    return scene

def side(a): return 1 if a=='right' else -1

def angles(a,p):
    deg=math.degrees(math.atan2(max(.08,p[1]+.48),.36-side(a)*p[0])); ideal=int(np.clip(15*round(deg/15),15,120))
    return list(dict.fromkeys([ideal,45,80,15,105,-15,135,-45]))

def pose(arm,p,r,ang,tilt,flip,inset,n):
    s=side(arm); t=math.radians(ang); u=np.array([s*math.cos(t),-math.sin(t),0.]); t=math.radians(tilt)
    x=-math.sin(t)*u-math.cos(t)*UP; y=(math.cos(t)*u-math.sin(t)*UP)*(-s)*(-1 if flip else 1)
    R=np.column_stack((x,y,np.cross(x,y))); offset=(r-.009-inset)*u-(.018+inset)*UP-.145*x
    if n[2]<.99999:
        T=swing(UP,n); R=T@R; offset=T@offset
    return p+offset,R

def route(robot,a,p,q,start=None):
    if start is None: return robot.check_ik(a,p,q,details=True)
    return robot.check_ik(a,p,q,start=start,details=True)

def search(robot,src,base,dz,cache,variant=0,short=False,neighbors=()):
    p=src['p']; n=src['n']; r=src['r']; goal=base['p']+dz*UP
    def kin(a,x,q):
        key=(a,)+tuple(np.round(x,4))+tuple(np.round(q,4))
        if key not in cache: cache[key]=bool(robot.check_ik(a,x,q,details=True,kinematic=True)['ok'])
        return cache[key]
    arms=sorted(('left','right'),key=lambda a:max(abs(p[0]-.34*side(a)),abs(goal[0]-.34*side(a)))+.25*abs(p[0]-.34*side(a)))
    modes=[(29,False),(42,False),(15,False),(29,True),(5,False),(42,True)]
    if variant: modes=[(15,False),(28,False),(38,False),(12,True),(29,True),(5,False)]
    if short: modes=modes[:3]
    inset=0. if not variant else (-.003 if variant%2 else .002)
    for tilt,flip in modes:
        for arm in arms:
            s=side(arm)
            if min(s*p[0],s*goal[0])<-.235: continue
            aa=angles(arm,p); bb=angles(arm,goal)
            if variant:
                j=(variant-1)%4; aa=aa[j:]+aa[:j]; T=swing(UP,n)
                def cost(a):
                    t=math.radians(a); d=T@np.array([s*math.cos(t),-math.sin(t),0.]); tip=p+(r+.025)*d
                    crowd=any(np.linalg.norm(tip[:2]-v['p'][:2])<v['r']+.035 for v in neighbors if dist(v,src)>.045)
                    return int(crowd)-2*round(float(d[2]),1)
                aa=sorted(aa,key=cost)
            land=[]
            for b in bb:
                dp,R=pose(arm,goal,r,b,tilt,flip,inset,UP); dq=quat(R)
                if not kin(arm,dp,dq): continue
                for clearance in (.042,.023):
                    hp=dp+UP*(clearance if dz>.02 else .075)
                    if kin(arm,hp,dq): land.append((b,dp,dq,hp,R)); break
            if not land: continue
            for a in aa:
                wp,S=pose(arm,p,r,a,tilt,flip,inset,n); q=quat(S)
                if not kin(arm,wp,q): continue
                for height in (.083,.060,.045):
                    high=wp+height*UP
                    if not kin(arm,high,q): continue
                    h=route(robot,arm,high,q)
                    if not h['ok']: continue
                    c=route(robot,arm,wp,q,h['end'])
                    if not c['ok']: continue
                    l=route(robot,arm,high,q,c['end'])
                    if not l['ok']: continue
                    for b,dp,dq,hp,R in sorted(land,key=lambda v:abs(v[0]-a)):
                        v=route(robot,arm,hp,dq,l['end'])
                        if v['ok'] and route(robot,arm,dp,dq,v['end'])['ok']:
                            return (arm,wp,q,high,hp,R,dp,goal,S)
                    break
    return None

def choose(robot,items,cache,variant=0):
    order=sorted(range(3),key=lambda j:abs(items[j]['p'][0])+.90*max(0.,items[j]['p'][1]+.18)+.16*sum(dist(items[j],v) for v in items)); partial=None
    for rank,j in enumerate(order):
        base=items[j]
        if base['n'][2]<.97: continue
        rest=sorted([v for k,v in enumerate(items) if k!=j],key=lambda v:(v['n'][2],-dist(v,base)))
        for seq in (rest,rest[::-1]):
            first=search(robot,seq[0],base,.041,cache,variant,rank!=0,items)
            if first is None: continue
            if partial is None: partial=(base,list(seq),[first,None])
            second=search(robot,seq[1],base,.061,cache,variant,rank!=0,items)
            if second is not None: return base,list(seq),[first,second]
    return partial

def hold(robot,a,count):
    for _ in range(count): robot.step_joint_delta(a,[0.]*6)

def clipnorm(v,lim): return v*min(1.,lim/max(.000001,np.linalg.norm(v)))

def at_hover(robot,src,goal,top):
    fits=[]; r=src['r']
    for v in read(robot,True):
        pts=v['pts']; pts=pts[pts[:,2]>top['p'][2]+.022]
        fit=rim_fit(pts,goal,r,True)
        if fit is not None: fits.append(fit)
    return fits[0] if len(fits)==1 else None

def execute(robot,src,base,plan,reloc=False):
    arm,wp,q,high,hp,R,dp,goal,S=plan; dq=quat(R)
    def go(label,p,ori,slow=True): return robot.move(label,arm,p,ori,slow=slow)
    if robot.opening(arm)<.9: robot.gripper(arm,1)
    if not go('approach',high,q,False) or not go('contact',wp,q): return 'retry' if robot.retreat_home(arm) else 'stop'
    robot.preclose_servo(arm,wp,q,max_steps=6); robot.gripper(arm,0); robot.steady_close(arm)
    def restore():
        if go('recover_source',high,q) and go('recover_lower',wp,q):
            robot.gripper(arm,1); go('recover_clear',high,q)
            if robot.retreat_home(arm): return 'retry'
        return 'stop'
    if not go('lift',high,q): return restore()
    if not go('stack_hover',hp,dq): return restore()
    if not reloc:
        expected=goal+hp-dp; fit=at_hover(robot,src,expected,base)
        if fit is not None:
            center,normal=fit; err=expected-center
            corr=np.r_[clipnorm(.85*err[:2],.036),np.clip(.70*err[2],-.008,.017) if abs(err[2])>.013 else 0.]
            # For a clearly inclined rim, level it about its observed center,
            # not about the wrist origin. Try translation only if IK objects.
            Ts=[]
            if .84<normal[2]<.972: Ts.append(swing(normal,UP))
            Ts.append(np.eye(3))
            if np.linalg.norm(corr[:2])>.009 or abs(corr[2])>.007 or len(Ts)>1:
                ok=False
                for T in Ts:
                    qq=quat(T@R); rot=(T-np.eye(3))@(hp-center)
                    for scale in (1.,.55):
                        diff=rot+scale*corr; hh=hp+diff; dd=dp+diff; v=route(robot,arm,hh,qq)
                        if v['ok'] and route(robot,arm,dd,qq,v['end'])['ok'] and go('align_over_rim',hh,qq):
                            hp,dp,dq=hh,dd,qq; ok=True; break
                    if ok: break
    if not go('stack_release_position',dp,dq): return restore()
    hold(robot,arm,3); robot.gripper(arm,1)
    if robot.opening(arm)<.85: robot.gripper(arm,1)
    hold(robot,arm,2)
    if not go('stack_clear',hp,dq): go('stack_clear_short',dp+.024*UP,dq)
    return 'released' if robot.retreat_home(arm) else 'stop'

def relocate(robot,items,cache):
    for cx,cy in ((0.,-.19),(.015,-.255),(-.07,-.18)):
        if min(np.linalg.norm(v['p'][:2]-[cx,cy]) for v in items)<.155: continue
        for j in sorted(range(3),key=lambda k:abs(items[k]['p'][0]-cx)):
            b=items[j]; target=marker([cx,cy,b['p'][2]],b['r']); rest=[v for k,v in enumerate(items) if k!=j]
            rp=search(robot,b,target,.008,cache,short=True)
            if rp is None: continue
            plans=[search(robot,v,target,z,cache,short=True) for v,z in zip(rest,(.041,.061))]
            if any(v is None for v in plans): continue
            if execute(robot,b,target,rp,True)!='released': return False
            near=[v for v in read(robot,True) if dist(v,target)<.062]
            if not near: return False
            return min(near,key=lambda v:dist(v,target)),rest,[None,None]
    return None

def policy(robot,memory):
    scene=read(robot)
    if len(scene)!=3: scene=read(robot,True)
    if len(scene)!=3: return 'three_rims_not_resolved'
    refs=list(scene); cache={}; design=choose(robot,scene,cache)
    if (design is None or design[2][1] is None) and robot.remaining_steps()>570:
        alt=relocate(robot,scene,cache)
        if alt is False: return 'base_transfer_rejected'
        if alt is not None: design=alt
    if design is None: return 'no_connected_transfer'
    floor,pending,plans=design; top=floor; fails=0
    for _ in range(7):
        if robot.remaining_steps()<120: return 'transfer_budget_reached'
        b=pending[0]; pl=plans[0]
        if pl is None: pl=search(robot,b,top,.041,cache,fails,neighbors=[top]+pending)
        if pl is None: pl=search(robot,b,top,.034,cache,fails+1,neighbors=[top]+pending)
        if pl is None: return 'no_connected_transfer'
        result=execute(robot,b,top,pl)
        if result=='stop': return 'return_path_rejected'
        seen=read(robot,True)
        if not seen: seen=read(robot,True)
        if result=='retry':
            fails+=1; near=[v for v in seen if dist(v,b)<.066 and dist(v,top)>.10]
            if near: pending[0]=min(near,key=lambda v:dist(v,b))
            plans[0]=None; continue
        first=len(pending)==2
        if len(seen)==3:
            i,j=min(((0,1),(0,2),(1,2)),key=lambda ij:dist(seen[ij[0]],seen[ij[1]])); u,v=seen[i],seen[j]; single=seen[3-i-j]
            sep=dist(u,v); gate=max(.046,.72*min(u['r'],v['r']))
            if sep>gate:
                # If all three centers are distinct, do not assume a vanished
                # source or an immobile base. Estimate any tipped rim first.
                scene=recover_geometry(seen,refs); fails+=1; design=choose(robot,scene,cache,fails)
                if design is None: return 'no_recovery_layout'
                floor,pending,plans=design; top=floor; continue
            low,high=sorted((u,v),key=lambda s:s['p'][2]); sep_single=dist(high,single)
            if max(sep_single,dist(low,single))<gate: return 'stack_sequence_complete'
            if not first or dist(high,top)>.046 or dist(single,pending[-1])>.060:
                z0=floor['p'][2]; xy=.76*high['p'][:2]+.24*low['p'][:2]; z=float(np.clip(high['p'][2],z0+.013,z0+.037))
                top=marker(np.r_[xy,z],high['r']); pending=recover_geometry([single],refs); plans=[None]; fails=0 if first else fails+1; continue
        if first:
            other=pending[1]; rest=list(seen); nextplan=plans[1]
            if rest:
                j=min(range(len(rest)),key=lambda i:dist(rest[i],other))
                if dist(rest[j],other)<.085 and dist(rest[j],top)>.065:
                    upd=rest.pop(j)
                    if dist(upd,other)>.002 or abs(upd['p'][2]-other['p'][2])>.003: nextplan=None
                    other=upd
            near=[v for v in rest if dist(v,top)<.106]
            missed=[v for v in rest if dist(v,top)>.108 and abs(v['p'][2]-b['p'][2])<.025 and dist(v,b)<.086]
            if missed:
                pending[0]=recover_geometry([min(missed,key=lambda v:dist(v,b))],refs)[0]; fails+=1; plans[0]=None; continue
            high=max(near,key=lambda v:v['p'][2]) if near else None
            xy=top['p'][:2] if high is None else (.65*high['p'][:2]+.35*top['p'][:2] if dist(high,top)<.046 else high['p'][:2])
            dz=.020 if high is None else float(np.clip(high['p'][2]-floor['p'][2],.015,.034))
            newtop=marker(np.r_[xy,floor['p'][2]+dz],top['r'])
            if dist(newtop,top)>.002 or abs(dz-.020)>.003: nextplan=None
            pending=[other]; top=newtop; plans=[nextplan]; fails=0; continue
        if len(seen)==2 and dist(seen[0],seen[1])>max(.053,.76*top['r']):
            # Track the pair even if it slid when the gripper opened.
            j=min(range(2),key=lambda i:dist(top,seen[i])-.40*np.clip(seen[i]['p'][2]-floor['p'][2],0,.045)); s=seen[j]
            z0=floor['p'][2]; top=marker(np.r_[s['p'][:2],np.clip(s['p'][2],z0+.014,z0+.036)],s['r']); pending=recover_geometry([seen[1-j]],refs); fails+=1; plans=[None]; continue
        if len(seen)==1 and dist(seen[0],top)>.12 and dist(seen[0],b)<.08:
            pending=recover_geometry(seen,refs); plans=[None]; fails+=1; continue
        return 'stack_sequence_complete'
    return 'transfer_budget_reached'
