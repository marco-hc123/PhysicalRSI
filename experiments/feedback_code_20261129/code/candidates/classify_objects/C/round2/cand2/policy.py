import math
import itertools
import numpy as np

ARMS=('left','right')

def side(a): return -1 if a=='left' else 1
def other(a): return 'right' if a=='left' else 'left'
def norm(v): return float(np.linalg.norm(v))
def unit(v):
    v=np.asarray(v,float);return v/max(norm(v),1e-10)
def wrap(a): return (a+math.pi)%(2*math.pi)-math.pi
Q={'left':unit([.613,-.3593,.6163,.3392]),'right':unit([.3814,-.6197,.3785,.572])}

def mul(a,b):
    w,x,y,z=a;t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+t*x+y*k-z*j,w*j+t*y+z*i-x*k,w*k+t*z+x*j-y*i])
def yaw(q,a): return mul([math.cos(a/2),0,0,math.sin(a/2)],q)
def tilt(q,a,d):
    dx,dy=unit(d);s=math.sin(a/2)
    return mul([math.cos(a/2),dy*s,-dx*s,0],q)
def forward(q):
    w,x,y,z=q;return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])
def jaw(q):
    w,x,y,z=q;return np.array([2*(x*y-w*z),1-2*(x*x+z*z)])
def ang(v):return math.atan2(v[1],v[0])
def wrist(t,q):return np.asarray(t,float)-.145*forward(q)
def rot2(v,a):
    c=math.cos(a);s=math.sin(a);return np.array([c*v[0]-s*v[1],s*v[0]+c*v[1]])
def move(R,phase,a,p,q,slow=False):return R.move(phase,a,np.asarray(p,float).tolist(),q.tolist(),slow=slow)
def kin(R,a,p,q):return R.check_ik(a,p.tolist(),q.tolist(),kinematic=True,details=True)['ok']

def pts(o):
    v=np.asarray(o['cloud'],float)
    if v.ndim!=2 or v.shape[1]!=3:return np.empty((0,3))
    return v[np.all(np.isfinite(v),axis=1)]

def read_bins(inst,z):
    ans=[]
    for o in inst:
        if o['category']!='basket':continue
        c=pts(o);p=np.asarray(o['p'][:2],float);quality=0.
        if len(c)>60:
            good=c[(c[:,2]>z+.009)&(c[:,2]<z+.09)]
            if len(good)<45:good=c
            lo,hi=np.percentile(good[:,:2],[.5,99.5],axis=0);sz=hi-lo
            if .205<sz[0]<.29 and .125<sz[1]<.19:
                p=(hi+lo)/2;quality=2.
            elif norm((hi+lo)/2-p)<.045:p=(hi+lo)/2;quality=.5
        if np.all(np.isfinite(p)):ans.append((quality,p.copy()))
    return ans

def centers(samples):
    if not samples:return []
    # Use full, unobstructed rim measurements in preference to partial later boxes.
    groups=[]
    for w,p in sorted(samples,key=lambda e:-e[0]):
        peers=[g for g in groups if norm(g[0][1]-p)<.092]
        if peers:peers[0].append((w,p))
        else:groups.append([(w,p)])
    gpts=[(g[0][0]+.08*min(4,len(g)),np.mean([p for w,p in g if w>=g[0][0]-.1],axis=0)) for g in groups]
    if len(gpts)>=3:
        def merit(tri):
            tri=sorted(tri,key=lambda e:e[1][0]);xy=np.array([p for w,p in tri]);dx=np.diff(xy[:,0]);return sum(w for w,p in tri)-25*np.ptp(xy[:,1])-14*sum(abs(dx-.26))
        tri=max(itertools.combinations(gpts,3),key=merit);return sorted([p for w,p in tri],key=lambda p:p[0])
    spacing=.258;ref=max(gpts,key=lambda e:e[0])[1];origin=ref-np.array([np.clip(round(ref[0]/spacing),-1,1)*spacing,0.]);out=[origin+np.array([i*spacing,0.]) for i in (-1,0,1)]
    for w,p in gpts:
        i=min(range(3),key=lambda i:norm(out[i]-p));out[i]=p
    return out

