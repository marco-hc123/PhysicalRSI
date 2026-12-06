import math
import itertools
import numpy as np

ARMS=('left','right')
def norm(x): return float(np.linalg.norm(x))
def unit(x): return np.asarray(x,float)/max(norm(x),1e-10)
def sign(a): return -1 if a=='left' else 1
def other(a): return 'right' if a=='left' else 'left'
def wrap(x): return (x+math.pi)%(2*math.pi)-math.pi
BASE={'left':unit([.613,-.3593,.6163,.3392]),'right':unit([.3814,-.6197,.3785,.572])}
def mul(q,r):
    w,x,y,z=q;a,b,c,d=r
    return unit([w*a-x*b-y*c-z*d,w*b+x*a+y*d-z*c,w*c-x*d+y*a+z*b,w*d+x*c-y*b+z*a])
def spin(q,t): return mul([math.cos(t/2),0,0,math.sin(t/2)],q)
def tilt(q,t,d):
    x,y=unit(d);h=math.sin(t/2);return mul([math.cos(t/2),y*h,-x*h,0],q)
def axes(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]),np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])
def jaw(q):
    j=axes(q)[1];return math.atan2(j[1],j[0])
def wrist(pt,q): return np.asarray(pt)-.145*axes(q)[0]
def go(R,label,a,p,q,slow=False):return R.move(label,a,np.asarray(p).tolist(),q.tolist(),slow=slow)
def kin(R,a,p,q): return R.check_ik(a,p.tolist(),q.tolist(),details=True,kinematic=True)['ok']
def path(R,a,p,q,start=None):
    if start is None:return R.check_ik(a,p.tolist(),q.tolist(),details=True)
    return R.check_ik(a,p.tolist(),q.tolist(),start=start,details=True)
def points(o):
    c=np.asarray(o.get('cloud',[]),float)
    if c.ndim!=2 or c.shape[1]<3:return np.empty((0,3))
    c=c[:,:3];return c[np.all(np.isfinite(c),axis=1)]
def measure(C,z,cat):
    C=C[(C[:,2]>z-.004)&(C[:,2]<z+.119)]
    if len(C)<6:return None
    up=C[C[:,2]>z+.0017]
    if len(up)>=max(6,.28*len(C)):C=up
    X=C[:,:2];m=np.mean(X,axis=0);v,E=np.linalg.eigh(np.cov(X.T));Y=(X-m)@E;l,h=np.percentile(Y,[1.8,98.2],axis=0);w,L=h-l
    if L>.239 or w>.135 or L<.005:return None
    p=m+E@((l+h)*.5);ht=np.percentile(C[:,2],95)-z
    return dict(cat=cat,C=C,p=p,E=E,L=float(L),W=float(w),H=float(ht),ratio=float(v[1]/max(1e-9,v[0])),n=len(C))
def feat(r):return np.log(np.maximum([r['L'],r['W'],r['H']],[.013,.007,.008]))
def inbox(p,b):return abs(p[0]-b['p'][0])<.117 and abs(p[1]-b['p'][1])<.073

def binupdate(B,scene,z):
    for o in scene:
        if o['category']!='basket':continue
        P=points(o);C=P[(P[:,2]>z-.014)&(P[:,2]<z+.080)];p=np.array(o['p'][:2],float);q=0
        if len(C)>30:
            l,h=np.percentile(C[:,:2],[.65,99.35],axis=0);s=h-l
            for k,(lo,hi) in enumerate([(.219,.28),(.140,.185)]):
                if lo<s[k]<hi:p[k]=.5*(l[k]+h[k]);q+=1
        if not np.all(np.isfinite(p)):continue
        old=next((b for b in B if abs(p[0]-b['p'][0])<.14),None)
        if old is None:
            if len(B)<3 and all(abs(p[1]-b['p'][1])<.09 for b in B):B.append(dict(p=p,q=q))
        elif q>old['q'] and norm(p-old['p'])<.090:old.update(p=p,q=q)

