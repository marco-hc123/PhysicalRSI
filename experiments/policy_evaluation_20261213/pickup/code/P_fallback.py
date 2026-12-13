import math
import numpy as np


def unit(v):
    v=np.asarray(v,dtype=float)
    return v/max(1e-12,float(np.linalg.norm(v)))

def words(s):
    return ''.join(c if c.isalnum() else ' ' for c in str(s).lower()).split()

def select_instance(instances,text):
    wanted=set(words(text))-{'pick','up','the','by','cm','10','a','object'}
    valid=[o for o in instances if o.get('cloud') is not None and len(o['cloud'])>=3]
    def score(o):
        return 2*len(wanted.intersection(words(o.get('name',''))))+len(wanted.intersection(words(o.get('category',''))))
    return max(valid,key=score) if valid else None

def connected(c):
    ij=np.floor(c[:,:2]/.010).astype(int)
    cells,idx,counts=np.unique(ij,axis=0,return_inverse=True,return_counts=True)
    idx=idx.reshape(-1)
    ids={tuple(cell):i for i,cell in enumerate(cells)}
    seen=set(); best=[]; best_n=0
    for i in range(len(cells)):
        if i in seen: continue
        group=[i]; seen.add(i)
        for k in group:
            x,y=cells[k]
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    j=ids.get((x+dx,y+dy))
                    if j is not None and j not in seen:
                        seen.add(j); group.append(j)
        n=int(counts[group].sum())
        if n>best_n: best,best_n=group,n
    return c[np.isin(idx,best)] if best_n>=max(20,.30*len(c)) else c

def axes(xy):
    ctr=xy.mean(axis=0); _,v=np.linalg.eigh((xy-ctr).T@(xy-ctr))
    return ctr,v[:,1],v[:,0]