def describe(o,z):
    c=pts(o);c=c[(c[:,2]>z+.001)&(c[:,2]<z+.100)]
    if len(c)<6:return None
    xy=c[:,:2];m=xy.mean(axis=0);v,U=np.linalg.eigh((xy-m).T@(xy-m)/len(c));uv=(xy-m)@U
    lo,hi=np.percentile(uv,[1.5,98.5],axis=0);dims=hi-lo;mid=(hi+lo)/2;center=m+U@mid
    if dims[1]>.235 or dims[0]>.155:return None
    major=ang(U[:,1]);ratio=v[1]/max(1e-8,v[0]);rel=uv-mid
    # Pick a well supported cross section near the middle, not the midpoint of empty space.
    opts=[]
    for frac in (0.,.13,-.13,.25,-.25):
        u=frac*dims[1];s=abs(rel[:,1]-u)<max(.008,min(.018,.17*dims[1]))
        if s.sum()<4:continue
        a,b=np.percentile(rel[s,0],[8,92]);cand=(a+b)/2
        dist=np.hypot(rel[:,0]-cand,rel[:,1]-u);ix=np.argsort(dist)[:min(10,len(dist))]
        h=float(np.percentile(c[ix,2],80)-z);gap=float(np.mean(dist[ix[:min(4,len(ix))]]))
        score=2.1*gap+.22*abs(u)+.32*max(0.,b-a-.050)-.22*min(h,.055)
        opts.append((score,center+U@np.array([cand,u]),h,gap))
    if not opts:return None
    _,g,h,gap=min(opts,key=lambda k:k[0]);direction=major+math.pi/2
    if gap>.0075 and ratio<3.6:
        # If the cross section is hollow, pinch a wall instead. A radial closing direction puts a finger on either side of it.
        ds=np.linalg.norm(xy-center,axis=1);rr=np.percentile(ds,60);idx=np.argmin(abs(ds-rr)+.35*(c[:,2].max()-c[:,2])+.10*(xy[:,1]-center[1]));patch=np.linalg.norm(xy-xy[idx],axis=1)<.010
        g=np.median(xy[patch],axis=0);direction=ang(g-center);h=float(np.percentile(c[patch,2],80)-z);ratio=max(ratio,2.)
    ht=float(np.clip(h*.55,.010,min(.075,max(.010,h-.004))))
    return dict(cat=o['category'],xy=center,g=g,z=z+ht,major=major,direction=direction,ratio=ratio,L=dims[1],W=dims[0],n=len(c))

def update(inst,T,t,z):
    ds=[]
    for o in inst:
        if o['category']=='basket':continue
        d=describe(o,z)
        if d is not None:ds.append(d)
    used=set()
    for d in sorted(ds,key=lambda d:-d['n']):
        opts=[(norm(r['xy']-d['xy']),i) for i,r in enumerate(T) if r['active'] and i not in used and r['cat']==d['cat']];dist,i=min(opts) if opts else (1.,-1)
        if dist<.043:
            r=T[i];r['seen']=t
            if d['n']>.48*r['n'] or dist>.022 or r['miss']>0:r.update(d)
        else:
            i=len(T);T.append(dict(d,active=True,seen=t,miss=0,last=-20,stage=False))
        used.add(i)

def inside(p,b):return np.all(np.abs(p-b)<[.116,.070])
def mapping(B,T,fixed):
    active=[r for r in T if r['active'] and r['miss']<3];cats=sorted({r['cat'] for r in active if r['cat'] not in fixed},key=lambda c:(-sum(r['cat']==c for r in active),c));free=[i for i in range(len(B)) if i not in fixed.values()];cats=cats[:len(free)];ans=dict(fixed);best=1e20
    for perm in itertools.permutations(free,len(cats)):
        cost=0.
        for c,i in zip(cats,perm):
            b=B[i];items=[r for r in active if r['cat']==c];cc=[]
            for r in items:
                x,y=r['xy'];wrong=abs(b[0])>.125 and x*b[0]<0;extra=0.
                if wrong:extra=np.clip((abs(x)-.045)*10,0,1.8)
                cc.append(abs(x-b[0])+.2*abs(y-b[1])+extra-3.*inside(r['xy'],b))
            cost+=sum(cc)+.38*max(cc)
        if cost<best:best=cost;ans=dict(fixed);ans.update(zip(cats,perm))
    return ans

def survey(R,a,which=0):
    s=side(a)
    for x,y,z in (((.337,-.160,1.087),(.332,-.115,1.045)) if which%2==0 else ((.39,-.218,1.052),(.30,-.212,1.055))):
        if move(R,'approach',a,[s*x,y,z],Q[a]):return True
    return False

