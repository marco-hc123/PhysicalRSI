import math
import itertools
from collections import defaultdict
import numpy as np

PI=math.pi
ARMS=('left','right')
BASE={'left':np.array([.613,-.3593,.6163,.3392]),'right':np.array([.3814,-.6197,.3785,.572])}

def sign(a):return -1 if a=='left' else 1

def unit(x):
    x=np.asarray(x,float);return x/max(1e-10,np.linalg.norm(x))

def mul(a,b):
    w,x,y,z=a;t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])

def rot(q):
    w,x,y,z=unit(q);return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def wrap(x):return (x+PI)%(2*PI)-PI

def short(x):return (x+PI/2)%PI-PI/2

def quat(a,y,t,lat=0.,jaw=False):
    q=mul([math.cos(y/2),0,0,math.sin(y/2)],BASE[a]);axis=unit([1.,-lat])
    if jaw:
        axis=unit(rot(q)[:2,1]);axis=axis if axis[0]>=0 else -axis
    u,v=axis*math.sin(t/2);q=mul([math.cos(t/2),u,v,0],q);return (q if q[0]>=0 else -q).tolist()

def link(t,q):return np.asarray(t)-.145*rot(q)[:,0]

def ik(r,a,p,q):return r.check_ik(a,p.tolist(),q,kinematic=True,details=True)

def move(r,s,a,p,q,slow=False):return bool(r.move(s,a,np.asarray(p).tolist(),q,slow=slow))

def xy(o):return np.asarray(o['p'][:2],float)

def pts(o):
    p=np.asarray(o.get('cloud',[]),float)
    if p.ndim!=2 or p.shape[-1]<3:return np.empty((0,3))
    p=p[:,:3];return p[np.isfinite(p).all(axis=1)]

def update_bins(scene,bins):
    for o in sorted([o for o in scene if o['category']=='basket'],key=lambda o:o['p'][0]):
        p=pts(o)
        if len(p)>25:
            l,h=np.percentile(p,[1,99],axis=0);c=(l[:2]+h[:2])/2;d=h[:2]-l[:2];z=h[2]
        else:c=xy(o);d=np.asarray(o.get('d',[.25,.16,.075]))[:2];z=o['p'][2]+.036
        b=(c,np.clip(d/2,.062,.155),float(np.clip(z,.815,.89)));ds=[np.linalg.norm(c-t[0]) for t in bins]
        if not ds or min(ds)>.15:bins.append(b)
        else:
            i=int(np.argmin(ds))
            if .012<ds[i]<.092 and max(abs(bins[i][1]-b[1]))<.016:bins[i]=b

def inside(p,b):return np.all(abs(p-b[0])<b[1]-.007)

def shape(o,table,n=0,bins=()):
    p=pts(o);v=p[:,:2];mu=v.mean(0);e,E=np.linalg.eigh((v-mu).T@(v-mu)/len(v));uv=(v-mu)@E;lo,hi=np.percentile(uv,[1.5,98.5],axis=0);m=(lo+hi)*.5;d=hi-lo;cen=mu+E@m;ratio=e[1]/max(1.e-9,e[0]);thin=ratio>3.0 and d[1]>.076 and d[0]<.032
    # Compare several parallel pinch sections, keeping the first grasp near the mass center.
    frac=([0.,.19,-.22,.31,-.32,.09] if thin else [0.,-.16,.18,-.26,.26,.06])[n%6];pref=m[1]+frac*d[1];slices=[]
    for f in (0.,-.09,.09,-.18,.18):
        u=float(np.clip(pref+f*d[1],lo[1]+.12*d[1],hi[1]-.12*d[1]));band=uv[abs(uv[:,1]-u)<max(.008,min(.021,.145*d[1]))]
        if len(band)<4:continue
        l,h=np.percentile(band[:,0],[5,95]);at=mu+E@[(l+h)/2,u];w=h-l
        gap=min([np.linalg.norm(np.maximum(abs(at-b[0])-b[1],0)) for b in bins]+[1.]);cost=.7*abs(u-pref)+.64*max(0,w-.058)+(.95 if thin else .48)*max(0,.054-gap)
        slices.append((cost,at))
    at=min(slices,key=lambda k:k[0])[1] if slices else cen
    near=p[np.linalg.norm(v-at,axis=1)<.021];near=near if len(near)>=4 else p
    top=float(np.percentile(near[:,2],90));bot=float(np.clip(np.percentile(p[:,2],4),table,table+.016));z=bot+.46*max(.004,top-bot)
    if thin:z=float(np.clip(z+.0025+[0.,.002,-.003,.0,-.003,.003][n%6],table+.005,table+.023))
    else:z=float(np.clip(z-.002*(n%2),table+.007,max(table+.008,top-.001)))
    return (np.r_[at,z],math.atan2(E[1,1],E[0,1]),ratio,d,np.r_[cen-at,0.],thin)

