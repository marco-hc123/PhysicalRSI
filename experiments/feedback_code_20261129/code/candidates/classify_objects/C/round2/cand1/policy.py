import math
import itertools
import numpy as np

ARMS=('left','right')
def unit(x):
    a=np.asarray(x,dtype=float);return a/max(1.e-10,np.linalg.norm(a))
BASE={'left':unit([.613,-.3593,.6163,.3392]),'right':unit([.3814,-.6197,.3785,.572])}
def side(arm):return -1 if arm=='left' else 1
def hand(s):return 'left' if s<0 else 'right'
def other(arm):return 'right' if arm=='left' else 'left'
def wrap(x):return (x+math.pi)%(2*math.pi)-math.pi
def mul(q,r):
    w,x,y,z=q;a,b,c,d=r
    return unit([w*a-x*b-y*c-z*d,w*b+x*a+y*d-z*c,w*c-x*d+y*a+z*b,w*d+x*c-y*b+z*a])
def spin(q,a):return mul([math.cos(a/2),0,0,math.sin(a/2)],q)
def tilt(q,a,d):
    x,y=unit(d);h=math.sin(a/2);return mul([math.cos(a/2),y*h,-x*h,0],q)
def axis(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]),np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])
def jaw(q):
    j=axis(q)[1];return math.atan2(j[1],j[0])
def wrist(pt,q):return np.asarray(pt,dtype=float)-.145*axis(q)[0]
def go(R,ph,a,p,q,slow=False):return R.move(ph,a,np.asarray(p).tolist(),np.asarray(q).tolist(),slow=slow)
def ik(R,a,p,q):return R.check_ik(a,p.tolist(),q.tolist(),details=True,kinematic=True)['ok']
def points(o):
    c=np.asarray(o['cloud'],dtype=float)
    if c.ndim!=2 or c.shape[1]!=3:return np.empty((0,3))
    return c[np.all(np.isfinite(c),axis=1)]
def bins_update(bins,scene,z):
    obs=[]
    for o in scene:
        if o['category']!='basket':continue
        c=points(o);c=c[(c[:,2]<z+.085)&(c[:,2]>z-.012)]
        p=np.array(o['p'][:2],dtype=float);quality=0.
        if len(c)>35:
            lo,hi=np.percentile(c[:,:2],[.7,99.3],axis=0);ext=hi-lo
            if .218<ext[0]<.28:p[0]=(lo[0]+hi[0])/2;quality+=1
            if .138<ext[1]<.185:p[1]=(lo[1]+hi[1])/2;quality+=1
        if np.all(np.isfinite(p)):obs.append((quality,p))
    for qual,p in sorted(obs,key=lambda a:-a[0]):
        j=next((i for i,b in enumerate(bins) if abs(p[0]-b['p'][0])<.14),None)
        if j is not None:
            b=bins[j]
            if qual>b['q'] and np.linalg.norm(p-b['p'])<.085:b.update(p=p,q=qual)
        elif len(bins)<3 and (not bins or abs(p[1]-np.median([b['p'][1] for b in bins]))<.068):bins.append({'p':p,'q':qual})

def describe(o,z):
    c=points(o);c=c[(c[:,2]>=z-.009)&(c[:,2]<=z+.145)]
    if len(c)<8:return None
    xy=c[:,:2];m=np.median(xy,axis=0);v,U=np.linalg.eigh(np.cov(xy.T));uv=(xy-m)@U
    lo,hi=np.percentile(uv,[2,98],axis=0);mid=(hi+lo)*.5
    near=np.abs(uv[:,1]-mid[1])<max(.012,.12*(hi[1]-lo[1]))
    if np.sum(near)>=6:mid[0]=np.median(uv[near,0])
    p=m+U@mid;d=np.linalg.norm(xy-p,axis=1);local=c[d<.018]
    if len(local)<10:local=c[np.argsort(d)[:min(20,len(c))]]
    top=float(np.percentile(local[:,2],90));high=top-z
    gz=z+np.clip(.54*high,.010,max(.010,min(.080,high-.005)))
    return dict(cat=o['category'],p=p,z=float(gz),top=top,angle=math.atan2(U[1,1],U[0,1]),L=float(hi[1]-lo[1]),W=float(hi[0]-lo[0]),ratio=float(v[1]/max(v[0],1.e-9)),n=len(c))

