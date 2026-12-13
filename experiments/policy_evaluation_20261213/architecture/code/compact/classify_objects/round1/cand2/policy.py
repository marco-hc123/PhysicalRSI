import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
BASE=((.613,-.3593,.6163,.3392),(.3814,-.6197,.3785,.572))
PI=math.pi

def side(a):return 2*ARMS.index(a)-1

def unit(x):return np.asarray(x,float)/max(np.linalg.norm(x),1.e-10)

def mul(a,b):
    w,x,y,z=a;t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])

def rot(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def short(x):return (x+PI/2)%PI-PI/2

def pose(a,y,t,lat=0.,jaw=False):
    q=mul([math.cos(y/2),0,0,math.sin(y/2)],BASE[ARMS.index(a)])
    axis=unit(rot(q)[:2,1] if jaw else [1.,-lat]);u,v=axis*(1 if axis[0]>=0 else -1)*math.sin(t/2)
    q=mul([math.cos(t/2),u,v,0],q);return (q if q[0]>=0 else -q).tolist()

def link(t,q):return t-.145*rot(q)[:,0]

def kin(r,a,p,q):return r.check_ik(a,p.tolist(),q,details=True,kinematic=True)

def move(r,stage,a,p,q,slow=False):return r.move(stage,a,p.tolist(),q,slow=slow)

def points(o):
    p=np.asarray(o.get('cloud',[]),float)
    if p.ndim<2:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];return p[np.isfinite(p).all(axis=1)]

def xy(o):return np.asarray(o['p'][:2],float)

def atbin(p,b):return np.all(abs(p-b[0])<b[1]-.007)

def bins_update(scene,bins):
    for o in sorted([v for v in scene if v['category']=='basket'],key=lambda v:v['p'][0]):
        p=points(o)
        if len(p)>20:
            lo,hi=np.percentile(p,[1,99],axis=0);c=(hi+lo)[:2]*.5;half=(hi-lo)[:2]*.5;rim=hi[2]
        else:c=xy(o);half=np.asarray(o.get('d',[.25,.16,.075]))[:2]*.5;rim=o['p'][2]+.036
        b=c,np.clip(half,.061,.156),np.clip(rim,.815,.89);ds=[np.linalg.norm(c-v[0]) for v in bins]
        if min(ds,default=1.)>.15:bins.append(b)
        elif .012<min(ds)<.09:bins[int(np.argmin(ds))]=b

def clusters(p,grid):
    cells=defaultdict(list)
    for i,(x,y) in enumerate(np.floor(p[:,:2]/grid).astype(int)):cells[x,y].append(i)
    todo=set(cells)
    while todo:
        stack=[todo.pop()];ids=[]
        while stack:
            x,y=stack.pop();ids.extend(cells[x,y]);neighbors=todo.intersection([(x+i,y+j) for i in (-1,0,1) for j in (-1,0,1)])
            todo.difference_update(neighbors);stack.extend(neighbors)
        if len(ids)>=9:yield p[ids]

def clean(o):
    p=points(o);center=(p.max(0)+p.min(0))[:2]*.5
    def support(g):
        l,h=np.percentile(g[:,:2],[1,99],axis=0);return np.linalg.norm(h-l)-1.3*np.linalg.norm((h+l)*.5-center)
    # A detector rectangle can include a second, unrelated object near one corner.
    groups=[g for g in clusters(p,.007) if len(g)>.085*len(p)];g=max(groups,key=support,default=p)
    l,h=np.percentile(g,[1,99],axis=0);return dict(o,cloud=g,p=(h+l)*.5)

