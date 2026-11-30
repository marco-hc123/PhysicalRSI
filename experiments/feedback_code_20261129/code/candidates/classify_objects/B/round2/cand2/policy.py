import math
import numpy as np
from itertools import permutations


def unit(a):
    a=np.asarray(a,float)
    return a/max(1e-12,np.linalg.norm(a))


def wrap(a):
    return (a+math.pi)%(2*math.pi)-math.pi


def mult(a,b):
    w,x,y,z=a; v,i,j,k=b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j+y*v+z*i-x*k,w*k+z*v+x*j-y*i])


def axis(i,a):
    q=np.zeros(4);q[0]=math.cos(a/2);q[i]=math.sin(a/2)
    return q


def quat(arm,y=0.,tilt=0.,side=0.):
    base=unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    q=unit(mult(axis(2,side),mult(axis(1,tilt),mult(axis(3,y),base))))
    return (q if q[0]>=0 else -q).tolist()


def cols(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]), np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])


def wrist(p,q):
    return np.asarray(p)-.145*cols(q)[0]


def cloud(o):
    a=np.asarray(o.get('cloud',[]),float)
    if a.ndim!=2 or a.shape[1]<3:return np.empty((0,3))
    a=a[:,:3];return a[np.isfinite(a).all(axis=1)]


def words(s):
    s=str(s).lower()
    for k in '_-/.,:;()[]':s=s.replace(k,' ')
    return s.split()


def stem(w):
    if len(w)>4 and w.endswith('ies'):return w[:-3]+'y'
    if len(w)>3 and w.endswith('s'):return w[:-1]
    return w


def shape(c):
    xy=c[:,:2];m=np.mean(xy,axis=0);v=xy-m
    _,e=np.linalg.eigh(v.T@v);a=v@e
    lo,hi=np.percentile(a,[2,98],axis=0)
    return m,e,a,lo,hi


def bin_info(o,table):
    c=cloud(o);p=np.asarray(o['p'],float);xy=p[:2];e=np.array([1.,0.]);h=np.array([.125,.080]);rim=table+.075
    if len(c)>25:
        m,M,a,lo,hi=shape(c);e=M[:,1];f=np.array([-e[1],e[0]]);axes=np.array([e,f]);uv=(c[:,:2]-m)@axes.T
        lo,hi=np.percentile(uv,[.6,99.4],axis=0);xy=m+(.5*(lo+hi))@axes;h=np.clip((hi-lo)/2,.050,.155)
        rim=float(np.clip(np.percentile(c[:,2],97),table+.048,table+.097))
    else:
        if len(p)>=7:
            u=cols(unit(p[3:7]))[0][:2]
            if np.linalg.norm(u)>.5:e=unit(u)
        axes=np.array([e,[-e[1],e[0]]])
    return dict(xy=xy,axes=axes,half=h,rim=rim,name=str(o.get('name','')))


def inside(x,b,margin=.008):
    return bool(np.all(abs(b['axes']@(x-b['xy']))<b['half']-margin))


def observe(robot,bins,tracks,n,fresh):
    obs=robot.observe_3d(reobserve=fresh);table=float(obs.get('z_table',.765))
    if not .72<table<.81:table=.765
    used=set()
    for o in obs['instances']:
        if 'basket' in str(o.get('category','')).lower():
            b=bin_info(o,table);dd=[np.linalg.norm(v['xy']-b['xy']) for v in bins]
            if dd and min(dd)<.082:bins[int(np.argmin(dd))]=b
            elif len(bins)<3:bins.append(b)
            continue
        c=cloud(o)
        if len(c)<5:continue
        cat=str(o['category']);m,e,a,lo,hi=shape(c);xy=m+e@((lo+hi)*.5)
        opts=[(float(np.linalg.norm(xy-t['xy'])),j) for j,t in enumerate(tracks) if t['cat']==cat and j not in used]
        if opts and min(opts)[0]<.056:j=min(opts)[1];t=tracks[j]
        else:
            j=len(tracks);t=dict(cat=cat,fail=0,wait=0,start=xy.copy(),delivered=False);tracks.append(t)
        used.add(j);t.update(c=c,xy=xy,seen=n,name=str(o.get('name','')),dims=(hi[1]-lo[1],hi[0]-lo[0],np.percentile(c[:,2],90)-table))
    return table