def candidates(raw,table,text):
    lex=set(words(text))
    def has(s): return bool(lex.intersection(s.split()))
    tool=has('handled handle whisk spatula shovel spoon fork pan saucepan skillet hammer brush screwdriver ladle racket paddle knife wrench scoop toothbrush opener')
    pan=has('pan saucepan skillet ladle')
    rim=has('cup trophy bowl mug goblet glass vase pot bucket pan saucepan skillet')
    legacy=has('figurine donut doughnut crimper')
    c=raw[(raw[:,2]>=table-.012)&(raw[:,2]<table+.55)]
    if len(c)<15: c=raw
    c=connected(c)
    zhigh=np.percentile(c[:,2],96); raised=c[c[:,2]>table+.005]
    if zhigh>table+.030 and len(raised)>=max(.40*len(c),24): c=connected(raised)
    g=c
    if len(c)>=60:
        _,ids=np.unique(np.floor(c/[.004,.004,.007]).astype(int),axis=0,return_index=True)
        if len(ids)>=35: g=c[ids]
    center,L,N=axes(g[:,:2]); uv=(g[:,:2]-center)@np.column_stack((L,N))
    length,width=np.percentile(uv,98,axis=0)-np.percentile(uv,2,axis=0)
    tall=np.percentile(c[:,2],94)-table
    flat=(np.percentile(c[:,2],97)-np.percentile(c[:,2],3)<.010 and tall<.027 and not legacy)
    result=[]
    def add(loss,xy,z,normal,kind):
        tcp=np.array([xy[0],xy[1],z],dtype=float)
        if not np.all(np.isfinite(tcp)): return
        around=c[np.linalg.norm(c[:,:2]-xy,axis=1)<.065,2]
        clear_z=float(np.percentile(around,97)) if len(around)>=5 else float(z+.015)
        result.append((float(loss),tcp,None if normal is None else unit(normal),kind,clear_z))
    med=np.median(raw,axis=0)
    compact=not tool and not rim and length<.125 and width<.085 and tall<.12
    priority=-2.0 if legacy else (.02 if compact and width>.035 and length<1.6*max(.01,width) else .64)
    add(priority,med[:2],np.clip(med[2]-.025,.785,.835),None,'original')
    def sections(points,bias,kind):
        origin,along,across=axes(points[:,:2]); a=(points[:,:2]-origin)@along; b=(points[:,:2]-origin)@across
        lo,hi=np.percentile(a,[1.5,98.5]); size=hi-lo
        if size<.012: return
        band=np.clip(size*.09,.008,.017)
        def section(at):
            mask=np.abs(a-at)<=band
            if mask.sum()<4: return None
            bl,bh=np.percentile(b[mask],[4,96]); return (bl+bh)*.5,bh-bl,mask
        for f in (.50,.42,.58,.33,.67,.24,.76,.16,.84,.11,.89):
            at=lo+f*size; sec=section(at)
            if sec is None: continue
            mid,w,mask=sec; left=section(at-band); right=section(at+band)
            if left is None or right is None: continue
            slope=np.clip((right[0]-left[0])/(2*band),-.75,.75); norm=unit(across-slope*along)
            xy0=origin+at*along+mid*across; d=np.linalg.norm(c[:,:2]-xy0,axis=1)
            close=d<np.clip(w*.55,.018,.037); near=points[mask,2]
            top=np.percentile(c[close,2],89) if close.sum()>=7 else np.percentile(near,85)
            if kind=='crown': top=max(top,np.percentile(near,75))
            z=max(table+.013,top-np.clip(.009+.24*w,.012,.031))
            if tall<.013: z=max(table+.009,min(z,top+.004))
            loss=bias+6.5*abs(w-.026)+22*max(0,w-.061)+.32*abs(f-.5)
            loss+=5.5*(abs(w-left[1])+abs(w-right[1]))+.09*abs(slope)
            loss+=.09*(min(f,1-f)<.15)+.13*(mask.sum()<8)+10*max(0,.009-w)
            if close.sum()<4: loss+=.35
            add(loss,xy0,z,norm,kind)
            if flat:
                core=(d<.007).sum(); stability=abs(w-left[1])+abs(w-right[1])
                cost=-1.3+15*abs(w-.013)+9*stability+.23*abs(f-.5)+.38*(core<3)+14*float(d.min())
                depth=max(table+.0008,top-.0035)
                add(cost,xy0,depth,norm,'thin'); add(cost+.23,xy0,depth+.005,norm,'thin')
    sections(g,0.,'slice')
    if tall>.070 and len(g)>60:
        cap=g[g[:,2]>=np.percentile(g[:,2],97)-.028]
        if len(cap)>=25: sections(cap,.17 if tool else .02,'crown')
    if rim or (width>.095 and not legacy):
        lip=c[c[:,2]>=np.percentile(c[:,2],97.5)-.023]
        if len(lip)>=15:
            ctr=np.percentile(lip[:,:2],[4,96],axis=0).mean(axis=0)
            for i in range(12):
                t=i*math.pi/6; n=np.array([math.cos(t),math.sin(t)]); tangent=np.array([-n[1],n[0]])
                radial=(lip[:,:2]-ctr)@n; lat=(lip[:,:2]-ctr)@tangent
                front=(abs(lat)<.019)&(radial>.013)
                if front.sum()<4: continue
                r=np.percentile(radial[front],84); edge=front&(radial>=r-.009)
                if edge.sum()<2: continue
                xy0=ctr+n*r+tangent*np.median(lat[edge]); top=np.percentile(lip[edge,2],83)
                base=-.38 if rim and not pan else (.31 if rim else .84)
                add(base+.08*n[1]+.09*(front.sum()<10)+1.5*abs(r-.05),xy0,max(table+.013,top-.019),n,'rim')
    add(.44,np.median(c[:,:2],axis=0),max(table+.013,np.percentile(c[:,2],83)-.018),N,'middle')
    result.sort(key=lambda e:e[0]); return result,np.median(c[:,:2],axis=0),flat,tool

def mul(a,b):
    w,x,y,z=a; v,i,j,k=b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j-x*k+y*v+z*i,w*k+x*j-y*i+z*v])

def shoulder(arm): return np.array([-.32 if arm=='left' else .32,-.48])

def wrist_pose(tcp,q):
    w,x,y,z=q
    shaft=np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])
    return tcp-.145*shaft

