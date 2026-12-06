import math
import numpy as np
from collections import deque


def unit(x):
    x=np.asarray(x,dtype=float)
    return x/max(1e-12,float(np.linalg.norm(x)))


def words(s):
    return set(''.join(ch if ch.isalnum() else ' ' for ch in str(s).lower()).split())


def target(obs,text):
    wanted=words(text)-set('pick up the a an object by 10 cm'.split())
    best=None; score=-1
    for o in obs.get('instances',[]) or []:
        c=np.asarray(o.get('cloud'),dtype=float)
        if c.ndim!=2 or c.shape[1]<3: continue
        c=c[:,:3]; c=c[np.isfinite(c).all(axis=1)]
        if len(c)<3: continue
        s=2*len(wanted & words(o.get('name','')))+len(wanted & words(o.get('category','')))
        if s>score: best,score=c,s
    return best


def connected(c):
    ij=np.floor(c[:,:2]/.010).astype(int)
    cells,inv,cnt=np.unique(ij,axis=0,return_inverse=True,return_counts=True)
    ids={tuple(cell):i for i,cell in enumerate(cells)}; seen=set(); best=[]; bn=0
    for i in range(len(cells)):
        if i in seen: continue
        g=[i]; seen.add(i)
        for k in g:
            x,y=cells[k]
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    j=ids.get((x+dx,y+dy))
                    if j is not None and j not in seen: g.append(j); seen.add(j)
        n=cnt[g].sum()
        if n>bn: best,bn=g,n
    return c[np.isin(inv,best)] if bn>=max(20,.30*len(c)) else c


def component3(p,t):
    ok=(p[:,2]>t-.018)&(p[:,2]<t+.52)
    if ok.sum()>max(20,.45*len(p)): p=p[ok]
    if len(p)<35: return p
    bins={}
    for i,k in enumerate(np.floor(p/.012).astype(int)): bins.setdefault(tuple(k),[]).append(i)
    rem=set(bins); largest=[]
    while rem:
        todo=deque([rem.pop()]); comp=[]
        while todo:
            k=todo.popleft(); comp.extend(bins[k])
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    for dz in (-1,0,1):
                        j=(k[0]+dx,k[1]+dy,k[2]+dz)
                        if j in rem: rem.remove(j); todo.append(j)
        if len(comp)>len(largest): largest=comp
    return p[largest] if len(largest)>.42*len(p) else p


def axes(xy):
    o=xy.mean(axis=0); _,v=np.linalg.eigh((xy-o).T@(xy-o))
    return o,v[:,1],v[:,0]


def heading(v): return math.atan2(v[1],v[0])