def assign(bins,tracks,locks,instruction):
    free=[i for i in range(len(bins)) if i not in locks.values()];cats=sorted({t['cat'] for t in tracks}-set(locks));n=min(len(cats),len(free))
    if not n:return dict(locks)
    order=sorted(range(len(bins)),key=lambda i:bins[i]['xy'][0]);text=[stem(w) for w in words(instruction)];cost={}
    for cat in cats:
        group=[t for t in tracks if t['cat']==cat];L,W,H=np.median([t['dims'] for t in group],axis=0);H=max(.006,H)
        tok={stem(w) for w in words(cat)};label=tok-{'object','item','category','group','type','class'}
        thin=float(np.clip((.036-H)/.015,0,1)*np.clip((L-.082)/.048,0,1));elong=float(np.clip((L-.080)/.065,0,1));roundness=1.-elong
        if tok & {'utensil','cutlery','fork','knife','spoon','flatware'}:thin=max(thin,.95)
        for i in free:
            b=bins[i];rank=order.index(i) if len(order)==3 else (0 if b['xy'][0]<-.14 else 2 if b['xy'][0]>.14 else 1)
            # Shape prior only breaks the ambiguity when no stronger semantic evidence exists.
            if rank==0:k=1.55-3.65*thin
            elif rank==1:k=-.92*roundness+.94*thin-.17*min(3,len(group))
            else:k=.13-.70*elong+1.30*thin
            bw={stem(w) for w in words(b['name'])}
            if (label-{'0','1','2','3'}) & bw:k-=16
            if tok & {'category','class','group','type'}:
                nums=[int(w) for w in label if w.isdigit() and len(w)==1];allwords=set(w for c in cats+list(locks) for w in words(c))
                if nums and rank==nums[0]-(0 if '0' in allwords else 1):k-=4
            dirs=[{'left','leftmost'},{'middle','center','central','centre'},{'right','rightmost'}][rank]
            for j,w in enumerate(text):
                if w in label:
                    tail=text[j+1:j+7];other=[x for x in tail if x in {'left','leftmost','middle','center','central','centre','right','rightmost'}]
                    if other and other[0] in dirs:k-=12;break
            for t in group:
                if inside(t['start'],b):k-=20
            k+=.45*float(np.mean([np.linalg.norm(t['start']-b['xy']) for t in group]))
            cost[cat,i]=k
    best=None;ans=dict(locks)
    for cs in permutations(cats,n):
        for ids in permutations(free,n):
            v=sum(cost[c,i] for c,i in zip(cs,ids))
            if best is None or v<best:best=v;ans=dict(locks);ans.update(zip(cs,ids))
    return ans


def grasp(t,table):
    c=t['c'];m,e,a,lo,hi=shape(c);mid=(lo+hi)*.5;L=max(.008,hi[1]-lo[1]);W=max(.006,hi[0]-lo[0]);retry=t['fail'];ctr=m+e@mid
    pref=[0.,.15,-.17,.23,-.23][retry%5];opts=[]
    for frac in [pref,0.,-.12,.12,-.22,.22]:
        x=mid[1]+frac*L;d=abs(a[:,1]-x);band=d<=max(min(.016,max(.006,L*.095)),np.partition(d,min(7,len(d)-1))[min(7,len(d)-1)])
        cross=a[band,0];u,v=np.percentile(cross,[9,91]);y=(u+v)/2;xy=m+e@np.array([y,x]);r=np.linalg.norm(c[:,:2]-xy,axis=1);local=c[r<=max(.011,np.partition(r,min(11,len(r)-1))[min(11,len(r)-1)])]
        height=float(np.clip(np.percentile(local[:,2],88)-table,.004,.15));width=v-u
        k=.070*abs(frac-pref)+max(0.,.008-width)*1.6+max(0.,width-.059)*1.25+.60*min(.03,float(r.min()))-.40*min(.033,height)
        opts.append((k,xy,height))
    _,xy,h=min(opts,key=lambda v:v[0]);z=table+np.clip(.49*h+.0005-(.0018 if retry%3==2 else 0.),.008,.082)
    return np.r_[xy,z],ctr,math.atan2(e[1,1],e[0,1]),L,W