def install(ds,T,age,aux):
    paired=set()
    for d in sorted(ds,key=lambda x:-x['n']):
        cand=[(norm(r['p']-d['p']),i) for i,r in enumerate(T) if r['live'] and i not in paired and (d['cat']==r['cat'] or r['aux'] or aux)]
        if cand and min(cand)[0]<.044:
            dist,i=min(cand);r=T[i];paired.add(i)
            if not aux or r['aux'] or r['seen']<age-1:
                if aux and not r['aux']:d['cat']=r['cat']
                if r['fail'] or dist>.023 or d['n']>.49*r['n'] or r['aux']:r.update(d)
                r['seen']=age
            r['aux']=r['aux'] and aux
        else:T.append(dict(d,live=True,fail=0,seen=age,last=-100,aux=aux,arm=None,relay=False));paired.add(len(T)-1)

def assign(B,T,fixed):
    rs=[r for r in T if r['live'] and r['fail']<5];free=[i for i in range(len(B)) if i not in fixed.values()];cats=sorted(set(r['cat'] for r in rs)-set(fixed),key=lambda c:(-sum(r['cat']==c for r in rs),c))[:len(free)]
    def cost(c,j):
        b=B[j];x=b['p'][0];s=0.
        for r in rs:
            if r['cat']!=c:continue
            u=r['p'][0];s+=abs(u-x)+(.25*min(1.,abs(u)/.13)+3*max(0,abs(u)-.075) if x*u<0 and abs(x)>.13 else 0.)-3*inbox(r['p'],b)
        return s
    pm=min(itertools.permutations(free,len(cats)),key=lambda pm:sum(cost(c,j) for c,j in zip(cats,pm)));d=dict(fixed);d.update(zip(cats,pm));return d

def target(r,z,k,B):
    X=r['C'][:,:2];E=r['E'];c=r['p'];V=(X-c)@E;u=[0,.13,-.16,.06,-.08][k%5]*r['L'];strip=abs(V[:,1]-u)<max(.010,.12*r['L']);v=np.median(V[strip,0]) if sum(strip)>=4 else 0.;p=c+E@np.array([v,u]);ds=np.linalg.norm(X-p,axis=1);minor=E[:,0];hole=min(ds)>.0065
    if hole:
        ix=np.where(ds<min(ds)+.012)[0];best=ix[np.argmax(r['C'][ix,2]-.25*ds[ix])];near=np.linalg.norm(X-X[best],axis=1)<.009;p=np.median(X[near],axis=0);ds=np.linalg.norm(X-p,axis=1);near=ds<.013
        if sum(near)>=5:minor=np.linalg.eigh(np.cov(X[near].T))[1][:,0]
    near=r['C'][ds<.015];near=near if len(near)>=5 else r['C'][np.argsort(ds)[:max(4,min(15,len(ds)))]];top=float(np.percentile(near[:,2],90));floor=z+(.009 if any(inbox(c,b) for b in B) else 0);h=max(.006,top-floor);gz=floor+min(.082,max(.008,.53*h));gz+=([0,-.002,.004,-.001,.006][k%5]);gz=max(floor+.0065,gz)
    return np.r_[p,gz],math.atan2(minor[1],minor[0]),r['ratio']>1.60 or hole