def sections_policy(raw,t,text):
    lex=words(text)
    def has(s): return bool(lex & set(s.split()))
    tool=has('handled handle whisk spatula shovel spoon fork pan saucepan skillet hammer brush screwdriver ladle racket paddle knife wrench scoop toothbrush')
    pan=has('pan saucepan skillet ladle'); rim=has('cup trophy bowl mug goblet glass vase pot bucket pan saucepan skillet'); legacy=has('figurine donut doughnut crimper')
    c=raw[(raw[:,2]>=t-.012)&(raw[:,2]<t+.55)]
    if len(c)<15: c=raw
    c=connected(c); hi=np.percentile(c[:,2],96); raised=c[c[:,2]>t+.005]
    if hi>t+.030 and len(raised)>=max(24,.40*len(c)): c=connected(raised)
    g=c
    if len(c)>=60:
        _,ids=np.unique(np.floor(c/[.004,.004,.007]).astype(int),axis=0,return_index=True)
        if len(ids)>=35: g=c[ids]
    ctr,L,N=axes(g[:,:2]); uv=(g[:,:2]-ctr)@np.column_stack((L,N))
    length,width=np.percentile(uv,98,axis=0)-np.percentile(uv,2,axis=0); tall=np.percentile(c[:,2],94)-t
    result=[]
    def add(loss,xy,z,n,kind):
        d=np.linalg.norm(c[:,:2]-xy,axis=1); area=c[d<.065,2]
        high=np.percentile(area,97) if len(area)>=5 else z+.015
        result.append((float(loss),np.r_[xy,z],None if n is None else heading(n),kind,float(high)))
    med=np.median(raw,axis=0); compact=not tool and not rim and length<.125 and width<.085 and tall<.12
    prior=-2 if legacy else (.02 if compact and width>.035 and length<1.6*max(.01,width) else .64)
    add(prior,med[:2],np.clip(med[2]-.025,.785,.835),None,'original')
    def sweep(points,bias,kind):
        xy=points[:,:2]; orig,along,across=axes(xy); a=(xy-orig)@along; b=(xy-orig)@across
        lo,hi=np.percentile(a,[1.5,98.5]); size=hi-lo
        if size<.012: return
        band=np.clip(size*.09,.008,.017)
        def sec(at):
            m=abs(a-at)<=band
            if m.sum()<4: return None
            ll,hh=np.percentile(b[m],[4,96]); return (ll+hh)*.5,hh-ll,m
        for f in (.50,.42,.58,.33,.67,.24,.76,.16,.84,.11,.89):
            at=lo+f*size; s=sec(at); left=sec(at-band); right=sec(at+band)
            if s is None or left is None or right is None: continue
            mid,w,m=s; slope=np.clip((right[0]-left[0])/(2*band),-.75,.75); n=unit(across-slope*along)
            pos=orig+at*along+mid*across; close=np.linalg.norm(c[:,:2]-pos,axis=1)<np.clip(w*.55,.018,.037)
            near=points[m,2]; top=np.percentile(c[close,2],89) if close.sum()>=7 else np.percentile(near,85)
            if kind=='crown': top=max(top,np.percentile(near,75))
            z=max(t+.013,top-np.clip(.009+.24*w,.012,.031))
            if tall<.013: z=max(t+.009,min(z,top+.004))
            cost=bias+6.5*abs(w-.026)+22*max(0,w-.061)+.32*abs(f-.5)
            cost+=5.5*(abs(w-left[1])+abs(w-right[1]))+.09*abs(slope)+.09*(min(f,1-f)<.15)+.13*(m.sum()<8)+10*max(0,.009-w)+.35*(close.sum()<4)
            add(cost,pos,z,n,kind)
    sweep(g,0.,'slice')
    if tall>.070 and len(g)>60:
        cap=g[g[:,2]>=np.percentile(g[:,2],97)-.028]
        if len(cap)>=25: sweep(cap,.17 if tool else .02,'crown')
    if rim or (width>.095 and not legacy):
        lip=c[c[:,2]>=np.percentile(c[:,2],97.5)-.023]
        if len(lip)>=15:
            ctr=np.percentile(lip[:,:2],[4,96],axis=0).mean(axis=0)
            for i in range(12):
                theta=i*math.pi/6; n=np.array([math.cos(theta),math.sin(theta)]); tan=np.array([-n[1],n[0]])
                rad=(lip[:,:2]-ctr)@n; lat=(lip[:,:2]-ctr)@tan; front=(abs(lat)<.019)&(rad>.013)
                if front.sum()<4: continue
                r=np.percentile(rad[front],84); edge=front&(rad>=r-.009)
                if edge.sum()<2: continue
                pos=ctr+n*r+tan*np.median(lat[edge]); top=np.percentile(lip[edge,2],83)
                base=-.38 if rim and not pan else (.31 if rim else .84)
                add(base+.08*n[1]+.09*(front.sum()<10)+1.5*abs(r-.05),pos,max(t+.013,top-.019),n,'rim')
    center=np.median(c[:,:2],axis=0)
    add(.44,center,max(t+.013,np.percentile(c[:,2],83)-.018),N,'middle')
    return sorted(result,key=lambda e:e[0]),center