def grips(a,r,z):
    s=side(a);base=Q[a];align=wrap(r['direction']-ang(jaw(base)));ys=sorted([align,wrap(align+math.pi)],key=abs);elong=r['ratio']>1.6
    if all(abs(u)>.045 for u in ys):ys.append(0.)
    g=r['g'].copy();ht=r['z'];m=r['miss']
    if m:
        g+=min(.012,.12*r['L'])*(1 if m%2 else -1)*np.array([math.cos(r['major']),math.sin(r['major'])]);ht=max(z+.009,ht-.003)
    out=[]
    for y in ys:
        q0=yaw(base,y);j=jaw(q0);f=unit([-j[1],j[0]]);f=f if f[1]>=0 else -f
        for an,d in ((0.,f),(.29,f),(.48,f),(.47,[np.sign(g[0]) if s*g[0]<0 else -s*.35,1]),(-.22,f)):
            q=tilt(q0,an,d)
            for dh in ((0.,.004) if ht<z+.017 else (0.,)):
                p=wrist([*g,ht+dh],q);cost=.55*abs(math.sin(y-align))*int(elong)+.052*abs(y)+.39*abs(an)+4*dh+.05*(an<0)
                out.append((cost,p,q,g))
    return sorted(out,key=lambda e:e[0])

def approach(R,a,r,z,loose):
    opts=grips(a,r,z);attempts=0
    for _,p,q,g in opts:
        if not kin(R,a,p,q):continue
        for dz in (.070,.050):
            h=p+[0,0,dz]
            if kin(R,a,h,q):
                if move(R,'approach',a,h,q):return p,q,h,g
                attempts+=1;break
        if attempts>=2:break
    if loose:
        for _,p,q,g in opts[:3]:
            h=p+[0,0,.069]
            if move(R,'approach',a,h,q):return p,q,h,g
    return None

def place(R,a,r,b,q,g,z,occ):
    s=side(a);cross=s*b[0]<-.125;middle=abs(b[0])<=.125;long=r['L']>.083 and r['ratio']>2.2
    align=sorted([wrap(-r['major']),wrap(math.pi-r['major'])],key=abs);db=wrap(ang(jaw(Q[a]))-ang(jaw(q)))
    turns=[]
    for y in (align if long else [])+[0.,db,wrap(db+math.pi),wrap(db+.66),wrap(db-.66)]:
        if all(abs(wrap(y-u))>.07 for u in turns):turns.append(y)
    opts=[]
    for y in turns:
        mis=abs(math.sin(r['major']+y));co=abs(math.cos(r['major']+y));rx=(r['L']*co+r['W']*mis)/2;ry=(r['L']*mis+r['W']*co)/2
        mx=float(np.clip(.111-rx,.004,.077));my=float(np.clip(.066-ry,.003,.041));qq=yaw(q,y);off=rot2(g-r['xy'],y)
        for fx,fy in ((.37,0.),(.90,-.45),(-.85,-.30),(0.,.66),(.90,.55),(0.,-.78)):
            slot=b+[s*fx*mx,fy*my];tip=slot+off
            if np.any(abs(tip-b)>[.104,.063]):continue
            crowd=max([max(0.,.062-norm(slot-p)) for p in occ]+[0.])
            if cross:drs=((1.06,[-s*1.65,1]),(1.23,[-s*2.1,1]),(.86,[-s*1.3,1]))
            else:
                d=[-.67*s if middle else 0.,1.];drs=((.47,d),(.67,d),(.28,d),(0.,d),(.86,[-s*.7,1.]),(.68,[-s*1.3,1.]))
            for an,d in drs:
                rot=tilt(qq,an,d)
                for height in (.112,.098):
                    p=wrist([*tip,z+height],rot);score=(.35*mis if long else 0.)+2.6*max(0.,ry-.066)+.048*abs(y)+1.75*crowd+.40*abs(an-(1.08 if cross else .46))+.30*abs(fx*mx)+.55*abs(fy*my)+.019*(height<.10)
                    if middle or cross:score+=1.9*max(0.,p[1]+.035)+1.9*max(0.,.038-s*p[0])
                    opts.append((score,p,rot,slot))
    opts.sort(key=lambda e:e[0]);attempts=0;tested=set()
    for _,p,rot,slot in opts:
        key=tuple(np.round(np.r_[p,rot],2));
        if key in tested:continue
        tested.add(key)
        if len(tested)>(55 if cross else 100):break
        if kin(R,a,p,rot):
            if move(R,'transport',a,p,rot):R.gripper(a,1);return slot
            attempts+=1
            if attempts>=2:break
    if not cross and R.remaining_steps()>24:
        for an in (.66,.38):
            rot=tilt(Q[a],an,[-s*.64 if middle else 0.,1.]);slot=b+[s*(.034 if middle and not long else .01),-.008];p=wrist([*slot,z+.107],rot)
            if move(R,'transport',a,p,rot,True):R.gripper(a,1);return slot
    return None