def ingest(inst,bins,tracks,t,z):
    bins_update(bins,inst,z);ds=[]
    for o in inst:
        if o['category']=='basket':continue
        d=describe(o,z)
        if d is not None:ds.append(d)
    pairs=sorted((np.linalg.norm(d['p']-r['p']),i,j) for i,d in enumerate(ds) for j,r in enumerate(tracks) if r['live'] and d['cat']==r['cat'])
    used=set();matched=set()
    for dist,i,j in pairs:
        if dist>.047:break
        if i in used or j in matched:continue
        used.add(i);matched.add(j);d=ds[i];r=tracks[j]
        if r['fail'] or d['n']>.49*r['n'] or dist>.028:r.update(d)
        r['seen']=t
    for i,d in enumerate(ds):
        if i not in used:tracks.append(dict(d,seen=t,fail=0,live=True,last=-99,relay=False))

def inside(p,b):return abs(p[0]-b['p'][0])<.115 and abs(p[1]-b['p'][1])<.071

def mapping(bins,tracks,fixed):
    rlist=[r for r in tracks if r['live'] and r['fail']<3];cats=sorted(set(r['cat'] for r in rlist if r['cat'] not in fixed),key=lambda c:-sum(r['cat']==c for r in rlist));free=[i for i in range(len(bins)) if i not in fixed.values()];cats=cats[:len(free)]
    best=1.e10;ans=dict(fixed)
    for inds in itertools.permutations(free,len(cats)):
        s=0.
        for c,j in zip(cats,inds):
            bx=bins[j]['p'][0]
            for r in rlist:
                if r['cat']!=c:continue
                x=r['p'][0];s+=abs(x-bx)
                if abs(bx)>.13 and bx*x<0:s+=.25*min(1.,abs(x)/.13)+3.*max(0.,abs(x)-.075)
                if inside(r['p'],bins[j]):s-=3.
        if s<best:best=s;ans=dict(fixed);ans.update(zip(cats,inds))
    return ans

def grasps(arm,r,z):
    base=BASE[arm];al=wrap(r['angle']+math.pi/2-jaw(base));ang=sorted([al,wrap(al+math.pi)],key=abs);elong=r['ratio']>1.6
    yaw=ang+[0.,wrap(ang[0]+.24),wrap(ang[0]-.24)] if elong else [0.,ang[0],ang[1],.55,-.55];x,y=r['p'];k=r['fail'];zz=max(z+.009,r['z']-(.004 if k%2 else 0.));out=[]
    for a in yaw:
        q0=spin(base,a);j=axis(q0)[1];d=unit([-j[1],j[0]])
        target=unit([-side(arm)*(.95 if side(arm)*x<-.04 else .24),1.]);d=d if d@target>0 else -d
        for ang2 in (0.,.29,.52,-.23):
            q=tilt(q0,ang2,d);rotcost=.09*abs(a)+(.55 if elong else .14)*abs(math.sin(a-al));cost=rotcost+.6*abs(ang2)+(.07 if ang2<0 else 0.)
            if k and r['ratio']<1.6 and a==0.:cost+=.17
            p=wrist([x,y,zz],q);out.append((cost,p,q))
    return sorted(out,key=lambda o:o[0])

def approach(R,arm,r,z,allow_relax):
    poses=grasps(arm,r,z);tested=set();n=0
    for strict in (True,False):
        if not strict and not allow_relax:break
        for i,(_,p,q) in enumerate(poses):
            if i in tested or (not strict and i>=7):continue
            h=p+[0,0,.075]
            if strict:
                probe=p if p[2]>z+.157 else p+[0,0,.009]
                if not ik(R,arm,probe,q):continue
                if not ik(R,arm,h,q):
                    h=p+[0,0,.057]
                    if not ik(R,arm,h,q):continue
            tested.add(i)
            if go(R,'approach',arm,h,q):return p,q,h
            n+=1
            if n>=3:return None
    return None