def kin(robot,arm,p,q):
    return robot.check_ik(arm,p.tolist(),q,details=True,kinematic=True)


def short_axis_angle(a):
    return (a+math.pi/2)%math.pi-math.pi/2


def picks(robot,arm,tcp,angle,L,W,fail):
    _,v=cols(quat(arm));aim=short_axis_angle(angle+math.pi/2-math.atan2(v[1],v[0]));s=-1 if arm=='left' else 1;long=L>1.32*W
    if long:ys=[aim,wrap(aim+math.pi),aim*.58,0.]
    else:ys=[0.,aim,short_axis_angle(aim+math.pi/2)]
    opts=[];tested=set()
    for tilt in [0.,.29,.51]:
        for y in ys:
            key=(round(y,2),tilt)
            if key in tested:continue
            tested.add(key);q=quat(arm,y,tilt,s*.08 if tilt else 0.);w=wrist(tcp,q);hi=w.copy();hi[2]+=max(.057,.863-tcp[2]);kk=kin(robot,arm,w,q);hk=kin(robot,arm,hi,q)
            if not hk['ok']:
                lower=hi.copy();lower[2]-=.020;lk=kin(robot,arm,lower,q)
                if lk['ok']:hi=lower;hk=lk
            # A small change of height can put a low tabletop grasp back in the IK envelope.
            if not kk['ok'] and tilt==0 and .916<w[2]<.925:
                ww=w.copy();ww[2]+=.003;wk=kin(robot,arm,ww,q)
                if wk['ok']:w=ww;kk=wk
            err=abs(math.sin(y-aim));cost=(1.0 if long else .12)*err+.17*abs(y)+.65*tilt+.07*float(kk['joint_cost'] if kk['ok'] else 0.)+.035*float(hk['joint_cost'] if hk['ok'] else 0.)
            if not hk['ok']:cost+=3.6
            if not kk['ok']:cost+=1.5
            opts.append((cost,w,hi,q,y))
        if any(p[0]<1.25 for p in opts):break
    return sorted(opts,key=lambda a:a[0])


def rotate(x,a):
    cs=math.cos(a);sn=math.sin(a);return np.array([cs*x[0]-sn*x[1],sn*x[0]+cs*x[1]])


def releases(arm,b,tcp,ctr,angle,L,W,y0,others,table):
    s=-1 if arm=='left' else 1;axes=b['axes'];heading=math.atan2(axes[0,1],axes[0,0]);align=short_axis_angle(heading-angle);central=abs(b['xy'][0])<.14;opts=[];used=set()
    for y in [y0,wrap(y0+align),wrap(y0+.65*align),0.]:
        diff=wrap(y-y0);d=angle+diff-heading;ex=.5*np.array([abs(math.cos(d))*L+abs(math.sin(d))*W,abs(math.sin(d))*L+abs(math.cos(d))*W]);room=b['half']-ex-.015
        for off in [0.,.42,-.42,.74,-.74]:
            span=np.maximum(room,0.);center=b['xy']+off*span[0]*axes[0];xy=center-rotate(ctr-tcp[:2],diff);dist=min([np.linalg.norm(center-o) for o in others]+[.12]);side=1 if center[0]*s>b['xy'][0]*s else -1
            incl=[(.40,.15),(.58,.23),(.22,.08),(.74,.27),(0.,0.)] if central else [(.15,.04),(.32,.095),(0.,0.),(.50,.14)]
            for j,(tilt,bank) in enumerate(incl):
                q=quat(arm,y,tilt,s*bank);z=b['rim']+max(.022,tcp[2]-table+.012);w=wrist(np.r_[xy,z],q);key=tuple(np.round(w,3))+tuple(np.round(q,3))
                if key in used:continue
                used.add(key);cost=26.*np.maximum(-room,0).sum()+.19*abs(diff)+abs(off)*(.29 if central and side>0 else .42)+.15*j+5.4*max(0.,.083-dist)
                opts.append((cost,w,q,center))
    return sorted(opts,key=lambda p:p[0])