def pick(R,a,r,z,k,B):
    tcp,minor,aim=target(r,z,k,B);base=BASE[a];s=sign(a);al=wrap(minor-jaw(base));aligned=sorted([al,wrap(al+math.pi)],key=abs);yaws=aligned+[0.,wrap(aligned[0]+.32),wrap(aligned[0]-.32)] if aim else [0.,aligned[0],.76,-.76,1.57,-1.57];D=unit(tcp[:2]-np.array([.31*s,-.46]));nearbin=min([1.]+[norm(np.maximum(abs(tcp[:2]-b['p'])-[.123,.08],0)) for b in B]);opts=[]
    for i,ya in enumerate(yaws):
        q0=spin(base,ya);j=axes(q0)[1];d=unit([-j[1],j[0]]);d=d if d@D>0 else -d
        for ang,dire in [(0,D),(.30,d),(.51,d),(.45,D),(.69,D),(-.25,d)]:
            q=tilt(q0,ang,dire);p=wrist(tcp,q);hi=p+np.r_[-.010*abs(ang)*dire,.087 if nearbin>.045 else .108];cost=.083*abs(ya)+(.61 if aim else .07)*abs(math.sin(ya-al))+.51*abs(ang)+.09*(ang<0)
            if k:
                cost+=.20*(abs(ya)<.08 and not aim)+.20*(ang==0)+.25*(nearbin<.04)*abs(axes(q)[1][1]);cost-=.14*max(0,ang)*float(dire@D)
            opts.append((cost,p,q,hi))
    attempted=0;fallback=[]
    for _,p,q,hi in sorted(opts,key=lambda v:v[0]):
        if not kin(R,a,p+[0,0,.003],q):continue
        if not kin(R,a,hi,q):
            hi=p+[0,0,.062]
            if not kin(R,a,hi,q):continue
        start=path(R,a,hi,q)
        if not start['ok']:continue
        con=path(R,a,p,q,start['end'])
        if not con['ok']:
            fallback.append((p,q,hi));continue
        if go(R,'approach',a,hi,q):return p,q,hi,tcp
        attempted+=1
        if attempted==3:break
    if sign(a)*tcp[0]>-.105:
        for p,q,h in fallback[:1]:
            if go(R,'approach',a,h,q):return p,q,h,tcp
    return None

def deliveries(a,r,b,q,tcp,z,occupied,loss):
    s=sign(a);bx=b['p'][0];base=BASE[a];db=wrap(jaw(base)-jaw(q));theta=math.atan2(r['E'][1,1],r['E'][0,1]);long=r['L']>.084 and r['ratio']>1.8;cross=s*bx<-.13;center=abs(bx)<.13;seen=set();out=[]
    for turn in [0.,db,wrap(db+math.pi),wrap(-theta),wrap(math.pi-theta)]:
        if round(wrap(turn),2) in seen:continue
        seen.add(round(wrap(turn),2));q0=spin(base,wrap(jaw(q)+turn-jaw(base)));a1=theta+turn;c=math.cos(a1);v=math.sin(a1);hx=.5*(abs(c)*r['L']+abs(v)*r['W']);hy=.5*(abs(v)*r['L']+abs(c)*r['W']);mx=max(.001,min(.067,.110-hx));my=max(.001,min(.027,.065-hy));ct=math.cos(turn);st=math.sin(turn);off=np.array([[ct,-st],[st,ct]])@(tcp[:2]-r['p'])
        for dx,dy in [(0,0),(s*mx*.79,0),(-s*mx*.79,.30*my),(s*mx*.45,-.69*my),(0,.65*my),(0,-.8*my)]:
            ctr=b['p']+[dx,dy];gap=min([.2]+[norm(ctr-p) for p in occupied]);D=unit(ctr-np.array([s*.31,-.46]));fd=[-s*(1.1 if center else .12),1.];rots=[(tilt(q0,ang,d),ang) for ang,d in ((.34,fd),(.54,fd),(.75,fd),(0.,fd),(.60,D))];
            if abs(turn)<.01:rots.append((q,.10))
            if cross:rots=[(tilt(q0,ang,[-s,k]),ang) for ang,k in ((.78,.62),(.97,.5),(.66,1.),(1.05,.17))]
            for rot,ang in rots:
                high=.110+min(.029,max(.0,tcp[2]-z-.012))+.011*(loss>0);p=wrist([*(ctr+off),z+high],rot);cost=.25*abs(v)*long+4*max(0,hy-.064)+.062*abs(turn)+.19*abs(ang-.31)+.55*abs(dx)+.67*abs(dy)+2.15*max(0,.077-gap)+.65*(1-abs(q@rot))
                if cross or center:cost+=1.5*max(0,.040-s*p[0])+.77*max(0,p[1]+.01)
                out.append((cost,p,rot,ctr))
    return sorted(out,key=lambda v:v[0])