def shape(o,table,n=0,bins=()):
    p=o['cloud'];v=p[:,:2];mu=v.mean(0);w,E=np.linalg.eigh((v-mu).T@(v-mu)/len(v));uv=(v-mu)@E;lo,hi=np.percentile(uv,[1.5,98.5],axis=0);m=(lo+hi)*.5;d=hi-lo;rr=w[1]/max(1.e-9,w[0]);axis=E[:,1];thin=rr>3 and d[1]>.076 and d[0]<.032
    pref=m[1]+d[1]*(0.,.20,-.22,.33,-.34,.08)[n%6];sites=[]
    for f in (0.,-.10,.10,-.21,.21):
        u=float(np.clip(pref+f*d[1],lo[1]+.105*d[1],hi[1]-.105*d[1]));band=uv[abs(uv[:,1]-u)<np.clip(.14*d[1],.007,.021)]
        if len(band)<3:continue
        l,h=np.percentile(band[:,0],[4,96]);at=mu+E@[(h+l)*.5,u];gap=clearance(at,bins)
        sites.append((.60*abs(u-pref)+.8*max(0.,h-l-.056)+.85*max(0.,.058-gap),at))
    center=mu+E@m;at=min(sites,key=lambda k:k[0],default=(0.,center))[1];near=p[np.linalg.norm(v-at,axis=1)<.021];near=near if len(near)>=4 else p
    top=np.percentile(near[:,2],90);bot=np.clip(np.percentile(p[:,2],4),table,table+.023);z=np.clip(bot+.46*max(.004,top-bot)+(.002 if thin else 0.)-.0015*(n%2),table+.006,max(table+.008,top))
    return np.r_[at,z],math.atan2(axis[1],axis[0]),d,rr,np.r_[center-at,0.],thin

def clearance(x,bins):return min((np.linalg.norm(np.maximum(abs(x-b[0])-b[1],0.)) for b in bins),default=1.)

def feature(o,table):
    p=o['cloud'];d=shape(o,table)[2];return np.log(np.maximum([d[1],d[0],np.percentile(p[:,2],96)-table],[.013,.006,.006]))*[1.4,1.15,.80]

def distance(f,group):return min((np.linalg.norm(f-g) for g in group),default=10.)

def live(scene,bins,models,table):
    bins_update(scene,bins);out=[clean(o) for o in scene if o['category']!='basket' and len(points(o))>=6]
    for o in out:
        f=feature(o,table);g=models.setdefault(o['category'],[])
        if not any(atbin(xy(o),b) for b in bins) and distance(f,g)>.09:g.append(f)
    return out

