import math
import itertools
from collections import defaultdict
import numpy as np

PI=math.pi
ARMS=('left','right')
BASE={'left':(.613,-.3593,.6163,.3392),'right':(.3814,-.6197,.3785,.572)}

def side(a):return -1 if a=='left' else 1

def unit(x):return np.asarray(x,float)/max(1.e-10,np.linalg.norm(x))

def mul(a,b):
    w,x,y,z=a;t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])

def rot(q):
    w,x,y,z=unit(q);return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def short(x):return (x+PI/2)%PI-PI/2

def wrap(x):return (x+PI)%(2*PI)-PI

def quat(a,y,t=0.,lat=0.,jaw=False):
    q=mul([math.cos(y/2),0,0,math.sin(y/2)],BASE[a]);ax=unit(rot(q)[:2,1]) if jaw else unit([1.,-lat]);ax=ax if ax[0]>=0 else -ax
    u,v=ax*math.sin(t/2);q=mul([math.cos(t/2),u,v,0],q);return (q if q[0]>=0 else -q).tolist()

def link(t,q):return np.asarray(t)-.145*rot(q)[:,0]

def ik(r,a,p,q):return r.check_ik(a,p.tolist(),q,kinematic=True,details=True)

def move(r,s,a,p,q,slow=False):return bool(r.move(s,a,p.tolist(),q,slow=slow))

def xy(o):return np.asarray(o['p'][:2],float)

def cloud(p):
    p=np.asarray(p,float)
    if p.ndim<2 or p.shape[-1]<3:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];return p[np.isfinite(p).all(axis=1)]

def pts(o):return cloud(o.get('cloud',[]))

def gap(p,b):return np.linalg.norm(np.maximum(abs(p-b[0])-b[1],0.))

def inside(p,b):return bool(np.all(abs(p-b[0])<b[1]-.007))

def update(scene,bins):
    for o in sorted((v for v in scene if v['category']=='basket'),key=lambda v:v['p'][0]):
        p=pts(o)
        if len(p)>25:
            l,h=np.percentile(p,[1,99],axis=0);c=(l[:2]+h[:2])/2;half=(h-l)[:2]/2;z=h[2]
        else:c=xy(o);half=np.array([.125,.081]);z=o['p'][2]+.036
        b=(c,np.clip(half,.062,.155),float(np.clip(z,.815,.89)));ds=[np.linalg.norm(c-k[0]) for k in bins]
        if min(ds,default=1.)>.15:bins.append(b)
        elif .012<min(ds)<.092:
            i=int(np.argmin(ds));bins[i]=b if max(abs(bins[i][1]-b[1]))<.016 else bins[i]

def shape(o,table,n=0,bins=()):
    p=pts(o);v=p[:,:2];mu=v.mean(0);e,E=np.linalg.eigh((v-mu).T@(v-mu)/len(v));uv=(v-mu)@E;lo,hi=np.percentile(uv,[1.5,98.5],axis=0);m=(lo+hi)*.5;d=hi-lo;cen=mu+E@m;ratio=e[1]/max(1.e-9,e[0]);thin=ratio>3 and d[1]>.076 and d[0]<.032
    pref=m[1]+(0.,.19,-.22,.30,-.30,.08)[n%6]*d[1];slices=[]
    for f in (0.,-.09,.09,-.18,.18):
        u=np.clip(pref+f*d[1],lo[1]+.12*d[1],hi[1]-.12*d[1]);band=uv[abs(uv[:,1]-u)<np.clip(.145*d[1],.008,.021)]
        if len(band)>=4:
            l,h=np.percentile(band[:,0],[5,95]);at=mu+E@[(l+h)/2,u];g=min((gap(at,b) for b in bins),default=1.)
            slices.append((.7*abs(u-pref)+.64*max(0,h-l-.058)+(.96 if thin else .48)*max(0,.054-g),at))
    at=min(slices,key=lambda v:v[0])[1] if slices else cen;near=p[np.linalg.norm(v-at,axis=1)<.021];top=np.percentile((near if len(near)>=4 else p)[:,2],90);bot=np.clip(np.percentile(p[:,2],4),table,table+.018);z=bot+.46*max(.004,top-bot)
    z=np.clip(z+.0025+(0.,.002,-.003)[n%3],table+.005,table+.025) if thin else np.clip(z-.002*(n%2),table+.007,max(table+.008,top-.001))
    return np.r_[at,z],math.atan2(E[1,1],E[0,1]),ratio,d,np.r_[cen-at,0.],thin