def poses(robot,arm,item,mode):
    _,tcp,n,kind,clear_z=item
    base=unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572]); w,x,y,z=base
    base_angle=math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))
    delta=0. if n is None else math.atan2(n[1],n[0])-base_angle
    if mode==0:
        angles=[delta] if n is None else [delta,delta+math.pi]; tilt=0.
    elif mode==1:
        angles=[delta,delta+math.pi]; tilt=.37
    elif mode==2:
        angles=[delta+.48,delta+math.pi-.48,0.,math.pi]; tilt=.17
    elif mode==3:
        angles=[delta,delta+math.pi,delta+.42,delta+math.pi-.42]; tilt=.50
    elif mode==4:
        angles=[delta-.36,delta+math.pi+.36,0.,math.pi]; tilt=.70
    else:
        angles=[delta+.70,delta+math.pi+.70,delta-.70,delta+math.pi-.70]; tilt=.32
    forward=unit(tcp[:2]-shoulder(arm)); opts=[]
    for ang in angles:
        direction=forward
        if kind=='thin' and mode in (1,3,5):
            a=base_angle+ang; direction=np.array([-math.sin(a),math.cos(a)])
            if np.dot(direction,forward)<0: direction=-direction
        tip=[math.cos(tilt/2),direction[1]*math.sin(tilt/2),-direction[0]*math.sin(tilt/2),0.]
        q=unit(mul(tip,mul([math.cos(ang/2),0.,0.,math.sin(ang/2)],base)))
        if q[0]<0: q=-q
        wrist=wrist_pose(tcp,q); q=q.tolist()
        ik=robot.check_ik(arm,wrist.tolist(),q,details=True,kinematic=True)
        if not ik['ok']: continue
        h=max(1.02,wrist[2]+.06) if kind=='original' and mode==0 else max(wrist[2]+.060,clear_z+(wrist[2]-tcp[2])+.038)
        opts.append((ik['joint_cost'],wrist,q,h))
    opts.sort(key=lambda x:x[0]); return opts

def similar(a,b,flat):
    p,n=a; v,m=b
    if np.linalg.norm(p[:2]-v[:2])>(.009 if flat else .022) or abs(p[2]-v[2])>(.0035 if flat else .018): return False
    if n is None or m is None: return n is None and m is None
    return abs(np.dot(n,m))>.89

def sides(x): return ('left','right') if x<=0 else ('right','left')

def approach(robot,items):
    for group in (items[:3],items[3:7]):
        for mode in (0,1,2,3):
            for item,sig in group:
                for arm in sides(item[1][0]):
                    for _,w,q,h in poses(robot,arm,item,mode):
                        for zh in ([h] if mode==0 else [h,max(w[2]+.038,h-.027)]):
                            if robot.move('approach',arm,[float(w[0]),float(w[1]),float(zh)],q):
                                return arm,w,q,item,sig,None,w
    return None

def targets(w,arm):
    inward=unit(shoulder(arm)-w[:2])
    for dz,pull in ((.148,0.),(.138,.030),(.115,0.),(.128,.055)):
        yield [float(w[0]+inward[0]*pull),float(w[1]+inward[1]*pull),float(w[2]+dz)]

def checked_approach(robot,items,flat):
    backups=[]; count=0
    for group in (items[:2],items[2:5],items[5:7]):
        for mode in ((0,1,3,2,4,5) if flat else (0,1,2,3,4)):
            for item,sig in group:
                for arm in sides(item[1][0]):
                    for cost,w,q,h in poses(robot,arm,item,mode):
                        for zh in (h,h-.024):
                            hp=[float(w[0]),float(w[1]),float(zh)]
                            ah=robot.check_ik(arm,hp,q,details=True)
                            if not ah['ok']: continue
                            for offset in ((0.,.006) if flat else (0.,)):
                                cw=w+np.array([0.,0.,offset]); cp=cw.tolist()
                                ch=robot.check_ik(arm,cp,q,start=ah['end'],details=True)
                                if not ch['ok']: continue
                                count+=1; entry=(arm,w,q,item,sig,None,cw)
                                if len(backups)<10: backups.append((hp,entry))
                                for lp in targets(w,arm):
                                    lh=robot.check_ik(arm,lp,q,start=ch['end'],details=True)
                                    if lh['ok']:
                                        if robot.move('approach',arm,hp,q): return arm,w,q,item,sig,lp,cw
                                        break
                            if count>40: break
                        if count>40: break
                    if count>40: break
                if count>40: break
            if count>40: break
        if count>40: break
    for hp,entry in backups:
        if robot.move('approach',entry[0],hp,entry[2]): return entry
    return None

def level_frame(heading,lean,roll):
    # Local X goes along the fingers; at zero roll, local Y (closure) is horizontal.
    a=math.atan2(heading[1],heading[0])*.5; b=(math.pi*.5-lean)*.5; r=roll*.5
    q=unit(mul(mul([math.cos(a),0.,0.,math.sin(a)],[math.cos(b),0.,math.sin(b),0.]),[math.cos(r),math.sin(r),0.,0.]))
    return (q if q[0]>=0 else -q).tolist()