def stage_spots(arm,b,tcp,L,obs,bins,table):
    options=[];to=1 if b['xy'][0]>0 else -1;q=quat(arm)
    for x in [.015*to,-.016*to,.047*to]:
        for y in [-.198,-.238,-.156,-.265]:
            xy=np.array([x,y]);d=min([np.linalg.norm(xy-a) for a in obs]+[.5]);gap=L*.48+.037
            if d<gap or any(inside(xy,bi,-.035) for bi in bins):continue
            w=wrist(np.r_[xy,max(tcp[2]+.012,table+.025)],q);options.append((abs(y+.20)+.16*abs(x-.02*to)-.2*min(d,.17),w,q,xy))
    return sorted(options,key=lambda p:p[0])


def transfer(robot,t,b,bins,others,obstacles,table,stage_ok):
    tcp,ctr,a,L,W=grasp(t,table);x=tcp[0];bx=b['xy'][0];central=abs(bx)<.14
    dst=('left' if (x if central else bx)<0 else 'right');alt='right' if dst=='left' else 'left';opts=[]
    for arm in [dst,alt]:
        pp=picks(robot,arm,tcp,a,L,W,t['fail']);ss=stage_spots(arm,b,tcp,L,obstacles,bins,table) if stage_ok and not central and abs(x-bx)>.24 else []
        for pc,w,hi,q,y in pp[:3]:
            ds=releases(arm,b,tcp,ctr,a,L,W,y,others,table);good=None
            # Include a range of wrist inclinations, not just the first few lateral slots.
            for idx in list(range(min(10,len(ds))))+list(range(10,min(62,len(ds)),6)):
                v=ds[idx]
                if kin(robot,arm,v[1],v[2])['ok']:good=v;break
            away=max(0.,(x if arm=='left' else -x)-.045);base=pc+12.*away+.38*(arm!=dst)
            if good is not None:
                opts.append((base+.40*good[0],arm,w,hi,q,[good]+ds,ss,False))
            else:
                opts.append((base+4.+1.8*(arm!=dst and not central),arm,w,hi,q,ds,ss,False))
            if ss and arm!=dst and kin(robot,arm,ss[0][1],ss[0][2])['ok']:
                opts.append((base+2.5,arm,w,hi,q,ss,[],True))
        if arm==dst and min([v[0] for v in opts]+[99.])<1.45:break
    chosen=None;tried=set()
    for v in sorted(opts,key=lambda z:z[0]):
        _,arm,w,hi,q,_,_,_=v;key=(arm,tuple(np.round(hi,3)),tuple(np.round(q,3)))
        if key in tried:continue
        tried.add(key)
        if robot.move('approach',arm,hi.tolist(),q):chosen=v;break
        if len(tried)>=5 or robot.remaining_steps()<48:break
    if chosen is None:return None,False
    _,arm,w,hi,q,seq,reserve,staging=chosen;dest=None;staged=False;held=False
    if robot.opening(arm)<.86:robot.gripper(arm,1)
    if robot.move('contact',arm,w.tolist(),q):
        robot.preclose_servo(arm,w.tolist(),q,max_steps=9);robot.steady_close(arm)
        if robot.opening(arm)>.006:
            lift=hi.copy();lift[2]=max(hi[2],w[2]+.863-tcp[2]);ok=robot.move('lift',arm,lift.tolist(),q)
            if not ok and np.linalg.norm(lift-hi)>.009:ok=robot.move('lift',arm,hi.tolist(),q)
            held=bool(ok and robot.opening(arm)>.006)
        if held:
            for li,(lst,stg) in enumerate([(seq,staging),(reserve,True)]):
                if not held or not lst:continue
                tried=set();calls=0;fallback=[]
                for j,v in enumerate(lst[:80]):
                    _,dw,dq,center=v;key=tuple(np.round(dw,3))+tuple(np.round(dq,3))
                    if key in tried:continue
                    tried.add(key)
                    if not kin(robot,arm,dw,dq)['ok']:
                        if len(fallback)<3:fallback.append(v)
                        continue
                    calls+=1
                    gentle=bool(np.linalg.norm(dw[:2]-w[:2])>.21 or abs(np.dot(q,dq))<.89)
                    if robot.move('transport',arm,dw.tolist(),dq,slow=gentle):
                        had=robot.opening(arm)>.006;robot.gripper(arm,1);held=False
                        if had:dest=center.copy();staged=stg
                        break
                    if calls>=4:break
                if held and calls==0:
                    for _,dw,dq,center in fallback[:2]:
                        if robot.move('transport',arm,dw.tolist(),dq):
                            had=robot.opening(arm)>.006;robot.gripper(arm,1);held=False
                            if had:dest=center.copy();staged=stg
                            break
    if held:robot.move('recover_above_source',arm,hi.tolist(),q)
    if robot.opening(arm)<.84:robot.gripper(arm,1)
    robot.retreat_home(arm)
    return dest,staged