def feat(o,table):
    d=shape(o,table)[3];return np.log(np.maximum([d[1],d[0],np.percentile(pts(o)[:,2],96)-table],[.013,.006,.006]))*[1.4,1.15,.79]

def remember(models,c,f):
    g=models.setdefault(c,[])
    if min((np.linalg.norm(f-h) for h in g),default=9.)>.095:g.append(f)

def dist(f,gs):return min((np.linalg.norm(f-g) for g in gs),default=9.)

def nearest(o,objs):return min(((v,np.linalg.norm(xy(o)-xy(v))) for v in objs),key=lambda k:k[1],default=(None,9.))

def merge(new,old):return list(new)+[v for v in old if nearest(v,new)[1]>.039]

def outside(o,bins):return not any(inside(xy(o),b) for b in bins)

def observe(r,bins,models,table):
    scene=[v for v in r.observe_3d(reobserve=True).get('instances',[]) if np.isfinite(v['p']).all()];update(scene,bins);live=[v for v in scene if v['category']!='basket' and len(pts(v))>=6]
    for v in live:
        if outside(v,bins):remember(models,v['category'],feat(v,table))
    return live

def world(w,ctr,table):
    p=cloud(w.get('cloud',[]) if isinstance(w,dict) else []);p=p[::max(1,len(p)//115000)];cand=[p];T=np.asarray(w.get('extrinsic_matrix',[]) if isinstance(w,dict) else [],float)
    if T.shape==(4,4):cand.extend([p@T[:3,:3].T+T[:3,3],(p-T[:3,3])@T[:3,:3]])
    def support(v):return np.count_nonzero((abs(v[:,2]-table)<.007)&(abs(v[:,0]-ctr[0])<.26)&(abs(v[:,1]-ctr[1])<.24))
    p=max(cand,key=support);return p if support(p)>=30 else p[:0]

def parts(r,a,ctr,table,bins,local=False):
    p=world(r.observe_wrist(a),ctr,table);span=np.array([.144,.145]) if local else np.array([.251,.252]);lo=np.maximum(ctr-span,[-.525,-.416]);hi=np.minimum(ctr+span,[.525,.012]);ok=((p[:,:2]>lo)&(p[:,:2]<hi)).all(axis=1)
    for b in bins:ok&=np.any(abs(p[:,:2]-b[0])>b[1]+[.004,.003],axis=1)
    p=p[ok];g=p[abs(p[:,2]-table)<.008,2];floor=np.median(g) if len(g)>30 else table
    # Grow the survey components above the object-height band as well. A cropped slice of a robot link is not a tabletop object.
    p=p[(p[:,2]>floor+.0028)&(p[:,2]<floor+(.086 if local else .20))];cells=defaultdict(list);keys=np.floor(p[:,:2]/.0057).astype(int)
    for i,(x,y) in enumerate(keys):cells[(x,y)].append(i)
    left=set(cells);out=[]
    while left:
        stack=[left.pop()];ids=[]
        while stack:
            x,y=stack.pop();ids.extend(cells[x,y]);adj=left.intersection([(x+u,y+v) for u in (-1,0,1) for v in (-1,0,1)]);left.difference_update(adj);stack.extend(adj)
        if len(ids)<12:continue
        cc=p[ids];l,h=np.percentile(cc,[1,99],axis=0);d=h-l;c=(l+h)/2
        if not (.006<h[2]-floor<.108 and max(d[:2])>.022 and min(d[:2])>.004 and np.linalg.norm(d[:2])<.218):continue
        if not local and min(min(l[:2]-lo),min(hi-h[:2]))<.003:continue
        if any(abs(c[0]-b[0][0])<b[1][0]+.003 and c[1]>b[0][1]-b[1][1]-.006 for b in bins):continue
        out.append({'p':c.tolist(),'category':None,'cloud':cc,'wrist':True})
    return out

def survey(r,ctr,bins,models,table,cache):
    a=ARMS[int(ctr[0]>=0)];q=quat(a,0);ps=[link(np.r_[ctr,table+z],q) for z in (.218,.183,.153)]
    if any(move(r,'survey',a,p,q) for p in ps if ik(r,a,p,q)['ok']):
        live=observe(r,bins,models,table);cache=merge([v for v in live if outside(v,bins)],cache);fresh=[]
        for v in parts(r,a,ctr,table,bins):
            old,d=nearest(v,cache)
            if d>.039:fresh.append(v)
            elif old['category'] is not None and d<.028:remember(models,old['category'],feat(v,table))
        cache=merge(fresh,cache)
    r.retreat_home(a);return cache

def groups(items,models,mapping,nb,table):
    syn=[s for s in models if s.startswith('view:')];real=[c for c in models if c not in syn and c not in mapping]
    for c in real:
        if syn:
            s=min(syn,key=lambda s:min(dist(f,models[s]) for f in models[c]));ds=min(dist(f,models[s]) for f in models[c])
            if ds<.84 or len(models)>nb:
                syn.remove(s);models.pop(s)
                if s in mapping:mapping[c]=mapping.pop(s)
    fs=[feat(v,table) for v in items if v['category'] is None]
    while fs and len(models)<nb:
        f=max(fs,key=lambda f:min((dist(f,gs) for gs in models.values()),default=9.))
        if min((dist(f,gs) for gs in models.values()),default=9.)<.79:break
        s=next('view:'+str(i) for i in range(nb+1) if 'view:'+str(i) not in models);remember(models,s,f)
    it=iter(fs);cs=[v['category'] if v['category'] is not None else classify(next(it),models) for v in items];return list(zip(items,cs))

def classify(f,models):return min(models,key=lambda c:dist(f,models[c]),default=None)

def assign(pairs,bins,mapping):
    gr=defaultdict(list)
    for v,c in pairs:gr[c].append(xy(v))
    free=[j for j in range(len(bins)) if j not in mapping.values()];cs=sorted(set(gr)-set(mapping)-{None},key=lambda c:(-len(gr[c]),c))[:len(free)]
    def cost(c,b):
        vals=[sum((p-b[0])**2)+(.16+1.35*abs(p[0]) if abs(b[0][0])>.14 and p[0]*b[0][0]<-.006 else 0)-2*inside(p,b) for p in gr[c]];return sum(vals)+.46*max(vals)
    mapping.update(zip(cs,min(itertools.permutations(free,len(cs)),key=lambda js:sum(cost(c,bins[j]) for c,j in zip(cs,js)))))

def finger_cost(tip,R,b):
    fingers=tip+np.array([-.040,.040])[:,None]*R[:,1];pp=np.vstack([fingers,fingers-.049*R[:,0]]);pen=np.min(b[1]+.008-abs(pp[:,:2]-b[0]),axis=1);return 46.*max(0.,max(np.minimum(pen,b[2]+.004-pp[:,2])))

def options(r,a,sh,n,bins):
    tip,theta,ratio,d,off,thin=sh;g=rot(BASE[a])[:,1];delta=short(theta+PI/2-math.atan2(g[1],g[0]));lat=float(np.clip((tip[0]-.3*side(a))*2,-.8,.8));b=min(bins,key=lambda b:gap(tip[:2],b));near=gap(tip[:2],b)<.065
    ya=([delta+PI,delta] if n%3==1 else [delta,delta+PI])+[delta+.25,delta-.25,delta+.70,delta-.70,0.] if ratio>1.38 else [0.,delta,-.65,.65]
    ts=[(0.,False),(.20,True),(-.21,True),(.38,True),(.31,False),(.55,False)] if thin else [(.28 if near else 0.,False),(0. if near else .28,False),(.54,False),(.28,True)]
    tests=[]
    for i,y in enumerate(ya):
        for j,(tilt,jaw) in enumerate(ts):
            q=quat(a,y,tilt,lat,jaw);R=rot(q);actual=link(tip,q);align=abs(short(y-delta)) if ratio>1.38 else .15*abs(wrap(y));score=(1.44 if thin else .93)*align+.012*i+.073*j+(1.85*abs(R[2,1]) if thin else 0.)+(finger_cost(tip,R,b) if near else 0.)
            tests.extend((score+(46 if thin else 24)*dz,actual+[0,0,dz],q,y) for dz in (0.,.004,.009,.015,.023) if dz<=max(.012,.63*(tip[2]-.765)+.008))
    vals=[];seen=set()
    for score,p,q,y in sorted(tests,key=lambda u:u[0]):
        key=tuple(np.round(q,3))
        if key in seen:continue
        k=ik(r,a,p,q)
        if k['ok']:
            hi=next((p+[0,0,h] for h in (.096,.076) if ik(r,a,p+[0,0,h],q)['ok']),None)
            if hi is not None:
                seen.add(key);vals.append((score+.105*min(6,k['joint_cost']),p,hi,q,y))
        if len(vals)>=4:break
    return sorted(vals,key=lambda u:u[0])

def lands(a,b,sh,y,q0,occ):
    tip,theta,ratio,d,off,thin=sh;bc,half,rim=b;long=d[1]>.096;sy=y+short(-theta);lat=float(np.clip((bc[0]-.30*side(a))*2.4,-.92,.92));ys=[sy,y,sy+PI,0.] if long else [y,0.,short(y),-.68,.68];space=np.clip(half-.017-.5*d[::-1],.004,[.060,.031]);spots=[bc+space*[i,j] for i in (-1,0,1) for j in (-.85,0,.85)]
    center=max(spots,key=lambda s:min(np.linalg.norm(s-o) for o in occ)-.20*np.linalg.norm(s-bc)) if occ else bc+[side(a)*min(.014,space[0]) if abs(bc[0])<.10 else 0.,.003];local=rot(q0).T@off;z=rim+(.046 if long else .040)
    for c,tilt,dy in itertools.product([center,bc+[side(a)*min(.044,space[0]),-.012]],(.52,.73,.32,.94,1.14,.13),dict.fromkeys(ys)):
        dq=quat(a,dy,tilt,lat);yield link(np.r_[c,z]-rot(dq)@local,dq),dq,c

def transfer(r,a,q,tip,b,items,table):
    sg=1 if b[0][0]>0 else -1;spots=[np.array([x,y]) for x in (.044*sg,0.,-.035*sg) for y in (-.17,-.225,-.26)]
    for s in sorted(spots,key=lambda s:min((np.linalg.norm(xy(v)-s) for v in items),default=.3),reverse=True):
        dp=link(np.r_[s,max(table+.038,tip[2]+.013)],q);hi=dp+[0,0,.076]
        if ik(r,a,dp,q)['ok'] and move(r,'transfer_above',a,hi,q) and move(r,'transfer_spot',a,dp,q,True):
            r.gripper(a,1);move(r,'clear_transfer',a,hi,q);return True
    return False

def register(r,a,o,sh,n,bins,table):
    tip=sh[0];near,d=nearest(o,parts(r,a,tip[:2],table,bins,True))
    if d>(.047 if o.get('wrist') else .034):return None if o.get('wrist') else np.zeros(2)
    ns=shape(near,table,n,bins);dv=ns[0][:2]-tip[:2];u=np.array([math.cos(sh[1]),math.sin(sh[1])]);v=u[::-1]*[-1,1]
    if sh[5] and ns[2]>2.6 and abs(short(ns[1]-sh[1]))<.35:return v*np.clip(dv@v,-.024,.024)+u*np.clip(dv@u,-.014,.014)
    return np.clip(dv,-.021,.021)*.8 if max(abs(np.log(np.maximum(ns[3],.007)/np.maximum(sh[3],.007))))<.62 else np.zeros(2)

def plan(r,a,sh,n,bins,b,occ,far):
    alt=None
    for _,p,hi,q,y in options(r,a,sh,n,bins):
        ds=lands(a,b,sh,y,q,occ);drop=next((s for s in ds if ik(r,a,s[0],s[1])['ok']),None);k=(p,hi,q,y,drop)
        if drop is not None:
            # Screen the descent from its actual approach configuration on repeat attempts.
            if n:
                route=r.check_ik(a,hi.tolist(),q,details=True)
                if not route['ok'] or not r.check_ik(a,p.tolist(),q,start=route['end']):continue
            if move(r,'approach',a,hi,q):return k
        elif far and alt is None:alt=k
    return alt

def pick(r,o,b,n,items,table,bins,occ,park):
    sh=shape(o,table,n,bins);tip=sh[0];x=tip[0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.6*max(0,-side(a)*x-.03)+.95*max(0,-side(a)*bx-.05)-.18*side(a)*x);order=order[::-1] if n%4==2 and abs(x)<.13 else order;alt=None;k=None
    for a in order:
        if park not in (None,a):r.retreat_home(park);park=None
        k=plan(r,a,sh,n,bins,b,occ,abs(x-bx)>.20)
        if k is not None:
            if k[-1] is not None:break
            alt=(a,k)
        k=None
    if k is None:
        if alt is None:return None,park
        a,k=alt
        if not move(r,'approach',a,k[1],k[2]):r.retreat_home(a);return None,None
    p,hi,q,y,drop=k
    if r.opening(a)<.86:r.gripper(a,1)
    shift=register(r,a,o,sh,n,bins,table) if sh[5] or o.get('verify') else np.zeros(2);at=None;released=False
    if shift is not None:
        target=p+np.r_[shift,0.];target=target if ik(r,a,target,q)['ok'] else p
        if move(r,'contact',a,target,q,True):
            servo=target.copy();servo[2]=max(link(tip,q)[2],target[2]-.005);r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a)
            if move(r,'lift',a,hi,q,True) and r.opening(a)>.0025:
                seq=itertools.chain([drop],lands(a,b,sh,y,q,occ)) if drop is not None else ();tried=0
                for dp,dq,c in seq:
                    if not ik(r,a,dp,dq)['ok']:continue
                    if move(r,'transport',a,dp,dq,True):
                        at=c.copy() if r.opening(a)>.002 else None;r.gripper(a,1);released=True
                        if move(r,'clear_basket',a,dp+[0,0,.036],dq):return at,a
                        break
                    tried+=1
                    if tried>=4:break
                if not released and abs(x-bx)>.18 and r.opening(a)>.003:released=transfer(r,a,q,tip,b,items,table)
    if not released:r.gripper(a,1)
    r.retreat_home(a);return at,None

def policy(robot,memory):
    table=float(robot.observe_3d().get('z_table',.765));table=table if .735<table<.795 else .765;bins=[];models={};mapping={};hist=[];drops=defaultdict(list);cache=observe(robot,bins,models,table);park=None
    if not bins:return 'program_complete'
    outer=sorted(bins,key=lambda b:b[0][0]);sx=[outer[0][0][0],outer[-1][0][0]];front=float(np.median([b[0][1]-b[1][1] for b in bins]));sy=np.clip(front-.14,-.23,-.145)
    for x in sx:cache=survey(robot,np.array([x,sy]),bins,models,table,cache)
    scans=iter([(sx[0]-.035,sy),(sx[1]+.035,sy),(0.,sy),(sx[0],sy-.065),(sx[1],sy-.065),(0.,sy-.06)]);cache=[v for v in cache if outside(v,bins)]
    for t in range(55):
        if robot.remaining_steps()<28:break
        live=observe(robot,bins,models,table);items=merge(live,cache);pairs=groups(items,models,mapping,len(bins),table);assign(pairs,bins,mapping);choices=[]
        for o,c in pairs:
            if c not in mapping:continue
            j=mapping[c];b=bins[j];x=xy(o);past=[k for k,cat,v in hist if c==cat and np.linalg.norm(x-v)<.044];n=len(past)
            if inside(x,b) or n>=6:continue
            delta=x-b[0];cost=delta@delta+.18*(x[0]*b[0][0]<-.011)+.19*n+.066*(t-1 in past)+.026*bool(o.get('wrist'))-.033*(park==ARMS[int(x[0]>=0)])
            choices.append((cost,o,c,j,n))
        if not choices:
            if park is not None:robot.retreat_home(park);park=None;continue
            ctr=next(scans,None)
            if ctr is None:break
            cache=survey(robot,np.array(ctr),bins,models,table,cache);continue
        _,o,c,j,n=min(choices,key=lambda u:u[0]);hist.append((t,c,xy(o).copy()));occ=[xy(v) for v in items if inside(xy(v),bins[j])]+drops[j][-4:];o['verify']=bool(n or o.get('wrist') or nearest(o,live)[1]>.035)
        at,park=pick(robot,o,bins[j],n,items,table,bins,occ,park)
        if at is not None:drops[j].append(at)
        cache=[v for v in items if outside(v,bins) and np.linalg.norm(xy(v)-xy(o))>.035]
    if park is not None:robot.retreat_home(park)
    return 'program_complete'