def flat_approach(robot,items,raw,table,attempt):
    # For low objects it is possible for every downward wrist to be outside
    # the workspace while a level-jaw, oblique insertion is within reach.
    anchors=[]
    for item,sig in items:
        xy=item[1][:2].copy(); ds=np.linalg.norm(raw[:,:2]-xy,axis=1)
        if ds.min()>.006:
            # A hollow center: take a patch of actual material instead.
            p=raw[np.argmin(ds),:2]; patch=raw[np.linalg.norm(raw[:,:2]-p,axis=1)<.006]
            xy=np.median(patch[:,:2],axis=0); ds=np.linalg.norm(raw[:,:2]-xy,axis=1)
        if any(np.linalg.norm(xy-a[0])<.005 for a in anchors): continue
        nearest=raw[np.argsort(ds)[:min(14,len(ds))]]
        top=float(np.clip(np.percentile(nearest[:,2],78),table-.002,table+.03))
        anchors.append((xy,top,item,sig))
    if not anchors: return None
    # Include the near end even if many nearly identical central sections score well.
    near=min(anchors,key=lambda a:min(np.linalg.norm(a[0]-shoulder(s)) for s in ('left','right')))
    anchors=[anchors[0]]+([near] if np.linalg.norm(near[0]-anchors[0][0])>.004 else [])+[a for a in anchors[1:] if np.linalg.norm(near[0]-a[0])>.004]
    pairs=[]
    for xy,top,item,sig in anchors[:5]:
        for arm in sides(xy[0]):
            f=unit(xy-shoulder(arm)); n=item[2]; tangent=f
            if n is not None:
                tangent=np.array([-n[1],n[0]])
                if tangent@f<0: tangent=-tangent
            pairs.append((xy,top,item,sig,arm,f,tangent))
    # azimuth mode 0: shoulder ray; 1: object tangent; 2: compromise.
    profiles=[(1.02,2,0.,0.),(1.18,0,0.,0.),(.82,1,0.,0.),(1.36,0,0.,0.),(.60,0,0.,.003),(.12,1,0.,.006),(.97,1,0.,.003),(1.24,2,0.,.004),(.84,0,.30,.004),(1.05,0,-.30,.004),(1.26,3,0.,.003),(1.26,4,0.,.003),(1.43,2,0.,.005),(.38,2,0.,.004),(.78,3,-.45,.006),(.78,4,.45,.006)]
    if attempt%2: profiles=profiles[2:]+profiles[:2]
    backups=[]; full_calls=0
    for warm in (False,True):
        for lean,az,roll,extra in (profiles if not warm else profiles[:8]):
            for xy,top,item,sig,arm,f,tangent in (pairs if not warm else pairs[:4]):
                if az==0: heading=f
                elif az==1: heading=tangent
                elif az==2: heading=unit(f+tangent)
                else: heading=unit(f+(.46 if az==3 else -.46)*np.array([-f[1],f[0]]))
                # Pad corner sits below its center for inclined approaches.
                height=max(table+.003,top-.002)+.005*math.sin(lean)+extra
                if attempt%3==1: height=max(table+.002,height-.003)
                tcp=np.array([xy[0],xy[1],height]); inward=np.r_[-f,0.]; back=np.r_[-heading,0.]
                for flip in (0.,math.pi):
                    q=level_frame(heading,lean,roll+flip); w=wrist_pose(tcp,q)
                    cw=w+np.array([0.,0.,.007 if warm else 0.])
                    if not warm and not robot.check_ik(arm,cw.tolist(),q,details=True,kinematic=True)['ok']: continue
                    for pull,up in ((.038,.047),(.074,.028),(0.,.055)):
                        hp=(cw+pull*(back if pull<.07 else inward)+np.array([0.,0.,up])).tolist()
                        ah=robot.check_ik(arm,hp,q,details=True); full_calls+=1
                        if not ah['ok']: continue
                        ch=robot.check_ik(arm,cw.tolist(),q,start=ah['end'],details=True)
                        if not ch['ok']: continue
                        if len(backups)<6: backups.append((hp,(arm,w,q,item,sig,None,cw)))
                        for pull2,dz in ((.044,.146),(.090,.137),(.124,.118),(0.,.125)):
                            lp=(cw+inward*pull2+np.array([0.,0.,dz])).tolist()
                            if robot.check_ik(arm,lp,q,start=ch['end'],details=True)['ok']:
                                if robot.move('approach',arm,hp,q): return arm,w,q,item,sig,lp,cw
                                break
                    if (backups and full_calls>36) or full_calls>210: break
                if (backups and full_calls>36) or full_calls>210: break
            if (backups and full_calls>36) or full_calls>210: break
        if backups: break
        full_calls=0
    for hp,entry in backups:
        if robot.move('approach',entry[0],hp,entry[2]): return entry
    return None

