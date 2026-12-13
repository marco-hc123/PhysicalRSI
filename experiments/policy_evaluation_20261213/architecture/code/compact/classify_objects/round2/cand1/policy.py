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
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def wrap(x):return (x+PI)%(2*PI)-PI

def short(x):return (x+PI/2)%PI-PI/2

def quat(a,y,t,lat=0.,jaw=False):
    q=mul([math.cos(y/2),0,0,math.sin(y/2)],BASE[a]);v=rot(q)[:2,1] if jaw else np.array([1.,-lat]);u,v=unit(v)*math.sin(t/2)*(-1 if v[0]<0 else 1);q=mul([math.cos(t/2),u,v,0],q)
    return (q if q[0]>=0 else -q).tolist()

def link(t,q):return t-.145*rot(q)[:,0]

def ik(r,a,p,q):return r.check_ik(a,p.tolist(),q,kinematic=True,details=True)

def move(r,s,a,p,q,slow=False):return r.move(s,a,p.tolist(),q,slow=slow)

def xy(o):return np.asarray(o['p'][:2],float)

def pts(o):
    p=np.asarray(o.get('cloud',[]),float).reshape(-1,3);return p[np.isfinite(p).all(1)]

def nearest(p,positions):return min(((np.linalg.norm(v-p),i) for i,v in enumerate(positions)),default=(10.,0))

def update_bins(scene,bins):
    for o in sorted((o for o in scene if o['category']=='basket'),key=lambda o:o['p'][0]):
        p=pts(o)
        if len(p)>25:
            l,h=np.percentile(p,[1,99],axis=0);c=(l[:2]+h[:2])/2;d=h[:2]-l[:2];z=h[2]
        else:c=xy(o);d=np.asarray(o.get('d',[.25,.16,.075]))[:2];z=o['p'][2]+.036
        b=(c,np.clip(d/2,.062,.155),float(np.clip(z,.815,.89)));dist,i=nearest(c,(k[0] for k in bins))
        if dist>.15:bins.append(b)
        elif .012<dist<.092 and max(abs(bins[i][1]-b[1]))<.016:bins[i]=b

def inside(p,b):return np.all(abs(p-b[0])<b[1]-.007)

def gap(p,bins):return min((np.linalg.norm(np.maximum(abs(p-b[0])-b[1],0)) for b in bins),default=1.)

def frame(o):
    p=pts(o);v=p[:,:2];mu=v.mean(0);e,E=np.linalg.eigh((v-mu).T@(v-mu)/len(v));uv=(v-mu)@E;lo,hi=np.percentile(uv,[1.5,98.5],axis=0)
    return p,mu,E,uv,lo,hi,e[1]/max(1.e-9,e[0])

def shape(o,table,n,bins):
    p,mu,E,uv,lo,hi,ratio=frame(o);m=(lo+hi)/2;d=hi-lo;cen=mu+E@m;thin=ratio>3 and d[1]>.076 and d[0]<.032
    f=([0.,.19,-.22,.31,-.32,.09] if thin else [0.,-.16,.18,-.26,.26,.06])[n%6];pref=m[1]+f*d[1];slices=[]
    for u in np.clip(pref+np.array([0.,-.09,.09,-.18,.18])*d[1],lo[1]+.12*d[1],hi[1]-.12*d[1]):
        band=uv[abs(uv[:,1]-u)<np.clip(.145*d[1],.008,.021),0]
        if len(band)>=4:
            l,h=np.percentile(band,[5,95]);at=mu+E@[(l+h)/2,u];cost=.7*abs(u-pref)+.64*max(0,h-l-.058)+(.95 if thin else .48)*max(0,.054-gap(at,bins));slices.append((cost,at))
    at=min(slices,key=lambda k:k[0],default=(0,cen))[1];zz=p[np.linalg.norm(p[:,:2]-at,axis=1)<.021,2];top=np.percentile(zz if len(zz)>=4 else p[:,2],90);bot=np.clip(np.percentile(p[:,2],4),table,table+.016);z=bot+.46*max(.004,top-bot)
    z=np.clip(z+.002-.002*(n%3),table+.005,table+.023) if thin else np.clip(z-.002*(n%2),table+.007,max(table+.008,top-.001))
    return np.r_[at,z],math.atan2(E[1,1],E[0,1]),ratio,d,np.r_[cen-at,0.],thin