def policy(robot,memory):
    bins=[];tracks=[];locked={};history=[];empty=0;stages=0;instruction=robot.instruction()
    for n in range(32):
        if robot.remaining_steps()<43:break
        table=observe(robot,bins,tracks,n,n==0 or empty>0 or n%3==0)
        if len(bins)<3 and n<2:empty+=1;continue
        plan=assign(bins,tracks,locked,instruction);choices=[]
        for t in tracks:
            if t['cat'] not in plan or t['c'] is None or t['seen']<n-1 or t['wait']>n:continue
            b=bins[plan[t['cat']]];xy=t['xy']
            if inside(xy,b):continue
            prev=sum(1 for c,p in history if c==t['cat'] and np.linalg.norm(p-xy)<.030)
            if prev>=4:continue
            dist=np.linalg.norm(b['xy']-xy);cross=abs(b['xy'][0])>.14 and xy[0]*np.sign(b['xy'][0])<-.065
            k=.30*prev+.12*t['fail']+.36*dist+.18*cross+.5*(n-t['seen'])+.44*max(0.,xy[1]+.15)-.22*bool(t.get('staged',False))
            choices.append((k,t,b))
        if not choices:
            empty+=1
            if empty>=3:break
            continue
        empty=0;_,t,b=min(choices,key=lambda v:v[0]);old=t['xy'].copy();history.append((t['cat'],old));obs=[u['xy'] for u in tracks if u is not t and (u['seen']>=n-2 or u['delivered'])];others=[x for x in obs if inside(x,b)]
        dest,staged=transfer(robot,t,b,bins,others,obs,table,stages<4 and not t.get('staged',False))
        if dest is not None:
            locked[t['cat']]=plan[t['cat']];t.update(xy=dest,c=None,fail=0,wait=0,delivered=not staged,staged=staged);stages+=int(staged)
        else:
            t['fail']+=1;t['wait']=n+2;t['c']=None
    return 'program_complete'