def deliver(R,a,r,b,q,tcp,z,occ,loss):
    tested=[];alt=None
    for _,p,rot,ctr in deliveries(a,r,b,q,tcp,z,occ,loss):
        if any(norm(p-u)<.011 and abs(rot@v)>.997 for u,v in tested):continue
        if not kin(R,a,p,rot):continue
        if alt is None:alt=(p,rot,ctr)
        if not path(R,a,p,rot)['ok']:continue
        tested.append((p,rot))
        if go(R,'transport',a,p,rot,True):return ctr
        if len(tested)>=3:break
    if alt is not None and sign(a)*b['p'][0]>-.13:
        p,rot,ctr=alt;mid=p+np.r_[.36*(tcp[:2]-b['p']),.027];
        if kin(R,a,mid,rot) and go(R,'transport',a,mid,rot,True) and go(R,'transport',a,p,rot,True):return ctr
    return None

def staging(R,a,r,b,q,z,T):
    s=sign(a);choices=[]
    for x in [-s*.045,-s*.012,s*.021]:
        for y in [-.205,-.265,-.163,-.30]:
            pt=np.array([x,y]);gap=min([.25]+[norm(pt-v['p'])-.27*(r['L']+v['L']) for v in T if v is not r and v['live']]);choices.append((2.2*max(0,.07-gap)+.45*abs(x+s*.045)+abs(y+.205),pt))
    for _,pt in sorted(choices,key=lambda c:c[0]):
        for rot in [BASE[a],q]:
            p=wrist([*pt,z+.055],rot)
            if kin(R,a,p,rot) and go(R,'transport',a,p,rot,True):return pt,rot
    return None

def clusters(C):
    if len(C)<6:return []
    cells,ids=np.unique(np.floor(C[:,:2]/.008).astype(int),axis=0,return_inverse=True);lut={tuple(v):i for i,v in enumerate(cells)};labels=np.full(len(cells),-1,int);n=0
    for i in range(len(cells)):
        if labels[i]>=0:continue
        todo=[tuple(cells[i])];labels[i]=n
        while todo:
            x,y=todo.pop()
            for dx,dy in [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]:
                k=(x+dx,y+dy);j=lut.get(k)
                if j is not None and labels[j]<0:labels[j]=n;todo.append(k)
        n+=1
    lab=labels[ids];return [C[lab==i] for i,k in enumerate(np.bincount(lab)) if k>=6]

def wristcloud(R,a):
    ob=R.observe_wrist(a)
    if isinstance(ob,dict):return points(ob)
    if isinstance(ob,(list,tuple)) and len(ob)==4:return points({'cloud':ob[0]})
    return np.empty((0,3))