def feat(o,table):
    t,ang,rr,d,off,thin=shape(o,table);p=pts(o);return np.log(np.maximum([d[1],d[0],np.percentile(p[:,2],96)-table],[.013,.006,.006]))

def remember(models,c,f):
    g=models.setdefault(c,[])
    if len(g)<42 and all(np.linalg.norm(f-h)>.095 for h in g):g.append(f)

def fdist(f,g):return np.linalg.norm((f-g)*[1.4,1.15,.79])

def modeldist(f,gs):return min((fdist(f,g) for g in gs),default=9.)

def world(w,table,ctr):
    if not isinstance(w,dict) or w.get('cloud') is None:return None
    p=np.asarray(w['cloud'],float)
    if p.ndim<2 or p.shape[-1]<3:return None
    p=p.reshape(-1,p.shape[-1])[:,:3];p=p[::max(1,len(p)//115000)];p=p[np.isfinite(p).all(axis=1)]
    if len(p)<25:return None
    cand=[p];T=np.asarray(w.get('extrinsic_matrix',[]),float)
    if T.shape==(4,4):cand.extend([p@T[:3,:3].T+T[:3,3],(p-T[:3,3])@T[:3,:3]])
    def sup(v):return np.count_nonzero((abs(v[:,2]-table)<.007)&(abs(v[:,0]-ctr[0])<.26)&(abs(v[:,1]-ctr[1])<.24))
    p=max(cand,key=sup);return p if sup(p)>=30 else None

def parts(w,ctr,table,bins,local=False,ztop=None):
    p=world(w,table,ctr)
    if p is None:return []
    span=.135 if local else .251
    ok=(abs(p[:,0]-ctr[0])<span)&(abs(p[:,0])<.525)&(p[:,1]>-.415)&(p[:,1]<.009)&(abs(p[:,1]-ctr[1])<(.135 if local else .265))
    for b in bins:ok&=np.any(abs(p[:,:2]-b[0])>b[1]+[.004,.003],axis=1)
    p=p[ok];g=p[abs(p[:,2]-table)<.008,2];floor=np.median(g) if len(g)>30 else table
    p=p[(p[:,2]>floor+.0028)&(p[:,2]<(ztop if ztop is not None else floor+.109))]
    if len(p)<10:return []
    cells=defaultdict(list);keys=np.floor(p[:,:2]/.0057).astype(int)
    for i,(x,y) in enumerate(keys):cells[(x,y)].append(i)
    left=set(cells);out=[]
    while left:
        stack=[left.pop()];ids=[]
        while stack:
            x,y=stack.pop();ids.extend(cells[x,y])
            for u in (-1,0,1):
                for v in (-1,0,1):
                    k=(x+u,y+v)
                    if k in left:left.remove(k);stack.append(k)
        if len(ids)<12:continue
        cc=p[ids];lo,hi=np.percentile(cc,[1,99],axis=0);ext=hi-lo;c=(lo+hi)/2
        if max(ext[:2])<.022 or np.linalg.norm(ext[:2])>.218 or hi[2]-floor<.006 or min(ext[:2])<.004:continue
        if abs(c[0]-ctr[0])>span-.015 or abs(c[0])>.49:continue
        if any(abs(c[0]-b[0][0])<b[1][0]+.003 and c[1]>b[0][1]-b[1][1]-.008 for b in bins):continue
        out.append({'p':c.tolist(),'category':None,'cloud':cc,'wrist':True})
    return out

def nearest(o,objs):
    if not objs:return None,9.
    d=[np.linalg.norm(xy(o)-xy(v)) for v in objs];i=int(np.argmin(d));return i,d[i]

def record(cache,o):
    i,d=nearest(o,cache)
    if d>.036:cache.append(o);return
    prev=cache[i]
    if o.get('wrist') and not prev.get('wrist'):
        # A close overhead view improves hidden-side geometry, but keep the semantic label.
        if len(pts(o))>40 and d<.028:o['category']=prev['category'];cache[i]=o
    elif not o.get('wrist') or d<.032:
        if o['category'] is None:o['category']=prev['category']
        cache[i]=o

def live_obs(r,bins,models,table,again):
    ob=r.observe_3d(reobserve=again);scene=ob['instances'];update_bins(scene,bins);live=[o for o in scene if o['category']!='basket' and len(pts(o))>=6]
    for o in live:
        if not any(inside(xy(o),b) for b in bins):remember(models,o['category'],feat(o,table))
    return live

def survey(r,sx,sy,bins,models,table,cache,a=None):
    a=a or ('left' if sx<0 else 'right');ctr=np.array([sx,sy]);q=quat(a,0,0);ok=False
    for z in (.218,.183,.153):
        p=link(np.r_[ctr,table+z],q)
        if ik(r,a,p,q)['ok'] and move(r,'survey',a,p,q):ok=True;break
    if not ok:return
    live=live_obs(r,bins,models,table,True)
    for o in live:
        if not any(inside(xy(o),b) for b in bins):record(cache,o)
    for o in parts(r.observe_wrist(a),ctr,table,bins):
        if nearest(o,live)[1]>.042:record(cache,o)
    r.retreat_home(a)

def label(items,models,mapping,nb,table):
    # If a real label appears for a group previously observed only from above, reuse its basket.
    for c in list(models):
        if c.startswith('view_') or c in mapping:continue
        syn=[s for s in mapping if s.startswith('view_') and models.get(s)]
        if not syn:continue
        s=min(syn,key=lambda s:min(modeldist(f,models[s]) for f in models[c]));dist=min(modeldist(f,models[s]) for f in models[c])
        if dist<.87 or len(mapping)>=nb:
            mapping[c]=mapping.pop(s);models[c].extend(models.pop(s))
            for o in items:
                if o['category']==s:o['category']=c
    unknown=[(o,feat(o,table)) for o in items if o['category'] is None or (o['category'].startswith('view_') and o['category'] not in models)]
    if not unknown:return
    avail=set(models)|set(mapping)
    # Seed the most different remaining shape first rather than the first wrist component in pixel order.
    while len(avail)<nb:
        o,f=max(unknown,key=lambda pair:min((modeldist(pair[1],gs) for gs in models.values()),default=10.))
        d=min((modeldist(f,gs) for gs in models.values()),default=10.)
        if d<.78:break
        i=0
        while 'view_'+str(i) in avail:i+=1
        c='view_'+str(i);remember(models,c,f);avail.add(c)
    for o,f in unknown:
        if models:o['category']=min(models,key=lambda c:modeldist(f,models[c]))
    for o,f in unknown:
        if o['category'] is not None and o['category'].startswith('view_'):remember(models,o['category'],f)

def assign(items,bins,mapping):
    gr=defaultdict(list)
    for o in items:
        if o['category'] is not None:gr[o['category']].append(xy(o))
    free=[i for i in range(len(bins)) if i not in mapping.values()];cs=sorted(set(gr)-set(mapping),key=lambda c:(-len(gr[c]),c))[:len(free)]
    def cost(c,b):
        vals=[]
        for p in gr[c]:
            d=p-b[0];cross=abs(b[0][0])>.14 and p[0]*b[0][0]<-.006
            vals.append(d@d+(.16+1.35*abs(p[0]) if cross else 0)-2*inside(p,b))
        return sum(vals)+.46*max(vals)
    if cs:mapping.update(zip(cs,min(itertools.permutations(free,len(cs)),key=lambda perm:sum(cost(c,bins[j]) for c,j in zip(cs,perm)))))

def options(r,a,sh,n,bins):
    tip,theta,ratio,d,off,thin=sh;g=rot(BASE[a])[:,1];delta=short(theta+PI/2-math.atan2(g[1],g[0]));lat=float(np.clip((tip[0]-.3*sign(a))*2,-.8,.8));gap=min([np.linalg.norm(np.maximum(abs(tip[:2]-b[0])-b[1],0)) for b in bins]+[1.]);near=gap<.065
    if ratio>1.38:
        ya=[delta,wrap(delta+PI),wrap(delta+.24),wrap(delta-.24),0.,.82,-.82]
        if n%3==1:ya[0],ya[1]=ya[1],ya[0]
    else:ya=[0.,delta,-.65,.65,wrap(delta+PI)]
    if thin:
        ts=[(0.,False),(.20,True),(-.21,True),(.38,True),(.27,False),(.52,False)]
        if n%4==2:ts=[(.20,True),(0.,False),(-.27,True),(.40,True),(.35,False),(.59,False)]
    else:
        ts=[(.28,False),(0.,False),(.54,False),(.28,True)] if near or n%3==1 else [(0.,False),(.26,False),(.50,False),(.28,True)]
    tests=[];seen=set()
    for i,y in enumerate(ya):
        for j,(tilt,jaw) in enumerate(ts):
            q=quat(a,y,tilt,lat,jaw);actual=link(tip,q);align=abs(short(y-delta)) if ratio>1.38 else .15*abs(y)
            for dz in (0.,.004,.009,.015,.023,.034):
                key=tuple(np.round(q,3))+(dz,)
                if key in seen:continue
                seen.add(key);p=actual+[0,0,dz];score=(1.5 if thin else .93)*align+.011*i+.09*j+(46 if thin else 22)*dz
                if thin:score+=2.25*abs(rot(q)[2,1]);score+=.34*abs(tilt) if not near else .11*abs(tilt)
                tests.append((score,p,actual,q,y))
    vals=[]
    for score,p,actual,q,y in sorted(tests,key=lambda k:k[0]):
        if len(vals)>=4 or (vals and score>min(v[0] for v in vals)+.42):break
        k=ik(r,a,p,q)
        if not k['ok']:continue
        for h in (.099,.077):
            hi=p+[0,0,h]
            if ik(r,a,hi,q)['ok']:
                vals.append((score+.105*min(6,k['joint_cost']),p,hi,actual,q,y));break
    return sorted(vals,key=lambda k:k[0])

def lands(a,b,sh,y0,q0,occupied,n):
    tip,theta,ratio,d,off,thin=sh;bc,half,rim=b;long=d[1]>.096;sy=y0+short(-theta);lat=float(np.clip((bc[0]-.30*sign(a))*2.4,-.92,.92))
    ys=[wrap(sy),y0,wrap(sy+PI),0.] if long else [y0,0.,short(y0),-.68,.68];space=np.maximum(.004,np.minimum([.06,.031],half-[.017,.017]-.50*np.array([d[1],d[0]])))
    if occupied:
        spots=[bc+space*[i,j] for i in (-1,0,1) for j in (-.85,0,.85)];center=max(spots,key=lambda s:min(np.linalg.norm(s-o) for o in occupied)-.20*np.linalg.norm(s-bc))
    else:center=bc+np.array([sign(a)*min(.014,space[0]) if abs(bc[0])<.10 else 0.,.003])
    inv=rot(q0).T;seen=set();z=rim+(.056 if long else .049)
    for c in (center,bc+np.array([sign(a)*min(.044,space[0]),-.012])):
        for tilt in (.52,.73,.32,.94,1.14,.13):
            for y in ys:
                q=quat(a,y,tilt,lat);key=tuple(np.round(q,3))+tuple(np.round(c,3))
                if key in seen:continue
                seen.add(key);p=link(np.r_[c,z]-rot(q)@inv@off,q);yield p,q,c

def transfer(r,a,q,sh,b,items,table):
    sg=1 if b[0][0]>0 else -1;spots=[np.array([x,y]) for x in (.044*sg,.0,-.035*sg) for y in (-.17,-.225,-.26)];spots.sort(key=lambda s:min([np.linalg.norm(xy(o)-s) for o in items]+[.30]),reverse=True)
    for s in spots[:7]:
        dp=link(np.r_[s,max(table+.036,sh[0][2]+.013)],q);hi=dp+[0,0,.076]
        if ik(r,a,dp,q)['ok'] and move(r,'transfer_above',a,hi,q) and move(r,'transfer_spot',a,dp,q,True):
            r.gripper(a,1);move(r,'clear_transfer',a,hi,q);return True
    return False

def pick(r,o,j,n,items,table,bins,occ):
    sh=shape(o,table,n,bins);tip=sh[0];b=bins[j];x=tip[0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.6*max(0,-sign(a)*x-.03)+.95*max(0,-sign(a)*bx-.05)-.18*sign(a)*x)
    if n%4==2 and abs(x)<.13:order.reverse()
    plan=None;alt=None
    for a in order:
        for _,p,hi,actual,q,y in options(r,a,sh,n,bins)[:3]:
            ds=[]
            if alt is None:alt=(a,p,hi,actual,q,y,ds)
            for dp,dq,c in lands(a,b,sh,y,q,occ,n):
                if ik(r,a,dp,dq)['ok']:ds.append((dp,dq,c))
                if len(ds)>=2:break
            if ds and move(r,'approach',a,hi,q):plan=(a,p,hi,actual,q,y,ds);break
        if plan:break
    if plan is None and alt and abs(x-bx)>.20 and move(r,'approach',alt[0],alt[2],alt[4]):plan=alt
    if plan is None:return 'blocked',None
    a,p,hi,actual,q,y,ds=plan
    if r.opening(a)<.86:r.gripper(a,1)
    # Register the local section under the jaws a second time, particularly important for thin objects and older survey entries.
    if sh[5] or o.get('wrist') or n:
        ztop=float(np.clip(np.percentile(pts(o)[:,2],97)+.018,table+.022,table+.103));near=parts(r.observe_wrist(a),tip[:2],table,bins,True,ztop)
        i,dist=nearest(o,near)
        if i is not None and dist<(.047 if o.get('wrist') else .031):
            ns=shape(near[i],table,n,bins);axis=np.array([math.cos(sh[1]),math.sin(sh[1])]);perp=np.array([-axis[1],axis[0]]);dv=ns[0][:2]-tip[:2]
            if sh[5] and ns[2]>2.6 and abs(short(ns[1]-sh[1]))<.33:
                shift=perp*np.clip(dv@perp,-.022,.022)+axis*np.clip(dv@axis,-.015,.015)
            elif max(abs(dv))<.027 and np.all(abs(np.log(np.maximum(ns[3],.007)/np.maximum(sh[3],.007)))<.62):shift=dv*.77
            else:shift=np.zeros(2)
            actual=actual+np.r_[shift,0.]
    dz=max(0.,p[2]-actual[2]);target=actual+[0,0,dz]
    for h in sorted(set([0.,.003,.006,.010,dz])):
        if h>dz+.0001:break
        pp=actual+[0,0,h]
        if ik(r,a,pp,q)['ok']:target=pp;break
    if not move(r,'contact',a,target,q,True):r.retreat_home(a);return 'miss',None
    servo=target.copy();servo[2]=max(actual[2],target[2]-(.005 if sh[5] else .008));r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a)
    held=move(r,'lift',a,hi,q,True) and r.opening(a)>.0025
    at=None;released=False;status='miss'
    if held:
        seen=set();tried=0
        for dp,dq,c in itertools.chain(ds,lands(a,b,sh,y,q,occ,n)):
            key=tuple(np.round(dp,4))+tuple(np.round(dq,4))
            if key in seen:continue
            seen.add(key)
            if not ik(r,a,dp,dq)['ok']:continue
            tried+=1
            if tried==1 and (abs(x-bx)>.33 or (sh[3][1]>.104 and abs(short(sh[1]))>.65)):
                via=dp+[0,-.085,.03];move(r,'orient_above_table',a,via,dq,True)
                if r.opening(a)<.002:break
            if move(r,'transport',a,dp,dq,True):
                if r.opening(a)>.002:
                    if sh[3][1]>.093 or occ:move(r,'settle_above_basket',a,dp-[0,0,.013],dq,True)
                    if r.opening(a)>.002:at=c.copy();status='placed'
                r.gripper(a,1);released=True;move(r,'clear_basket',a,dp+[0,0,.032],dq);break
            if tried>=7:break
        if not released and abs(x-bx)>.18 and r.opening(a)>.003:
            released=transfer(r,a,q,sh,b,items,table)
            if released:status='transfer'
    if not released:r.gripper(a,1)
    r.retreat_home(a);return status,at

def policy(robot,memory):
    bins=[];cache=[];models={};mapping={};hist=[];drops=defaultdict(list);scans=0;initial=robot.observe_3d();table=float(initial.get('z_table',.765));table=table if .735<table<.795 else .765
    update_bins(initial['instances'],bins)
    for o in initial['instances']:
        if o['category']!='basket' and len(pts(o))>=6:record(cache,o);remember(models,o['category'],feat(o,table))
    # Acquire both outer strips with the arm on that side out of its home occlusion. Do this before any irreversible class/bin choices.
    if bins:
        for sx in (-.292,.292):survey(robot,sx,-.183,bins,models,table,cache)
    for t in range(60):
        if robot.remaining_steps()<39:break
        live=live_obs(robot,bins,models,table,True);cache=[o for o in cache if nearest(o,live)[1]>.042];items=live+cache
        label(items,models,mapping,len(bins),table);assign(items,bins,mapping);choices=[]
        for o in items:
            c=o['category'];x=xy(o)
            if c not in mapping:continue
            j=mapping[c];b=bins[j]
            if inside(x,b):continue
            past=[k for k,cat,v in hist if c==cat and np.linalg.norm(x-v)<.046];n=len(past)
            if n>=6:continue
            d=x-b[0];cost=float(d@d)+.18*(x[0]*b[0][0]<-.011)+.205*n+.085*bool(past and past[-1]==t-1)+.014*bool(o.get('wrist'))
            choices.append((cost,o,j,n))
        if not choices:
            if scans>=8 or not bins or robot.remaining_steps()<50:break
            sx,sy=[(-.33,-.168),(.33,-.168),(0.,-.197),(-.355,-.252),(.355,-.252),(-.19,-.136),(.19,-.136),(0.,-.26)][scans];scans+=1;survey(robot,sx,sy,bins,models,table,cache);continue
        _,o,j,n=min(choices,key=lambda u:u[0]);hist.append((t,o['category'],xy(o).copy()));occ=[xy(v) for v in items if inside(xy(v),bins[j])]+drops[j][-4:]
        status,at=pick(robot,o,j,n,items,table,bins,occ)
        if at is not None:drops[j].append(at)
        if status in ('placed','transfer'):cache=[v for v in cache if np.linalg.norm(xy(v)-xy(o))>.045]
        elif o.get('wrist') and n%2==1 and scans<8 and robot.remaining_steps()>72:
            # A miss may roll a pen or slide a car: invalidate its old cloud and measure it again.
            cache=[v for v in cache if np.linalg.norm(xy(v)-xy(o))>.037];sx=float(np.clip(xy(o)[0],-.37,.37));sy=float(np.clip(xy(o)[1],-.255,-.135));survey(robot,sx,sy,bins,models,table,cache);scans+=1
    for a in ARMS:
        if robot.remaining_steps()<7:break
        if robot.opening(a)<.82:robot.gripper(a,1)
        s=robot.observe_3d()['state']
        if max(abs(np.asarray(s[a+'_arm_joint_state'])-s['initial'][a]))>.08:robot.retreat_home(a)
    return 'program_complete'