def options(arm,r,b,q,z,occ):
    bx,by=b['p'];s=side(arm);center=abs(bx)<.13;cross=s*bx<-.13;base=BASE[arm];yj=jaw(q);db=wrap(jaw(base)-yj);long=r['L']>.087 and r['ratio']>1.8
    turns=[0.,db,wrap(db+math.pi),wrap(-r['angle']),wrap(math.pi-r['angle'])];out=[];seen=set()
    for turn in turns:
        turn=wrap(turn);key=round(turn,2)
        if key in seen:continue
        seen.add(key);q0=spin(base,wrap(yj+turn-jaw(base)));a=r['angle']+turn
        hx=.5*(abs(math.cos(a))*r['L']+abs(math.sin(a))*r['W']);hy=.5*(abs(math.sin(a))*r['L']+abs(math.cos(a))*r['W']);dxmax=max(.004,min(.077,.114-hx));dymax=max(.002,min(.032,.071-hy))
        for dx,dy in [(0.,0.),(s*dxmax,-dymax*.65),(-s*dxmax,0.),(s*.52*dxmax,.55*dymax),(0.,-dymax)]:
            slot=b['p']+np.array([dx,dy]);crowd=max([0.]+[max(0.,.074-np.linalg.norm(slot-c)) for c in occ]);forward=[-s*(1.1 if center else .12),1.];poses=[(.35,forward),(.55,forward),(.73,forward),(0.,forward),(.57,[-s,1.])]
            if cross:poses=[(.79,[-s,.62]),(.97,[-s,.5]),(.68,[-s,1.]),(1.04,[-s,.17]),(.55,forward)]
            for ang,d in poses:
                rot=tilt(q0,ang,d);dh=min(.023,max(0.,r['z']-z-.012));p=wrist([*slot,z+.106+dh],rot);mis=(abs(math.sin(a)) if long else 0.)
                cost=.24*mis+3.5*max(0.,hy-.067)+.057*abs(turn)+.24*abs(ang-.37)+.52*abs(dx)+.62*abs(dy)+1.65*crowd
                if cross or center:cost+=1.55*max(0.,.043-s*p[0])+.8*max(0.,p[1]+.012)
                out.append((cost,p,rot,slot))
    return sorted(out,key=lambda e:e[0])

def deposit(R,arm,r,b,q,z,occ):
    opts=options(arm,r,b,q,z,occ);attempts=0;tested=[];cross=side(arm)*b['p'][0]<-.13
    for _,p,rot,slot in opts:
        if not ik(R,arm,p,rot):continue
        if any(np.linalg.norm(p-u)<.012 and abs(rot@v)>.997 for u,v in tested):continue
        tested.append((p,rot));attempts+=1
        if go(R,'transport',arm,p,rot,True):R.gripper(arm,1);return slot
        if attempts>=3:break
    if not cross:
        for ang in (.57,.77):
            s=side(arm);slot=b['p']+np.array([s*(.024 if abs(b['p'][0])<.13 else .008),-.011]);rot=tilt(BASE[arm],ang,[-s*.68,1.]);p=wrist([*slot,z+.11],rot)
            if go(R,'transport',arm,p,rot,True):R.gripper(arm,1);return slot
    return None

def relay(R,arm,r,b,q,z,tracks):
    s=side(arm);candidates=[]
    for x in [-.045*s,-.014*s,.023*s]:
        for y in [-.204,-.252,-.153]:
            pt=np.array([x,y]);gap=min([.25]+[np.linalg.norm(rr['p']-pt)-.24*(r['L']+rr['L']) for rr in tracks if rr is not r and rr['live']]);candidates.append((2.*max(0.,.064-gap)+.55*abs(x+.045*s)+abs(y+.204),pt))
    for _,pt in sorted(candidates,key=lambda t:t[0]):
        qq=BASE[arm];p=wrist([*pt,max(z+.044,r['z']+.025)],qq)
        if not ik(R,arm,p,qq):continue
        if go(R,'transport',arm,p,qq,True):
            R.gripper(arm,1);r['angle']=wrap(r['angle']+jaw(qq)-jaw(q));r.update(p=pt,relay=True,fail=0);return True
    return False

def survey(R,arm,z):
    s=side(arm)
    for x,y,h in [(.345,-.09,.277),(.31,-.14,.294)]:
        if go(R,'approach',arm,[s*x,y,z+h],BASE[arm]):return True
    return False