def strips(raw,t,failures,attempt,thin):
    p=component3(raw,t); center=np.median(p[:,:2],axis=0); xy=p[:,:2]-center
    _,vec=np.linalg.eigh(xy.T@xy/len(xy)); angle=heading(vec[:,1]); uv=xy@vec
    ext=np.percentile(uv,98,axis=0)-np.percentile(uv,2,axis=0); top=float(np.percentile(p[:,2],97)); height=top-t
    elongated=ext[1]>1.45*max(.01,ext[0]); candidates=[]
    def add(cost,pos,z,ang,high,kind):
        for past,old in failures:
            same=ang is None or old is None or abs(math.cos(old-ang))>.85
            cost+=(1.25 if same else .48)*math.exp(-(np.linalg.norm(past-pos)/(.016 if thin else .034))**2)
        candidates.append((float(cost),np.r_[pos,z],ang,kind,float(high)))
    plainxy=np.median(raw[:,:2],axis=0); plainz=float(np.clip(np.median(raw[:,2])-.025,.785,.835))
    if not thin and max(ext)<.192 and .014<height<.153 and not attempt: add(-3,plainxy,plainz,None,plainz+.026,'plain')
    offsets=[0,.25,-.25,math.pi/2] if elongated else [0,math.pi/4,-math.pi/4,math.pi/2]
    for off in offsets:
        a=angle+off; axis=np.array([math.cos(a),math.sin(a)]); jaw=np.array([-axis[1],axis[0]])
        u=xy@axis; v=xy@jaw; lo,hi=np.percentile(u,[1.5,98.5]); length=max(.012,hi-lo); margin=min(.027,length*.18)
        us=np.linspace(lo+margin,hi-margin,max(3,min(21,int(length/(.008 if thin else .014)))))
        vm=np.percentile(v,[2,98]).mean()
        for uc in us:
            ids=np.flatnonzero(abs(u-uc)<min(.009 if thin else .015,max(.008,length*.14)))
            if len(ids)<6: continue
            high=float(np.percentile(p[ids,2],92)); groups=[(ids,False)]
            if high-t>.046:
                upper=ids[p[ids,2]>=high-.029]
                if len(upper)>=8:
                    order=upper[np.argsort(v[upper])]; cuts=np.where(np.diff(v[order])>.026)[0]+1
                    for sub in np.split(order,cuts):
                        if len(sub)>=max(5,len(ids)*.045): groups.append((sub,True))
            for sub,upper in groups:
                l,h=np.percentile(v[sub],[3,97]); width=h-l; vc=(h+l)*.5; pos=center+uc*axis+vc*jaw
                zhi=float(np.percentile(p[sub,2],89)); z=max(t+.007,zhi-min(.033,max(.011,.49*(zhi-t))))
                if upper: z=max(t+.012,zhi-.020)
                edge=min(uc-lo,hi-uc); cost=9*width+55*max(0,width-.069)+21*max(0,.012-width)
                cost+=.50*abs(uc-(lo+hi)*.5)/(length*.5)+1.4*abs(vc-vm)+37*max(0,min(.034,.22*length)-edge)
                cost+=.14*abs(math.sin(off))*(1.8 if elongated else 1)+.17*upper+.34*(upper and zhi<top-.04)
                near=(abs(u-uc)<.019)&(p[:,2]>z-.005)
                if near.sum()>8:
                    vn=abs(v[near]-vc); cost+=1.4*((vn>max(.032,width*.5+.008))&(vn<max(.058,width*.5+.025))).mean()
                cost+=.15*(len(sub)<12)
                if thin:
                    dist=np.linalg.norm(p[sub,:2]-pos,axis=1); cost+=60*np.percentile(dist,15)+5*abs(width-.014)
                    z=max(t+.004,zhi+(.002,-.002,.008,.004)[attempt%4])
                add(cost,pos,z,a+math.pi/2,high,'thin' if thin else 'strip')
    add(1.75 if attempt else 2.3,plainxy,plainz,None,max(plainz+.03,top),'plain')
    candidates.sort(key=lambda e:e[0]); chosen=[]
    for e in candidates:
        if any(np.linalg.norm(e[1]-q[1])<(.009 if thin else .016) and aligned(e[2],q[2],.91) for q in chosen): continue
        chosen.append(e)
        if len(chosen)>=12: break
    return chosen,top