def try_lift(robot,arm,w,q,original,planned):
    lifted=False
    if planned is not None: lifted=robot.move('lift',arm,planned,q,slow=True)
    if not lifted:
        for dz in ((.14,.12,.106) if original else (.158,.132,.109)):
            zh=max(1.06,w[2]+dz) if original else w[2]+dz
            if robot.move('lift',arm,[float(w[0]),float(w[1]),float(zh)],q,slow=not original):
                lifted=True; break
    if not lifted and robot.opening(arm)>.008:
        inward=unit(shoulder(arm)-w[:2]); climbed=False
        for dz,pull in ((.049,.008),(.068,.024),(.035,0.)):
            v=w+np.array([inward[0]*pull,inward[1]*pull,dz])
            if robot.move('lift',arm,v.tolist(),q,slow=True): climbed=True; break
        if climbed and robot.opening(arm)>.006:
            for dz,pull in ((.148,.034),(.124,.050),(.110,.022)):
                v=w+np.array([inward[0]*pull,inward[1]*pull,dz])
                if robot.move('lift',arm,v.tolist(),q,slow=True): lifted=True; break
    if robot.opening(arm)>.012 or not lifted:
        for extra,dy in ((.211,0.),(.205,-.035),(.239,-.050)):
            if robot.remaining_steps()<5: break
            ok=robot.move('lift',arm,[float(w[0]),float(w[1]+dy),float(w[2]+extra)],q,slow=True)
            if ok and robot.opening(arm)<.012: break

def policy(robot,memory):
    text=robot.instruction().lower(); tried=[]; status='target_not_detected'
    for attempt in range(4):
        if robot.remaining_steps()<26: break
        obs=robot.observe_3d(reobserve=True) if attempt else robot.observe_3d()
        obj=select_instance(obs.get('instances') or [],text)
        if obj is None: status='target_not_detected'; continue
        raw=np.asarray(obj['cloud'],dtype=float)[:,:3]; raw=raw[np.isfinite(raw).all(axis=1)]
        if len(raw)<3: continue
        table=float(obs['z_table']); proposals,ctr,flat,tool=candidates(raw,table,text)
        items=[]; redundant=[]
        for item in proposals:
            p=item[1].copy(); p[:2]-=ctr; sig=(p,item[2])
            if any(similar(sig,s,flat) for s in tried): redundant.append((item,sig)); continue
            if not any(similar(sig,s,flat) for _,s in items): items.append((item,sig))
            if len(items)>=(22 if flat else 7): break
        if not items: items=redundant[:2]
        if not items: break
        best=items[0][0]; x,y=best[1][:2]
        careful=flat or attempt>0 or (tool and best[3]!='original' and abs(x)<.115 and y>-.17)
        used_flat=False
        plan=checked_approach(robot,items,flat) if careful else None
        if plan is None and flat:
            plan=flat_approach(robot,items,raw,table,attempt)
            used_flat=plan is not None
        if plan is None: plan=approach(robot,items)
        if plan is None: status='approach_plans_rejected'; break
        arm,w,q,item,sig,lp,cw=plan; tried.append(sig)
        robot.gripper(arm,1); original=item[3]=='original' and not used_flat
        if robot.move('contact',arm,cw.tolist(),q,slow=not original):
            robot.preclose_servo(arm,w.tolist(),q,max_steps=10 if flat else 8)
            robot.gripper(arm,0)
            if not original and robot.remaining_steps()>20: robot.steady_close(arm)
            try_lift(robot,arm,w,q,original,lp)
            status='lift_unconfirmed'
        else: status='contact_plan_rejected'
        if robot.remaining_steps()<27: break
        robot.gripper(arm,1); robot.retreat_home(arm)
    return status