def policy(robot,memory):
    R=robot;obs=R.observe_3d();z=float(obs['z_table']);bins=[];tracks=[];fixed={};drops=[];away=set();failplaces=[];ingest(obs['instances'],bins,tracks,0,z)
    def see(t,new=False):ingest(R.observe_3d(reobserve=new)['instances'],bins,tracks,t,z)
    see(0,True)
    for arm in ARMS:
        if sum(r['p'][0]*side(arm)>.238 for r in tracks)>=2 and len(bins)==3:continue
        if survey(R,arm,z):away.add(arm);see(0,True)
    if 0<len(bins)<3:
        # Use the measured basket width and the common row when an end of the row is occluded.
        y=float(np.median([b['p'][1] for b in bins]));spacing=.26
        if len(bins)==2:
            span=abs(bins[1]['p'][0]-bins[0]['p'][0]);spacing=float(np.clip(span/(2 if span>.39 else 1),.25,.29))
        origin=float(np.median([b['p'][0]-round(b['p'][0]/spacing)*spacing for b in bins]));
        for k in (-1,0,1):
            x=origin+k*spacing
            if len(bins)<3 and all(abs(b['p'][0]-x)>.14 for b in bins):bins.append({'p':np.array([x,y]),'q':-1})
    idle=0;lastarm=None
    for t in range(1,39):
        if R.remaining_steps()<48:break
        see(t,t%4==0);mp=mapping(bins,tracks,fixed);choices=[]
        for r in tracks:
            if not r['live'] or r['cat'] not in mp:continue
            j=mp[r['cat']];b=bins[j];x,y=r['p'];bx=b['p'][0]
            if inside(r['p'],b):continue
            fails=sum(c==r['cat'] and np.linalg.norm(p-r['p'])<.031 for c,p in failplaces)
            if fails>=3 or r['fail']>=3 or (r['last']>=r['seen'] and r['fail']>0):continue
            crossing=abs(bx)>.13 and x*bx<0
            value=.43*abs(x-bx)+.11*abs(y-b['p'][1])+.63*(crossing and abs(x)>.125)+.55*fails+.075*min(5,t-r['seen'])+.09*(r['n']<40)-.10*sum(k==j for k,_ in drops)-.45*r['relay']
            choices.append((value,r,j))
        if not choices:
            if idle>=4 or R.remaining_steps()<70:break
            arm=ARMS[idle%2];idle+=1
            if arm in away:R.retreat_home(arm);away.discard(arm)
            elif survey(R,arm,z):away.add(arm)
            see(t,True);continue
        idle=0;_,r,j=min(choices,key=lambda e:e[0]);b=bins[j];cat=r['cat'];x=float(r['p'][0]);bx=b['p'][0];s0=-1 if x<0 else 1
        if abs(bx)>.13 and (x*bx>=0 or abs(x)<.155):pref=hand(bx)
        elif abs(x)<.028 and abs(bx)<.13 and lastarm:pref=lastarm
        else:pref=hand(s0)
        pose=None;arm=pref
        for a in (pref,other(pref)):
            if side(a)*x<-.20:continue
            pose=approach(R,a,r,z,side(a)*x>-.115)
            if pose is not None:arm=a;break
        src=r['p'].copy();r['last']=t
        if pose is None:
            r['fail']+=1;failplaces.append((cat,src));a=other(pref)
            if a in away:R.retreat_home(a);away.discard(a)
            continue
        away.add(arm);lastarm=arm;p,q,h=pose;held=False;lifted=False
        if R.opening(arm)<.82:R.gripper(arm,1)
        if go(R,'contact',arm,p,q):
            R.preclose_servo(arm,p.tolist(),q.tolist(),max_steps=6);R.steady_close(arm);held=R.opening(arm)>.009
            if held:
                lifted=go(R,'lift',arm,h,q) or go(R,'lift',arm,p+[0,0,.058],q,True);held=R.opening(arm)>.009
        if lifted and held:
            occ=[pos for k,pos in drops if k==j];occ.extend(rr['p'] for rr in tracks if rr['live'] and inside(rr['p'],b))
            slot=deposit(R,arm,r,b,q,z,occ)
            if slot is not None:
                r['live']=False;fixed[cat]=j;drops.append((j,slot.copy()));continue
            if side(arm)*bx<-.13 and relay(R,arm,r,b,q,z,tracks):
                r['seen']=t;R.retreat_home(arm);away.discard(arm);see(t,True);continue
        failplaces.append((cat,src));r['fail']+=1
        if held and lifted and not go(R,'recover_above_source',arm,h,q,True):
            if not go(R,'recover_above_source',arm,p+[0,0,.051],q,True):break
        R.gripper(arm,1)
        if not lifted:go(R,'lift',arm,h,q)
        if r['fail']>=2:R.retreat_home(arm);away.discard(arm)
    for a in ARMS:
        if R.remaining_steps()<2:break
        if a in away and R.opening(a)>.8:R.retreat_home(a)
    return 'program_complete'