def aligned(a,b,th):
    if a is None or b is None: return a is None and b is None
    return abs(math.cos(a-b))>th


def similar(a,b):
    p,n=a; u,m=b
    return np.linalg.norm(p[:2]-u[:2])<=.022 and abs(p[2]-u[2])<=.018 and aligned(n,m,.89)


def mul(a,b):
    w,x,y,z=a; v,i,j,k=b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j-x*k+y*v+z*i,w*k+x*j-y*i+z*v])


def cols(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]),np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])


def options(robot,arm,item,style,mode):
    _,tcp,ang,kind,_=item
    base=unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572]); d=0. if ang is None else ang-heading(cols(base)[1]); pi=math.pi
    yaws=[d,d+pi] if ang is not None else [0.]
    if style=='local':
        tilt=(0.,.37,.17)[mode]; shoulder=[-.32 if arm=='left' else .32,-.48]
        if mode==1: yaws=[d,d+pi]
        if mode==2: yaws=[d+.48,d+pi-.48,0.,pi]
    else:
        shoulder=[-.34 if arm=='left' else .34,-.52]
        tilt=(0.,.34,.63,.78,.96,.48)[mode]
        if ang is None and mode: yaws=[0.,1.25,-1.25]
        if style=='thin' and mode>=4: yaws+=[d+.43,d-.43,d+pi+.43,d+pi-.43]
    fwd=unit(tcp[:2]-shoulder); opts=[]
    for yaw in yaws:
        rot=mul([math.cos(yaw/2),0.,0.,math.sin(yaw/2)],base); direct=fwd
        if style=='thin' and mode in (1,3,4):
            j=cols(rot)[1]; tangent=unit([-j[1],j[0]])
            direct=tangent if tangent@fwd>=0 else -tangent
        st=math.sin(tilt*.5); q=mul([math.cos(tilt*.5),direct[1]*st,-direct[0]*st,0.],rot)
        if style=='local': q=unit(q)
        if q[0]<0: q=-q
        shaft,jaw=cols(q); w=tcp-.145*shaft
        if style!='local': w[2]+=.021*abs(jaw[2])
        quat=q.tolist(); ik=robot.check_ik(arm,w.tolist(),quat,details=True,kinematic=True)
        if ik['ok']: opts.append((ik['joint_cost'],w,quat))
    return sorted(opts,key=lambda x:x[0])


def grasp(robot,items,style,top,attempt):
    local=style=='local'; thin=style=='thin'
    groups=(items[:3],items[3:7]) if local else (items[:2],items[2:6],items[6:])
    moves=0; contacts=0
    for group in groups:
        for mode in (range(6) if thin else range(3)):
            for item in group:
                _,tcp,ang,kind,high=item
                for arm in (('left','right') if tcp[0]<=0 else ('right','left')):
                    for _,w,q in options(robot,arm,item,style,mode):
                        if local:
                            pre=max(1.02,w[2]+.06) if kind=='original' and mode==0 else max(w[2]+.060,high+(w[2]-tcp[2])+.038)
                            hs=[pre] if mode==0 else [pre,max(w[2]+.038,pre-.027)]
                        else:
                            pre=max(1.02,w[2]+.06) if kind=='plain' and attempt==0 and mode==0 else w[2]+max(.059,min(.22,max(high,top-.015)-tcp[2]+.044))
                            hs=[pre,w[2]+.044] if mode or kind=='plain' else [pre]
                        for h in hs:
                            if robot.remaining_steps()<15 or moves>=54 or contacts>=4: return None
                            ap=[float(w[0]),float(w[1]),float(h)]
                            if not local and not robot.check_ik(arm,ap,q,kinematic=True,details=True)['ok']: continue
                            moves+=1
                            if not robot.move('approach',arm,ap,q): continue
                            robot.gripper(arm,1); contacts+=1
                            if not robot.move('contact',arm,w.tolist(),q,slow=local and kind!='original'): break
                            robot.preclose_servo(arm,w.tolist(),q,max_steps=8); robot.gripper(arm,0)
                            return arm,w,q,item
    return None