def policy(robot,memory):
    R=robot;obs=R.observe_3d();z=float(obs['z_table']);B=[];T=[];bank={};fixed={};drops=[];fails=[];away=set();park={};lost={};idle=0;scans=0
    def head(scene,t):
        binupdate(B,scene,z);ds=[]
        for o in scene:
            if o['category']=='basket':continue
            d=measure(points(o),z,o['category'])
            if d is None:continue
            ds.append(d)
            if d['n']>=30 and d['H']>.005 and not any(inbox(d['p'],b) for b in B):
                fs=bank.setdefault(d['cat'],[]);f=feat(d)
                if len(fs)<22 and all(norm(f-v)>.10 for v in fs):fs.append(f)
        install(ds,T,t,False)
    def see(t):
        scene=R.observe_3d(reobserve=True)['instances'];head(scene,t);return scene
    def infer(C,t,interior=None):
        if not len(C) or not B or not bank:return
        by=float(np.median([b['p'][1] for b in B]));C=C[(abs(C[:,0])<.465)&(C[:,1]>by-.445)&(C[:,1]<by+.16)&(C[:,2]>z+.003)&(C[:,2]<z+.087)];floor=z
        if interior is None:
            for b in B:
                C=C[(abs(C[:,0]-b['p'][0])>.130)|(abs(C[:,1]-b['p'][1])>.086)]
        else:
            b=B[interior];C=C[(abs(C[:,0]-b['p'][0])<.107)&(abs(C[:,1]-b['p'][1])<.061)]
            if len(C)<60:return
            floor=max(z,min(z+.018,float(np.percentile(C[:,2],16))));C=C[C[:,2]>floor+.0055]
        ds=[]
        for part in clusters(C):
            d=measure(part,floor,'');
            if d is None or d['n']<12 or d['L']<.021 or d['W']<.0035:continue
            p=d['p'];f=feat(d);dist=sorted((min(norm((f-v)*[1.26,.98,.72]) for v in vs),c) for c,vs in bank.items() if vs)
            if not dist or dist[0][0]>(.42 if interior is not None else .95):continue
            if any(v['live'] and not v['aux'] and norm(v['p']-p)<.037 and v['seen']>=t-1 for v in T):continue
            score,c=dist[0]
            if interior is not None:
                own=[v for v,k in dist if fixed.get(k)==interior]
                if c not in fixed or fixed[c]==interior or not own or own[0]-score<.66:continue
            d['cat']=c;ds.append(d)
        install(ds,T,t,True)
    def survey(a,t,j):
        s=sign(a);options=[(.350,-.091,.292),(.399,-.217,.294),(.196,-.137,.302),(.052,-.175,.316),(.340,-.032,.310),(.327,-.243,.285)]
        for k in (j%len(options),(j+1)%len(options)):
            x,y,h=options[k];p=np.array([s*x,y,z+h]);q=BASE[a]
            if go(R,'approach',a,p,q):
                away.add(a);park[a]=p[:2];scene=see(t);infer(wristcloud(R,a),t)
                for o in scene:
                    if o['category']=='basket':infer(points(o),t)
                return True
        return False
    def home(a):
        if R.retreat_home(a):away.discard(a);park.pop(a,None);return True
        return False
    head(obs['instances'],0);see(0)
    for a in ARMS:survey(a,0,0)
    if 0<len(B)<3:
        y=np.median([b['p'][1] for b in B]);dx=.26
        if len(B)==2:
            span=abs(B[0]['p'][0]-B[1]['p'][0]);dx=np.clip(span/(2 if span>.39 else 1),.25,.29)
        origin=np.median([b['p'][0]-round(b['p'][0]/dx)*dx for b in B]);
        for k in (-1,0,1):
            x=origin+dx*k
            if len(B)<3 and all(abs(b['p'][0]-x)>.14 for b in B):B.append(dict(p=np.array([x,y]),q=-1))
    for t in range(1,65):
        if R.remaining_steps()<28:break
        scene=see(t);mp=assign(B,T,fixed);opts=[]
        for i,r in enumerate(T):
            if not r['live'] or r['cat'] not in mp:continue
            cat=r['cat'];j=mp[cat];b=B[j];x,y=r['p'];bx=b['p'][0];n=r['fail'];old=[a for c,p,a in fails if c==cat and norm(p-r['p'])<.029]
            if inbox(r['p'],b) or n>=6 or len(old)>=6 or (r['seen']<=r['last'] and n>=2):continue
            for a in ARMS:
                s=sign(a)
                if s*x<-.19 or old.count(a)>=5:continue
                crossing=abs(bx)>.13 and bx*x<0
                cost=.45*abs(x-bx)+.10*abs(y-b['p'][1])+.43*(crossing and abs(x)>.125)+.32*len(old)+.18*old.count(a)+.095*min(7,t-r['seen'])+.10*(r['n']<30)+.10*r['aux']-.30*r['relay']
                cost+=3.2*max(0,-s*x-.015)+2.3*max(0,-s*bx-.03)+.018*(s*x<0)
                if n and r['arm']==a and -.15<s*x<.14:cost+=.27
                opts.append((cost,i,j,a))
        selected=None
        for _,i,j,a in sorted(opts)[:10]:
            r=T[i];b=B[j];k=max(r['fail'],sum(cat==r['cat'] and norm(src-r['p'])<.029 for cat,src,_ in fails));o=other(a)
            if o in park and min(norm(park[o]-r['p']),norm(park[o]-b['p']))<.141 and R.remaining_steps()>65:home(o)
            pose=pick(R,a,r,z,k,B)
            if pose is not None:selected=(r,b,j,a,pose);break
        if selected is None:
            idle+=1
            if idle>15 or R.remaining_steps()<44:break
            a=ARMS[scans%2];scans+=1
            if idle in (1,2) and a in away:home(a)
            else:survey(a,t,1+((scans-1)//2)%5)
            if idle>=3:
                for o in scene:
                    if o['category']=='basket' and B:
                        C=points(o);j=min(range(len(B)),key=lambda j:norm(np.array(o['p'][:2])-B[j]['p']));infer(C,t);infer(C,t,j)
            continue
        idle=0;r,b,j,a,(p,q,h,tcp)=selected;cat=r['cat'];src=r['p'].copy();r.update(last=t,arm=a);away.add(a);park[a]=src;held=False;lifted=False
        if R.opening(a)<.83:R.gripper(a,1)
        if go(R,'contact',a,p,q,r['fail']>0):
            R.preclose_servo(a,p.tolist(),q.tolist(),max_steps=7);R.steady_close(a)
            if R.opening(a)>.0015:
                lifted=go(R,'lift',a,h,q,True) or go(R,'lift',a,p+[0,0,.065],q,True);held=lifted and R.opening(a)>.0015
        if held:
            occ=[pt for idx,pt in drops if idx==j]+[v['p'] for v in T if v['live'] and inbox(v['p'],b)]
            slot=deliver(R,a,r,b,q,tcp,z,occ,lost.get(cat,0))
            if slot is not None:
                secure=R.opening(a)>.001;R.gripper(a,1);park[a]=slot;r['live']=False
                if secure:fixed[cat]=j;drops.append((j,slot.copy()))
                else:lost[cat]=lost.get(cat,0)+1;fails.append((cat,src,a));home(a)
                continue
            if sign(a)*b['p'][0]<-.13 and R.opening(a)>.001:
                rr=staging(R,a,r,b,q,z,T)
                if rr is not None:
                    pt,rot=rr;secure=R.opening(a)>.001;R.gripper(a,1)
                    if secure:
                        turn=jaw(rot)-jaw(q);ct=math.cos(turn);st=math.sin(turn);U=np.array([[ct,-st],[st,ct]]);C=r['C'].copy();C[:,:2]=(C[:,:2]-tcp[:2])@U.T+pt;r.update(C=C,p=pt+U@(src-tcp[:2]),E=U@r['E'],seen=t,relay=True,fail=0)
                    else:r['live']=False
                    home(a);continue
            if not go(R,'recover_above_source',a,h,q,True):go(R,'recover_above_source',a,p+[0,0,.059],q,True)
        R.gripper(a,1);fails.append((cat,src,a));r['fail']+=1
        if not lifted:go(R,'lift',a,h,q)
        if r['fail']>=2 or r['seen']<t:home(a)
    for a in ARMS:
        if a in away and R.remaining_steps()>12 and R.opening(a)>.78:home(a)
    return 'program_complete'