def world(w,ctr,z):
    p=points(w);p=p[::max(1,len(p)//120000)];T=np.asarray(w.get('extrinsic_matrix',[]),float);views=[p]
    if T.shape==(4,4):views.extend([(p-T[:3,3])@T[:3,:3],p@T[:3,:3].T+T[:3,3]])
    def support(v):return np.count_nonzero((abs(v[:,2]-z)<.007)&(abs(v[:,0]-ctr[0])<.24)&(abs(v[:,1]-ctr[1])<.23))
    v=max(views,key=support);return v if support(v)>=25 else p[:0]

def parts(v,ctr,z,bins,local=False,cap=.102):
    span=np.array([.137,.138] if local else [.252,.225]);mask=np.all(abs(v[:,:2]-ctr)<span,axis=1)&(abs(v[:,0])<.51)&(v[:,1]>-.421)&(v[:,1]<.015)
    for b in bins:mask&=np.any(abs(v[:,:2]-b[0])>b[1]+[.004,.003],axis=1)
    p=v[mask];floor=p[abs(p[:,2]-z)<.008,2];floor=np.median(floor) if len(floor)>30 else z;out=[]
    for g in clusters(p[(p[:,2]>floor+.0028)&(p[:,2]<floor+cap)],.0058):
        l,h=np.percentile(g,[1,99],axis=0);c=(l+h)*.5;d=(h-l)[:2]
        if min(d)<.0038 or max(d)<.022 or np.linalg.norm(d)>.219 or h[2]<floor+.0057:continue
        # Exclude cut components and suspended parts of the observing arm. A close-up can legitimately crop a long object.
        if not local and (np.any(abs(c[:2]-ctr)+.5*d>span-.005) or l[2]>floor+.047 or h[2]>floor+.094):continue
        out.append(dict(p=c,category=None,cloud=g,wrist=True))
    return out

def nearest(o,items):return min((np.linalg.norm(xy(o)-xy(v)) for v in items),default=9.)

def merge(bank,items,rad=.036):return items+[v for v in bank if nearest(v,items)>rad]

def survey(r,ctr,bins,models,z,bank):
    a=ARMS[int(ctr[0]>=0)];q=pose(a,0.,0.);ctr=np.asarray(ctr)
    for h in (.218,.18,.15):
        p=link(np.r_[ctr,z+h],q)
        if kin(r,a,p,q)['ok'] and move(r,'survey',a,p,q):
            detected=live(r.observe_3d(reobserve=True)['instances'],bins,models,z);w=world(r.observe_wrist(a),ctr,z);gs=parts(w,ctr,z,bins)
            bank=merge(bank,[o for o in detected if not any(atbin(xy(o),b) for b in bins)])
            bank=merge([g for g in gs if nearest(g,detected)>.039],bank);break
    r.retreat_home(a);return bank

def label(items,models,mapping,nb,z):
    real=[c for c in models if not c.startswith('view:') and c not in mapping]
    for c in real:
        syn=[k for k in mapping if k.startswith('view:')];s=min(syn,key=lambda k:min((distance(f,models[k]) for f in models[c]),default=10.),default=None)
        if s is not None and len(models)>nb:mapping[c]=mapping.pop(s);models.pop(s)
    unknown=[(o,feature(o,z)) for o in items if o['category'] is None];
    while unknown and len(models)<nb:
        o,f=max(unknown,key=lambda k:min((distance(k[1],g) for g in models.values()),default=10.))
        if min((distance(f,g) for g in models.values()),default=10.)<.77:break
        c=next('view:'+str(i) for i in range(nb+1) if 'view:'+str(i) not in models);models[c]=[f]
    return [dict(o,category=min(models,key=lambda c:distance(f,models[c]))) for o,f in unknown if models]+[o for o in items if o['category'] is not None]

def assign(items,bins,mapping):
    gr=defaultdict(list)
    for o in items:gr[o['category']].append(xy(o))
    free=[j for j in range(len(bins)) if j not in mapping.values()];cs=sorted(set(gr)-set(mapping),key=lambda c:(-len(gr[c]),c))[:len(free)]
    def cost(c,b):
        v=[np.sum((x-b[0])**2)+(.17+1.35*abs(x[0]))*(x[0]*b[0][0]<-.006)-2*atbin(x,b) for x in gr[c]];return sum(v)+.48*max(v)
    mapping.update(zip(cs,min(itertools.permutations(free,len(cs)),key=lambda perm:sum(cost(c,bins[j]) for c,j in zip(cs,perm)))))

def orientations(a,sh,n,bins):
    tip,theta,d,rr,off,thin=sh;g=rot(BASE[ARMS.index(a)])[:,1];dy=short(theta+PI/2-math.atan2(g[1],g[0]));base=dy if rr>1.38 else 0.;near=clearance(tip[:2],bins)<.058
    skew=(0.,0.,.28,-.28,.48,-.48)[n%6] if rr>1.38 else (0.,.42,-.57)[n%3];yaw=base+skew+(n%2)*PI;lat=float(np.clip(2*(tip[0]-.30*side(a)),-.83,.83))
    ts=[(.31,False),(.54,False),(.23,True),(0.,False),(.76,False)] if near else [(0.,False),(.24,True),(.30,False),(-.21,True),(.58,False)]
    for i,y in enumerate((yaw,yaw+PI,dy+.28,dy-.28,0.,.84,-.84)):
        for j,(t,jaw) in enumerate(ts):
            q=pose(a,y,t,lat,jaw);ang=abs(short(y-dy)) if rr>1.38 else .13*abs(short(y));s=.03*i+.12*j+.98*ang+(1.25 if thin else .17)*abs(rot(q)[2,1]);yield s,q,y

def grips(r,a,sh,n,bins):
    dzs=(0.,.004,.009,.016,.025);opts=sorted([(s+(42 if sh[5] else 24)*dz,q,y,dz) for s,q,y in orientations(a,sh,n,bins) for dz in dzs],key=lambda k:k[0]);out=[]
    for s,q,y,dz in opts:
        actual=link(sh[0],q);p=actual+[0.,0.,dz];k=kin(r,a,p,q)
        if k['ok']:
            hi=next((h for h in (p+[0,0,.094],p+[0,0,.075]) if kin(r,a,h,q)['ok']),None)
            if hi is not None:out.append((s+.15*min(8.,k['joint_cost']),q,y,p,hi,actual))
        if len(out)>=8:break
    return sorted(out,key=lambda k:k[0])

def landings(a,b,sh,y0,q0,occ):
    bc,half,rim=b;tip,theta,d,rr,off,thin=sh;long=d[1]>.096;sy=y0+short(-theta);ys=(sy,sy+PI,y0,0.) if long else (y0,0.,short(y0),-.72,.72)
    space=np.maximum(.004,np.minimum([.060,.031],half-.017-.5*d[::-1]));spots=[bc+space*[i,j] for i in (-1.,0.,1.) for j in (-.82,0.,.82)]
    center=max(spots,key=lambda s:min((np.linalg.norm(s-v) for v in occ),default=.3)-.23*np.linalg.norm(s-bc));lat=np.clip((bc[0]-.30*side(a))*2.4,-.92,.92);local=rot(q0).T@off
    for c,t,y in itertools.product((center,bc+space*[.65*side(a),-.49]),(.52,.73,.32,.94,1.14,.13),ys):
        q=pose(a,y,t,lat);p=link(np.r_[c,rim+(.044 if long else .039)]-rot(q)@local,q);yield p,q,c

def plan(r,sh,b,occ,n,bins):
    x=sh[0][0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.6*max(0.,-side(a)*x-.03)+.95*max(0.,-side(a)*bx-.05)-.18*side(a)*x);fallback=None
    for a in order:
        for s,q,y,p,hi,actual in grips(r,a,sh,n,bins):
            dst=next((k for k in landings(a,b,sh,y,q,occ) if kin(r,a,k[0],k[1])['ok']),None)
            route=r.check_ik(a,hi.tolist(),q,details=True)
            if not route['ok']:continue
            v=a,q,y,p,hi,actual,dst
            if fallback is None:fallback=v
            if dst is not None and r.check_ik(a,p.tolist(),q,start=route['end'],details=True)['ok']:return v
    return fallback

def local_target(r,a,o,sh,p,actual,q,z,n,bins):
    tip,theta,d,rr,off,thin=sh;v=world(r.observe_wrist(a),tip[:2],z);cap=np.clip(np.percentile(o['cloud'][:,2],98)-z+.017,.025,.106);gs=parts(v,tip[:2],z,bins,True,cap);g=min(gs,key=lambda k:np.linalg.norm(xy(k)-tip[:2]),default=None);shift=np.zeros(2)
    if g is not None and np.linalg.norm(xy(g)-xy(o))<.042:
        ns=shape(g,z,n,bins);axis=np.array([math.cos(theta),math.sin(theta)]);perp=np.array([-axis[1],axis[0]]);dv=ns[0][:2]-tip[:2]
        if thin and ns[2][1]>2.3*ns[2][0] and abs(short(ns[1]-theta))<.36:shift=perp*np.clip(dv@perp,-.021,.021)+axis*np.clip(dv@axis,-.014,.014)
        elif max(abs(dv))<.025:shift=.72*dv
    nearby=v[(np.linalg.norm(v[:,:2]-tip[:2],axis=1)<.034)&(v[:,2]>z+.0027)&(v[:,2]<z+cap)]
    if o.get('wrist') and len(v)>50 and len(nearby)<4:return None
    test=p+np.r_[shift,0.];return test if kin(r,a,test,q)['ok'] else p

def stage_object(r,a,q,sh,b,items,z):
    spots=[np.array([i,j]) for i in (.04*np.sign(b[0][0]),0.) for j in (-.18,-.24,-.28)];spots.sort(key=lambda s:min((np.linalg.norm(xy(o)-s) for o in items),default=.3),reverse=True)
    for s in spots:
        dp=link(np.r_[s,max(z+.036,sh[0][2]+.013)],q);hi=dp+[0,0,.075]
        if kin(r,a,dp,q)['ok'] and move(r,'transfer_above',a,hi,q) and move(r,'transfer_spot',a,dp,q,True):return True
    return False

def pick(r,o,b,n,items,z,bins,occ):
    sh=shape(o,z,n,bins);v=plan(r,sh,b,occ,n,bins)
    if v is None:return None
    a,q,y,p,hi,actual,dst=v;placed=None;clear=None
    if r.opening(a)<.85:r.gripper(a,1)
    ready=move(r,'approach',a,hi,q)
    if ready and (o.get('wrist') or sh[5] or n):p=local_target(r,a,o,sh,p,actual,q,z,n,bins)
    if ready and p is not None and move(r,'contact',a,p,q,True):
        servo=p.copy();servo[2]=max(actual[2],p[2]-.009);r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a)
        if move(r,'lift',a,hi,q,True) and r.opening(a)>.0025:
            tried=0
            for dp,dq,c in landings(a,b,sh,y,q,occ):
                if not kin(r,a,dp,dq)['ok']:continue
                if tried==0 and sh[2][1]>.105 and abs(short(sh[1]))>.73:move(r,'orient_above_table',a,dp+[0,-.08,.027],dq,True)
                if r.opening(a)<.002:break
                if move(r,'transport',a,dp,dq,True):placed=c if r.opening(a)>.002 else None;clear=(dp+[0,0,.031],dq);break
                tried+=1
                if tried>=5:break
            if clear is None and abs(sh[0][0]-b[0][0])>.19 and r.opening(a)>.003:stage_object(r,a,q,sh,b,items,z)
        r.gripper(a,1)
    if clear is not None:move(r,'clear_basket',a,clear[0],clear[1])
    r.retreat_home(a);return placed

def policy(robot,memory):
    initial=robot.observe_3d();z=float(initial.get('z_table',.765));z=z if .735<z<.795 else .765;bins=[];models={};mapping={};hist=[];drops=defaultdict(list);scans=0
    bank=live(initial['instances'],bins,models,z)
    for x in (-.292,.292):bank=survey(robot,(x,-.18),bins,models,z,bank)
    scan_sites=[(-.34,-.16),(.34,-.16),(0.,-.19),(-.35,-.245),(.35,-.245),(-.18,-.14),(.18,-.14),(0.,-.26)]
    for t in range(62):
        if robot.remaining_steps()<34:break
        detected=live(robot.observe_3d(reobserve=True)['instances'],bins,models,z);bank=merge(bank,detected,.041);items=label(bank,models,mapping,len(bins),z);assign(items,bins,mapping);choices=[]
        for o in items:
            c=o['category'];j=mapping.get(c);x=xy(o)
            if j is None or atbin(x,bins[j]):continue
            past=[k for k,cat,v in hist if c==cat and np.linalg.norm(v-x)<.046];n=len(past);d=x-bins[j][0]
            if n<7:choices.append((d@d+.18*(x[0]*bins[j][0][0]<-.011)+.18*n+.075*(past[-1:]==[t-1])+.027*bool(o.get('wrist')),o,j,n))
        if not choices:
            if scans>=len(scan_sites) or robot.remaining_steps()<49:break
            bank=survey(robot,scan_sites[scans],bins,models,z,bank);scans+=1;continue
        cost,o,j,n=min(choices,key=lambda k:k[0]);hist.append((t,o['category'],xy(o).copy()));occ=[xy(v) for v in items if atbin(xy(v),bins[j])]+drops[j][-4:]
        at=pick(robot,o,bins[j],n,items,z,bins,occ)
        if at is not None:drops[j].append(at)
        # Expire the old pose after contact, including misses. A moved object must be registered again.
        bank=[v for v in bank if np.linalg.norm(xy(v)-xy(o))>.039]
        if at is None and o.get('wrist') and scans<len(scan_sites) and robot.remaining_steps()>70:
            ctr=np.clip(xy(o),[-.37,-.26],[.37,-.135]);bank=survey(robot,ctr,bins,models,z,bank);scans+=1
    return 'program_complete'