def lift(robot,arm,w,q,item,style):
    kind=item[3]; local=style=='local'; original=kind=='original'; plain=kind=='plain'; x,y,z=map(float,w)
    if local and not original and robot.remaining_steps()>20: robot.steady_close(arm)
    if not local and not plain and robot.opening(arm)>.06 and robot.remaining_steps()>28: robot.steady_close(arm)
    dx=float(np.clip((-.34 if arm=='left' else .34)-x,-.036,.036))
    if local:
        opts=[(x,y,max(1.06,z+a) if original else z+a) for a in ((.14,.12,.106) if original else (.158,.132,.109))]
        extra=[(x,y,z+.211),(x,y-.035,z+.205),(x,y-.050,z+.239)]; threshold=.012
    else:
        opts=[(x,y,round(max(1.06,z+.14),4)),(x,y,round(z+.12,4)),(x,y,round(z+.108,4)),(x+dx,y-.033,round(z+.145,4))]
        extra=[(x,y,z+.208),(x+dx,y-.045,z+.218),(x+dx,y-.024,z+.174)]; threshold=.035
        if style=='thin': opts.extend([(x+dx,y-.036,z+.095),(x+.7*dx,y-.025,z+.060)])
    moved=False
    for pos in opts:
        if robot.remaining_steps()<2: return
        if robot.move('lift',arm,list(pos),q,slow=local and not original): moved=True; break
    if robot.opening(arm)>threshold or not moved:
        for pos in extra:
            if robot.remaining_steps()<3: return
            if robot.move('lift',arm,list(pos),q,slow=local):
                if robot.opening(arm)<threshold or not local: break


def policy(robot,memory):
    text=robot.instruction(); lex=words(text); tried=[]; failures=[]; status='target_not_detected'
    broad=bool(lex & set('shovel spade scoop spatula paddle turner trowel'.split()))
    for attempt in range(4):
        if robot.remaining_steps()<22: break
        obs=robot.observe_3d(reobserve=True) if attempt else robot.observe_3d(); raw=target(obs,text)
        if raw is None: continue
        t=float(obs.get('z_table',.765))
        if not np.isfinite(t): t=.765
        low,hi=np.percentile(raw[:,2],[2,98]); span=np.percentile(raw[:,:2],98,axis=0)-np.percentile(raw[:,:2],2,axis=0)
        thin=not broad and hi-low<.009 and hi<t+.027 and max(span)<.19 and not (lex & {'crimper','donut','doughnut','figurine'})
        if broad: styles=['strip','local']
        elif thin: styles=['thin','local']
        elif attempt%2: styles=['strip','local']
        else: styles=['local','strip']
        plan=None
        for style in styles:
            if style=='local':
                props,ctr=sections_policy(raw,t,text); items=[]; sigs=[]; redundant=[]
                for item in props:
                    p=item[1].copy(); p[:2]-=ctr; sig=p,item[2]
                    if any(similar(sig,s) for s in tried): redundant.append(item); continue
                    if not any(similar(sig,s) for s in sigs): items.append(item); sigs.append(sig)
                    if len(items)>=7: break
                if not items: items=redundant[:2]
                top=hi
            else:
                items,top=strips(raw,t,failures,attempt,style=='thin')
            plan=grasp(robot,items,style,top,attempt)
            if plan is not None: break
            if robot.remaining_steps()<20: break
        if plan is None:
            status='plans_rejected'; continue
        arm,w,q,item=plan
        failures.append((item[1][:2].copy(),item[2]))
        if style=='local':
            p=item[1].copy(); p[:2]-=ctr; tried.append((p,item[2]))
        lift(robot,arm,w,q,item,style); status='lift_unconfirmed'
        if robot.remaining_steps()<28 or attempt==3: break
        robot.gripper(arm,1); robot.retreat_home(arm)
    return status