def feat(o,table):
    p,mu,E,uv,l,h,rr=frame(o);d=h-l;body=np.diff(np.percentile(uv,[8,92],axis=0),axis=0)[0];z=np.percentile(p[:,2],96)-table
    return np.log(np.maximum([.50*d[1]+.61*body[1],.7*d[0]+.37*body[0],z],[.013,.006,.006]))*[1.36,1.20,.80]

def remember(models,c,f):
    g=models.setdefault(c,[])
    if min((np.linalg.norm(f-h) for h in g),default=10.)>.10:g.append(f)

def world(w,table,ctr):
    p=np.asarray(w.get('cloud',[]),float)
    if p.ndim<2 or p.shape[-1]<3:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];p=p[::max(1,len(p)//115000)];p=p[np.isfinite(p).all(1)];cand=[p];T=np.asarray(w.get('extrinsic_matrix',[]),float)
    if T.shape==(4,4):cand.extend([p@T[:3,:3].T+T[:3,3],(p-T[:3,3])@T[:3,:3]])
    def sup(v):return np.count_nonzero((abs(v[:,2]-table)<.007)&(abs(v[:,0]-ctr[0])<.26)&(abs(v[:,1]-ctr[1])<.24))
    p=max(cand,key=sup);return p if sup(p)>=30 else p[:0]

def parts(p,ctr,table,bins,local=False,ceiling=None):
    span=.135 if local else .251
    # Limit discovery to the work surface in front of the baskets. A component cut by the front edge is not an isolated tabletop object.
    front=min((b[0][1]-b[1][1] for b in bins),default=-.03)-.318
    ok=(abs(p[:,0]-ctr[0])<span)&(abs(p[:,0])<.525)&(p[:,1]>front)&(p[:,1]<.009)&(abs(p[:,1]-ctr[1])<(.135 if local else .265))
    for b in bins:ok&=np.any(abs(p[:,:2]-b[0])>b[1]+.004,axis=1)
    p=p[ok];g=p[abs(p[:,2]-table)<.008,2];floor=np.median(g) if len(g)>30 else table;cap=ceiling if local else floor+.109;p=p[(p[:,2]>floor+.0028)&(p[:,2]<cap)]
    cells=defaultdict(list)
    for i,k in enumerate(np.floor(p[:,:2]/.0057).astype(int)):cells[tuple(k)].append(i)
    left=set(cells);out=[];nb=list(itertools.product((-1,0,1),repeat=2))
    while left:
        stack=[left.pop()];ids=[]
        while stack:
            x,y=stack.pop();ids.extend(cells[x,y]);adj=left.intersection((x+u,y+v) for u,v in nb);left.difference_update(adj);stack.extend(adj)
        if len(ids)<12:continue
        cc=p[ids];lo,hi=np.percentile(cc,[1,99],axis=0);ext=hi-lo;c=(lo+hi)/2
        if min(ext[:2])<.004 or max(ext[:2])<.022 or np.linalg.norm(ext[:2])>.218 or hi[2]-floor<.006 or lo[1]<front+.008:continue
        if abs(c[0]-ctr[0])<span-.014 and abs(c[0])<.49 and not any(np.all(abs(c[:2]-b[0])<b[1]+.003) for b in bins):out.append({'p':c,'category':None,'cloud':cc,'wrist':True})
    return out

def ingest(ob,bins,models,table):
    scene=ob['instances'];update_bins(scene,bins);live=[o for o in scene if o['category']!='basket' and len(pts(o))>=6 and np.isfinite(xy(o)).all()];outside=[o for o in live if not any(inside(xy(o),b) for b in bins)]
    for o in outside:remember(models,o['category'],feat(o,table))
    return live,outside

def record(cache,o):
    d,i=nearest(xy(o),(xy(v) for v in cache))
    if d>.035:cache.append(o)
    elif o['category'] is not None or cache[i]['category'] is None:cache[i]=o

def survey(r,s,bins,models,table,cache):
    ctr=np.array(s);a=ARMS[int(s[0]>=0)];q=quat(a,0,0);poses=(link(np.r_[ctr,table+h],q) for h in (.218,.183,.153))
    if any(move(r,'survey',a,p,q) for p in poses if ik(r,a,p,q)['ok']):
        live,out=ingest(r.observe_3d(reobserve=True),bins,models,table);cloud=world(r.observe_wrist(a),table,ctr)
        for o in out:record(cache,o)
        for o in parts(cloud,ctr,table,bins):
            d,i=nearest(xy(o),(xy(v) for v in live))
            if d>.042:record(cache,o)
            elif d<.026 and np.linalg.norm(feat(o,table)-feat(live[i],table))<.87:remember(models,live[i]['category'],feat(o,table))
        r.retreat_home(a)

def md(f,group):return min((np.linalg.norm(f-h) for h in group),default=10.)

def groups(items,models,mapping,nb,table):
    for c in list(models):
        syn=[s for s in mapping if s.startswith('view_') and s in models]
        if c not in mapping and not c.startswith('view_') and syn:
            s=min(syn,key=lambda s:min(md(f,models[s]) for f in models[c]));mapping[c]=mapping.pop(s);models.pop(s)
    unknown=[(i,feat(o,table)) for i,o in enumerate(items) if o['category'] is None];cs=[o['category'] for o in items]
    while unknown and len(models)<nb:
        i,f=max(unknown,key=lambda u:min((md(u[1],g) for g in models.values()),default=10.));d=min((md(f,g) for g in models.values()),default=10.)
        if d<.78:break
        c=next('view_'+str(k) for k in range(nb+1) if 'view_'+str(k) not in models);remember(models,c,f)
    for i,f in unknown:cs[i]=min(models,key=lambda c:md(f,models[c]),default=None)
    return cs

def assign(items,cs,bins,mapping):
    gr=defaultdict(list)
    for c,o in zip(cs,items):gr[c].append(xy(o))
    free=[i for i in range(len(bins)) if i not in mapping.values()];cats=sorted((set(gr)-set(mapping))-{None},key=lambda c:(-len(gr[c]),c))[:len(free)]
    def cost(c,j):
        b=bins[j];v=[np.sum((p-b[0])**2)+(.16+1.35*abs(p[0]))*(abs(b[0][0])>.14)*(p[0]*b[0][0]<-.006)-2*inside(p,b) for p in gr[c]];return sum(v)+.46*max(v)
    mapping.update(zip(cats,min(itertools.permutations(free,len(cats)),key=lambda pm:sum(cost(c,j) for c,j in zip(cats,pm)))))

def options(r,a,sh,n,bins):
    tip,theta,ratio,d,off,thin=sh;g=rot(BASE[a])[:,1];delta=short(theta+PI/2-math.atan2(g[1],g[0]));lat=np.clip(2*(tip[0]-.3*side(a)),-.8,.8);near=gap(tip[:2],bins)<.065
    ya=[delta,wrap(delta+PI),delta+.24,delta-.24,0.,.82,-.82,delta+.77,delta-.77] if ratio>1.38 else [0.,delta,-.65,.65,wrap(delta+PI)]
    if ratio>1.38 and n%3==1:ya[:2]=ya[1::-1]
    ts=[(0.,False),(.20,True),(-.21,True),(.38,True),(.27,False),(.52,False)] if thin else ([(.28,False),(0.,False)] if near or n%3==1 else [(0.,False),(.28,False)])+[(.54,False),(.28,True)]
    tests=[]
    for (i,y),(j,(t,jaw)) in itertools.product(enumerate(ya),enumerate(ts)):
        q=quat(a,y,t,lat,jaw);M=rot(q);actual=link(tip,q);align=abs(short(y-delta)) if ratio>1.38 else .15*abs(y);score=(1.5 if thin else .93)*align+.011*i+.09*j
        if near:
            clearance=min(gap(tip[:2]+v*.042*M[:2,1]-h*M[:2,0],bins) for v in (-1,1) for h in (.002,.04));score+=90*max(0,.014-clearance)
        score+=thin*(2.25*abs(M[2,1])+.21*abs(t));tests.extend((score+(46 if thin else 22)*dz,actual+[0,0,dz],actual,q,y) for dz in (0.,.004,.009,.015,.023,.034))
    vals=[]
    for score,p,actual,q,y in sorted(tests,key=lambda k:k[0]):
        k=ik(r,a,p,q)
        if k['ok']:
            hi=next((p+[0,0,h] for h in (.099,.077) if ik(r,a,p+[0,0,h],q)['ok']),None)
            if hi is not None:vals.append((score+.105*min(6,k['joint_cost']),p,hi,actual,q,y))
        if len(vals)>=4:break
    return sorted(vals,key=lambda v:v[0])

def lands(a,b,sh,y,q0,occ):
    tip,theta,ratio,d,off,thin=sh;bc,half,rim=b;long=d[1]>.096;sy=wrap(y+short(-theta));ys=[sy,y,wrap(sy+PI),0.] if long else [y,0.,short(y),-.68,.68];lat=np.clip((bc[0]-.30*side(a))*2.4,-.92,.92);space=np.clip(half-.017-.5*d[::-1],.004,[.06,.031]);inv=rot(q0).T
    spots=[bc+space*[i,j] for i,j in itertools.product((-1,0,1),(-.85,0,.85))];center=max(spots,key=lambda s:min(np.linalg.norm(s-v) for v in occ)-.20*np.linalg.norm(s-bc)) if occ else bc+[side(a)*min(.014,space[0])*(abs(bc[0])<.10),.003]
    for c,t,dy in itertools.product((center,bc+[side(a)*min(.044,space[0]),-.012]),(.52,.73,.32,.94,1.14,.13),ys):
        q=quat(a,dy,t,lat);p=link(np.r_[c,rim+(.05 if long else .046)]-rot(q)@inv@off,q);yield p,q,c

def transfer(r,a,q,sh,b,items,table):
    sg=1 if b[0][0]>0 else -1;spots=[np.array(k) for k in itertools.product((.044*sg,0.,-.035*sg),(-.17,-.225,-.26))]
    for s in sorted(spots,key=lambda s:nearest(s,(xy(o) for o in items))[0],reverse=True):
        dp=link(np.r_[s,max(table+.036,sh[0][2]+.013)],q);hi=dp+[0,0,.076]
        if ik(r,a,dp,q)['ok'] and move(r,'transfer_above',a,hi,q) and move(r,'transfer_spot',a,dp,q,True):
            r.gripper(a,1);move(r,'clear_transfer',a,hi,q);return True
    return False

def refine(r,a,o,sh,table,bins,n):
    tip,theta,ratio,d,off,thin=sh;ctr=tip[:2];p=world(r.observe_wrist(a),table,ctr);cap=np.clip(np.percentile(pts(o)[:,2],97)+.014,table+.020,table+.104);axis=np.array([math.cos(theta),math.sin(theta)]);perp=np.array([-axis[1],axis[0]])
    if thin:
        v=p[(p[:,2]>table+.0025)&(p[:,2]<cap),:2]-ctr;u=v@perp;u=np.sort(u[(abs(v@axis)<.018)&(abs(u)<.026)])
        if len(u)>=6:
            bands=[k for k in np.split(u,np.nonzero(np.diff(u)>.0038)[0]+1) if len(k)>=4];b=min(bands,key=lambda k:abs(np.median(k))+.010/(1+len(k)/8),default=u);return np.r_[perp*np.clip(np.median(b),-.022,.022),0.]
    obs=parts(p,ctr,table,bins,True,cap);dist,i=nearest(xy(o),(xy(v) for v in obs))
    if dist<(.043 if o.get('wrist') else .030):
        ns=shape(obs[i],table,n,bins);dv=ns[0][:2]-ctr
        if max(abs(dv))<.029 and max(abs(np.log(np.maximum(ns[3],.007)/np.maximum(d,.007))))<.68:return np.r_[.80*dv,0.]
    return np.zeros(3)

def pick(r,o,j,n,items,table,bins,occ):
    sh=shape(o,table,n,bins);tip=sh[0];b=bins[j];x=tip[0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.6*max(0,-side(a)*x-.03)+.95*max(0,-side(a)*bx-.05)-.18*side(a)*x)
    if n%4==2 and abs(x)<.13:order.reverse()
    plan=None;alt=None
    for a in order:
        for _,p,hi,actual,q,y in options(r,a,sh,n,bins)[:3]:
            drop=next((v for v in lands(a,b,sh,y,q,occ) if ik(r,a,v[0],v[1])['ok']),None);v=(a,p,hi,actual,q,y,drop)
            if alt is None:alt=v
            if drop is not None and move(r,'approach',a,hi,q):plan=v;break
        if plan:break
    if plan is None and alt and abs(x-bx)>.20 and move(r,'approach',alt[0],alt[2],alt[4]):plan=alt
    if plan is None:return 'blocked',None
    a,p,hi,actual,q,y,drop=plan
    if r.opening(a)<.86:r.gripper(a,1)
    dz=p[2]-actual[2]
    if sh[5] or o.get('wrist') or n:actual=actual+refine(r,a,o,sh,table,bins,n)
    target=next((actual+[0,0,h] for h in sorted({0.,.003,.006,.010,dz}) if h<=dz+.0001 and ik(r,a,actual+[0,0,h],q)['ok']),p)
    if not move(r,'contact',a,target,q,True):r.retreat_home(a);return 'miss',None
    servo=target.copy();servo[2]=max(actual[2],target[2]-.010);r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a);held=move(r,'lift',a,hi,q,True) and r.opening(a)>.0025;status='miss';at=None
    if held:
        seen=set();tried=0
        for dp,dq,c in itertools.chain([drop] if drop is not None else [],lands(a,b,sh,y,q,occ)):
            key=tuple(np.round(dp,4))+tuple(np.round(dq,4))
            if key in seen:continue
            seen.add(key)
            if not ik(r,a,dp,dq)['ok']:continue
            tried+=1
            if tried==1 and (abs(x-bx)>.33 or (sh[3][1]>.104 and abs(short(sh[1]))>.65)):move(r,'orient_above_table',a,dp+[0,-.082,.032],dq,True)
            if r.opening(a)<.002:break
            if move(r,'transport',a,dp,dq,True):
                if r.opening(a)>.002:at=c.copy();status='placed'
                r.gripper(a,1);move(r,'clear_basket',a,dp+[0,0,.035],dq);break
            if tried>=6:break
        if at is None and abs(x-bx)>.18 and .003<r.opening(a)<.88 and transfer(r,a,q,sh,b,items,table):status='transfer'
    if status=='miss' and r.opening(a)<.86:r.gripper(a,1)
    r.retreat_home(a);return status,at

def policy(robot,memory):
    bins=[];models={};mapping={};hist=[];drops=defaultdict(list);scans=0;ob=robot.observe_3d();z=float(ob.get('z_table',.765));table=z if .735<z<.795 else .765;live,cache=ingest(ob,bins,models,table)
    for sx in (-.292,.292):survey(robot,(sx,-.183),bins,models,table,cache)
    search=[(-.33,-.168),(.33,-.168),(0.,-.197),(-.355,-.252),(.355,-.252),(-.19,-.136),(.19,-.136),(0.,-.26)]
    for t in range(60):
        if robot.remaining_steps()<35:break
        live,out=ingest(robot.observe_3d(reobserve=True),bins,models,table);cache=[o for o in cache if nearest(xy(o),(xy(v) for v in live))[0]>.040];items=live+cache;cs=groups(items,models,mapping,len(bins),table);assign(items,cs,bins,mapping);choices=[]
        for o,c in zip(items,cs):
            if c not in mapping:continue
            j=mapping[c];b=bins[j];x=xy(o);past=[k for k,cat,v in hist if cat==c and np.linalg.norm(x-v)<.044];n=len(past)
            if inside(x,b) or n>=6:continue
            cost=np.sum((x-b[0])**2)+.18*(x[0]*b[0][0]<-.011)+.21*n+.085*(t-1 in past)+.023*bool(o.get('wrist'));choices.append((cost,o,j,c,n))
        if not choices:
            if scans>=len(search) or robot.remaining_steps()<48:break
            survey(robot,search[scans],bins,models,table,cache);scans+=1;continue
        _,o,j,c,n=min(choices,key=lambda v:v[0]);x=xy(o).copy();hist.append((t,c,x));occ=[xy(v) for v in items if inside(xy(v),bins[j])]+drops[j][-4:];status,at=pick(robot,o,j,n,items,table,bins,occ)
        if at is not None:drops[j].append(at)
        if status in ('placed','transfer') or (o.get('wrist') and n>=1):cache=[v for v in cache if np.linalg.norm(xy(v)-x)>.040]
    return 'program_complete'