def stage(R,a,r,q,z,T,B):
    s=side(a);others=[u['xy'] for u in T if u is not r and u['active'] and u['miss']<3];out=[]
    for x in (-s*.038,-s*.005,s*.027):
        for y in (-.213,-.166,-.253):
            xy=np.array([x,y]);clear=min([norm(p-xy) for p in others]+[.3]);out.append((min(clear,.105)-.2*abs(y+.210)-.2*abs(x+s*.035),xy))
    for _,xy in sorted(out,key=lambda e:-e[0])[:5]:
        for rot in (q,Q[a]):
            p=wrist([*xy,z+.047],rot)
            if kin(R,a,p,rot) and move(R,'transport',a,p,rot):R.gripper(a,1);return xy
    return None

def policy(robot,memory):
    R=robot;obs=R.observe_3d();z=float(obs['z_table']);T=[];S=read_bins(obs['instances'],z);update(obs['instances'],T,0,z);busy=set();fixed={};drops=[]
    # Survey each flank with the opposite view and the wrist view available, before allocating the central basket.
    for a in ARMS:
        if R.remaining_steps()<155:break
        if survey(R,a):busy.add(a)
        obs=R.observe_3d(reobserve=True);S+=read_bins(obs['instances'],z);update(obs['instances'],T,0,z)
    B=centers(S);idle=0
    for t in range(1,42):
        if R.remaining_steps()<48 or not B:break
        obs=R.observe_3d(reobserve=idle>0);update(obs['instances'],T,t,z);M=mapping(B,T,fixed);choices=[]
        for r in T:
            if not r['active'] or r['cat'] not in M or r['miss']>=3:continue
            c=r['cat'];j=M[c];b=B[j];p=r['xy'];age=t-r['seen'];x,y=p
            if inside(p,b) or (r['miss'] and r['seen']<=r['last']):continue
            crossed=x*b[0]<0 and abs(b[0])>.13
            val=.51*abs(x-b[0])+.14*abs(y-b[1])+.86*crossed*min(1.,max(0.,(abs(x)-.055)*8))+.34*r['miss']+.04*min(age,10)+.18*(r['n']<35)-.24*(c in fixed)-.42*r['stage']
            if r['miss'] and r['last']==t-1:val+=.24
            choices.append((val,r,j))
        if not choices:
            if idle>=4 or R.remaining_steps()<80:break
            a=ARMS[idle%2];idle+=1
            if idle<=2 and a in busy:R.retreat_home(a);busy.discard(a)
            elif survey(R,a,1):busy.add(a)
            continue
        idle=0;_,r,j=min(choices,key=lambda e:e[0]);b=B[j];x=r['g'][0];c=r['cat'];bx=b[0]
        if abs(bx)>.125 and (x*bx>=0 or abs(x)<.153):pref='left' if bx<0 else 'right'
        else:pref='left' if x<0 else 'right'
        if abs(bx)<.125 and abs(x)<.065 and r['miss']%2:pref=other(pref)
        pose=None
        for a in (pref,other(pref)):
            if side(a)*x<-.165:continue
            pose=approach(R,a,r,z,side(a)*x>-.084)
            if pose is not None:break
        r['last']=t
        if pose is None:
            r['miss']+=1
            if other(pref) in busy:R.retreat_home(other(pref));busy.discard(other(pref))
            continue
        busy.add(a);p,q,h,g=pose
        if R.opening(a)<.82:R.gripper(a,1)
        held=False;lifted=False
        if move(R,'contact',a,p,q):
            R.preclose_servo(a,p.tolist(),q.tolist(),max_steps=6);R.steady_close(a);held=R.opening(a)>.012
            if held:
                lifted=move(R,'lift',a,p+[0,0,.087],q) or move(R,'lift',a,h,q,True);held=R.opening(a)>.012
        if held and lifted:
            occ=[u['xy'] for u in T if u['active'] and inside(u['xy'],b)]+[pos for k,pos in drops if k==j];slot=place(R,a,r,b,q,g,z,occ)
            if slot is not None:
                fixed[c]=j;drops.append((j,slot));r['active']=False;continue
            if side(a)*bx<-.125 and not r['stage'] and R.remaining_steps()>55:
                xy=stage(R,a,r,q,z,T,B)
                if xy is not None:
                    r['xy']=xy.copy();r['g']=xy.copy();r['stage']=True;r['miss']=0;r['seen']=t;r['n']=10
                    R.retreat_home(a);busy.discard(a);continue
        if held and lifted:move(R,'recover_above_source',a,h,q)
        R.gripper(a,1);r['miss']+=1
        if R.remaining_steps()>30:R.retreat_home(a);busy.discard(a)
    for a in ARMS:
        if R.remaining_steps()<2:break
        if R.opening(a)<.82:R.gripper(a,1)
        if a in busy:R.retreat_home(a)
    return 'program_complete'
