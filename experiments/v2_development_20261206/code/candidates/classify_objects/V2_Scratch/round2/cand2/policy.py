import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
BASE={'left':[.613,-.3593,.6163,.3392],'right':[.3814,-.6197,.3785,.572]}
PI=math.pi

def side(a):return -1 if a=='left' else 1

def unit(x):
    x=np.asarray(x,float);return x/max(1.e-10,np.linalg.norm(x))

def mul(a,b):
    w,x,y,z=a; t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])

def rot(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def wrap(x):return (x+PI)%(2*PI)-PI

def short(x):return (x+PI/2)%PI-PI/2

def pose(arm,yaw,tilt,lat=0.):
    q=mul([math.cos(yaw/2),0,0,math.sin(yaw/2)],BASE[arm]);s=math.sin(tilt/2)/math.sqrt(1+lat*lat)
    q=mul([math.cos(tilt/2),s,-lat*s,0],q);return (q if q[0]>=0 else -q).tolist()

def link(tip,q):return np.asarray(tip,float)-.145*rot(q)[:,0]

def xy(o):return np.asarray(o['p'][:2],float)

def pts(o):
    p=np.asarray(o.get('cloud',[]),float)
    if p.ndim!=2 or p.shape[-1]<3:return np.empty((0,3))
    p=p[:,:3];return p[np.isfinite(p).all(axis=1)]

def ik(r,a,p,q):return r.check_ik(a,p.tolist(),q,details=True,kinematic=True)

def mv(r,stage,a,p,q,slow=False):return bool(r.move(stage,a,np.asarray(p).tolist(),q,slow=slow))

def bins_update(scene,bins):
    for o in sorted([o for o in scene if o['category']=='basket'],key=lambda o:o['p'][0]):
        p=pts(o)
        if len(p)>30:
            lo,hi=np.percentile(p,[1,99],axis=0);c=(lo[:2]+hi[:2])/2;d=hi[:2]-lo[:2];z=hi[2]
        else:c=xy(o);d=np.asarray(o.get('d',[.25,.16,.075]))[:2];z=o['p'][2]+.036
        b=(c,np.clip(d/2,.062,.155),float(np.clip(z,.815,.89)))
        if not bins or min(np.linalg.norm(t[0]-c) for t in bins)>.14:bins.append(b)
        else:
            j=np.argmin([np.linalg.norm(t[0]-c) for t in bins]);delta=np.linalg.norm(c-bins[j][0])
            if .014<delta<.09 and max(abs(bins[j][1]-b[1]))<.014:bins[j]=b

def inside(p,b):return np.all(abs(p-b[0])<b[1]-.008)

def assign(items,bins,mapping):
    free=[i for i in range(len(bins)) if i not in mapping.values()]; groups=defaultdict(list)
    for o in items:groups[o['category']].append(xy(o))
    cats=sorted(set(groups)-set(mapping),key=lambda c:(-len(groups[c]),c))[:len(free)]
    if not cats:return
    def cost(c,b):
        scores=[]
        for p in groups[c]:
            d=p-b[0];cross=abs(b[0][0])>.13 and p[0]*b[0][0]<-.005
            scores.append(float(d@d)+(.14+1.2*abs(p[0]) if cross else 0.)-2.*inside(p,b))
        return sum(scores)+.32*max(scores)
    best=min(itertools.permutations(free,len(cats)),key=lambda perm:sum(cost(c,bins[i]) for c,i in zip(cats,perm)))
    mapping.update(zip(cats,best))

def geometry(o,table,n):
    p=pts(o);v=p[:,:2];mu=v.mean(0);ev,E=np.linalg.eigh((v-mu).T@(v-mu)/len(v));uv=(v-mu)@E;lo,hi=np.percentile(uv,[2,98],axis=0);mid=(lo+hi)*.5;dims=hi-lo;center=mu+E@mid
    mid[1]+=dims[1]*(0.,-.12,.15,-.23,.24,0.)[n%6]; band=uv[np.abs(uv[:,1]-mid[1])<max(.011,min(.025,.16*dims[1]))]
    if len(band)>=4:mid[0]=np.percentile(band[:,0],[7,93]).mean()
    at=mu+E@mid;near=p[np.linalg.norm(v-at,axis=1)<.022]
    if len(near)<5:near=p
    top=float(np.percentile(near[:,2],88));bottom=float(np.clip(np.percentile(p[:,2],4),table,table+.018));z=float(np.clip(bottom+.47*max(.004,top-bottom)-.002*(n%2),table+.005,max(table+.006,top-.001)))
    major=E[:,1];return np.r_[at,z],math.atan2(major[1],major[0]),ev[1]/max(1.e-9,ev[0]),dims,np.r_[center-at,0.],top

def feature(o,table):
    tip,theta,ratio,dims,offset,top=geometry(o,table,0);p=pts(o)
    return np.log(np.maximum([dims[1],dims[0],np.percentile(p[:,2],94)-table],[.015,.008,.008]))

def remember(models,c,f):
    arr=models.setdefault(c,[])
    if len(arr)<36 and all(np.linalg.norm(f-g)>.10 for g in arr):arr.append(f)

def options(r,arm,sh,n,b):
    tip,theta,ratio,dims,off,top=sh;g=rot(BASE[arm])[:,1];delta=short(theta+PI/2-math.atan2(g[1],g[0]));lat=float(np.clip((tip[0]-.3*side(arm))*2.,-.75,.75));near=tip[1]>b[0][1]-.15
    yaws=[delta,wrap(delta+PI),0.,wrap(delta+.34),wrap(delta-.34),.85,-.85] if ratio>1.38 else [0.,delta,.65,-.65,wrap(delta+PI)]
    if n%3==1 and ratio>1.38:yaws[0],yaws[1]=yaws[1],yaws[0]
    leans=[.29,0.,.53] if near or n%3==1 else [0.,.26,.49];thin=dims[0]<.024 and dims[1]>.075
    if thin and not near:leans=[0.,.15,.37]
    # The feasible contact envelope can be above the cloud midpoint (especially for pens). Find its lower edge instead of discarding the object.
    vals=[];seen=set()
    for dz in (0.,.006,.012,.020,.029,.041):
        for tilt in leans:
            for y in yaws:
                key=round(y,2),tilt,dz
                if key in seen:continue
                seen.add(key);q=pose(arm,y,tilt,lat);actual=link(tip,q);p=actual+[0,0,dz];k=ik(r,arm,p,q)
                if not k['ok']:continue
                for h in (.108,.080):
                    high=p+[0,0,h]
                    if not ik(r,arm,high,q)['ok']:continue
                    align=abs(short(y-delta)) if ratio>1.38 else .14*abs(y)
                    score=align+.105*min(6.,k['joint_cost'])+.5*abs(tilt-leans[0])+5.*dz
                    vals.append((score,p,high,actual,q,y));break
            if len(vals)>=3:break
        if vals:break
    return sorted(vals,key=lambda x:x[0])[:4]

def landings(arm,b,sh,y0,q0,occupied,n):
    tip,theta,ratio,dims,off,top=sh;bc,half,rim=b;long=dims[1]>.093;lat=float(np.clip((bc[0]-.30*side(arm))*2.4,-.9,.9));sy=y0+short(-theta)
    ys=[wrap(sy),wrap(sy+PI),y0,0.] if long else [y0,0.,short(y0),-.68,.68];space=np.maximum([.004,.004],np.minimum([.062,.029],half-[.016,.017]-.5*np.array([dims[1],dims[0]])))
    if occupied:
        spots=[bc+space*[i,j] for i in (-1,0,1) for j in (-.85,.85,0)];center=max(spots,key=lambda s:min(np.linalg.norm(s-o) for o in occupied)-.18*np.linalg.norm(s-bc))
    else:center=bc+np.array([side(arm)*min(space[0],.016) if abs(bc[0])<.11 else 0.,.002])
    inv=rot(q0).T;seen=set();tilts=[.54,.76,.33,.96,1.17,.13] if n%3!=2 else [.76,.40,1.,.15,1.20];z=rim+(.060 if long else .054)
    for c in (center,bc+np.array([side(arm)*min(.04,space[0]),-.013])):
        for tilt in tilts:
            for y in ys:
                q=pose(arm,y,tilt,lat);key=tuple(np.round(q,3))+tuple(np.round(c,3))
                if key in seen:continue
                seen.add(key);p=link(np.r_[c,z]-rot(q)@inv@off,q);yield p,q,c

def transfer(r,arm,q,sh,b,items,table):
    sg=1 if b[0][0]>0 else -1;spots=[np.array([x,y]) for x in (.035*sg,.008*sg,-.025*sg) for y in (-.16,-.21,-.25)]
    spots.sort(key=lambda s:min([np.linalg.norm(xy(o)-s) for o in items]+[.3])-.35*abs(s[0]-.035*sg),reverse=True)
    for s in spots[:6]:
        dst=link(np.r_[s,max(table+.039,sh[0][2]+.012)],q);hi=dst+[0,0,.077]
        if ik(r,arm,dst,q)['ok'] and mv(r,'transfer_above',arm,hi,q,True) and mv(r,'transfer_spot',arm,dst,q,True):
            r.gripper(arm,1);mv(r,'lift',arm,hi,q);return True
    return False

def sort_one(r,o,b,n,items,table,occupied):
    sh=geometry(o,table,n);tip=sh[0];x=tip[0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.65*max(0,-side(a)*x-.03)+.95*max(0,-side(a)*bx-.05)-.16*side(a)*x)
    if n%4==2 and abs(x)<.11:order.reverse()
    plan=None;fallback=None
    for a in order:
        opts=options(r,a,sh,n,b)
        for _,p,hi,actual,q,y in opts[:3]:
            if fallback is None:fallback=(a,p,hi,actual,q,y,[])
            ds=[]
            for dst,dq,c in landings(a,b,sh,y,q,occupied,n):
                if ik(r,a,dst,dq)['ok']:ds.append((dst,dq,c))
                if len(ds)>=3:break
            if ds and mv(r,'approach',a,hi,q):plan=(a,p,hi,actual,q,y,ds);break
        if plan:break
    if plan is None and fallback is not None and abs(x-bx)>.21:
        a,p,hi,actual,q,y,ds=fallback
        if mv(r,'approach',a,hi,q):plan=fallback
    if plan is None:return False,None
    a,p,hi,actual,q,y,ds=plan
    if r.opening(a)<.88:r.gripper(a,1)
    # With the arm now overhead, retry a low target from the new IK seed.
    if p[2]-actual[2]>.004:
        for h in (0.,.004,.008,.013,.018):
            t=actual+[0,0,h]
            if t[2]>=p[2]:break
            if ik(r,a,t,q)['ok']:p=t;break
    if not mv(r,'contact',a,p,q,True):r.retreat_home(a);return True,None
    servo=p.copy();servo[2]=max(actual[2],p[2]-.010)
    r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a)
    held=mv(r,'lift',a,p+[0,0,.034],q,True) and r.opening(a)>.003
    if held:held=mv(r,'lift',a,hi,q,True) and r.opening(a)>.003
    placed=False;at=None
    if held:
        seen=set();tried=0
        for dp,dq,c in itertools.chain(ds,landings(a,b,sh,y,q,occupied,n)):
            key=tuple(np.round(dp,4))+tuple(np.round(dq,4))
            if key in seen:continue
            seen.add(key)
            if not ik(r,a,dp,dq)['ok']:continue
            tried+=1
            if tried==1 and (abs(x-bx)>.33 or (sh[3][1]>.105 and abs(short(sh[1]))>.67)):
                via=dp+[0,-.083,.030];mv(r,'orient_above_table',a,via,dq,True)
                if r.opening(a)<.002:break
            if mv(r,'transport',a,dp,dq,True):
                mv(r,'settle_above_basket',a,dp-[0,0,.014],dq,True)
                if r.opening(a)>.002:at=c.copy()
                r.gripper(a,1);placed=True;mv(r,'clear_basket',a,dp+[0,0,.024],dq);break
            if tried>=9:break
        if not placed and abs(x-bx)>.19 and r.opening(a)>.003:placed=transfer(r,a,q,sh,b,items,table)
    if not placed:
        if not held:mv(r,'recover_above_source',a,hi,q,True)
        r.gripper(a,1)
    r.retreat_home(a);return True,at

def cloud_world(w,table,ctr):
    if not isinstance(w,dict) or w.get('cloud') is None:return None
    p=np.asarray(w['cloud'],float)
    if p.ndim<2 or p.shape[-1]<3:return None
    p=p.reshape(-1,p.shape[-1])[:,:3];p=p[::max(1,len(p)//95000)];p=p[np.isfinite(p).all(axis=1)]
    if len(p)<40:return None
    cand=[p];T=np.asarray(w.get('extrinsic_matrix',[]),float)
    if T.shape==(4,4):cand.extend([p@T[:3,:3].T+T[:3,3],(p-T[:3,3])@T[:3,:3]])
    def support(v):return np.count_nonzero((abs(v[:,2]-table)<.007)&(abs(v[:,0]-ctr[0])<.26)&(abs(v[:,1]-ctr[1])<.22))
    best=max(cand,key=support);return best if support(best)>=35 else None

def wrist_parts(w,ctr,table,bins):
    p=cloud_world(w,table,ctr)
    if p is None:return []
    ey=min([b[0][1]-b[1][1] for b in bins]+[.0]);ok=(np.abs(p[:,0]-ctr[0])<.235)&(abs(p[:,0])<.495)&(p[:,1]>-.345)&(p[:,1]<ey-.006)
    p=p[ok];ground=p[np.abs(p[:,2]-table)<.009,2];floor=np.median(ground) if len(ground)>30 else table
    p=p[(p[:,2]>floor+.0035)&(p[:,2]<floor+.103)]
    if len(p)<9:return []
    cells=defaultdict(list);keys=np.floor(p[:,:2]/.0055).astype(int)
    for i,(x,y) in enumerate(keys):cells[(x,y)].append(i)
    left=set(cells);out=[]
    while left:
        first=left.pop();stack=[first];ids=[]
        while stack:
            x,y=stack.pop();ids.extend(cells[x,y])
            for u in (-1,0,1):
                for v in (-1,0,1):
                    k=(x+u,y+v)
                    if k in left:left.remove(k);stack.append(k)
        if len(ids)<15:continue
        cc=p[ids];lo,hi=np.percentile(cc,[1,99],axis=0);ext=hi-lo;c=(lo+hi)/2
        if max(ext[:2])<.027 or np.linalg.norm(ext[:2])>.216 or hi[2]-floor<.007 or min(ext[:2])<.006:continue
        if abs(c[0]-ctr[0])>.20 or abs(c[0])>.46:continue
        # Ignore clipped components rather than guessing a grasp at their edge.
        if max(abs(lo[0]-ctr[0]),abs(hi[0]-ctr[0]))>.231 or lo[1]<-.341:continue
        out.append({'category':'','p':c.tolist(),'cloud':cc})
    return out

def infer(o,models,table,bins,mapping):
    f=feature(o,table);scores={c:min(np.linalg.norm((g-f)*[1.2,1.05,.85]) for g in gs) for c,gs in models.items() if gs};c=min(scores,key=scores.get) if scores else None
    if c is None or (scores[c]>1.03 and len(set(mapping)|set(models))<len(bins)):
        c='survey_group_'+str(len(models));remember(models,c,f)
    return c

def merge(cache,o):
    if not any(np.linalg.norm(xy(o)-xy(v))<.040 for v in cache):cache.append(o)

def survey(r,j,bins,table,models,mapping,cache):
    if not bins:return
    sx=(-.29,.29,.0,-.335,.335,.0)[j%6];a='left' if sx<0 or (sx==0 and j%2==0) else 'right';ctr=np.array([sx,-.166]);q=pose(a,0.,0.);ok=False
    for z in (.239,.193,.153):
        if mv(r,'survey',a,link(np.r_[ctr,table+z],q),q):ok=True;break
    if not ok:return
    ob=r.observe_3d(reobserve=True);bins_update(ob['instances'],bins);live=[o for o in ob['instances'] if o['category']!='basket' and len(pts(o))>=6]
    for o in live:
        if not any(inside(xy(o),b) for b in bins):merge(cache,o)
        remember(models,o['category'],feature(o,table))
    parts=wrist_parts(r.observe_wrist(a),ctr,table,bins)
    for o in parts:
        if any(np.linalg.norm(xy(v)-xy(o))<.047 for v in live+cache):continue
        o['category']=infer(o,models,table,bins,mapping);merge(cache,o)
    r.retreat_home(a)

def policy(robot,memory):
    bins=[];mapping={};models={};drops=defaultdict(list);cache=[];hist=[];scans=0;idle=0
    for turn in range(64):
        if robot.remaining_steps()<48:break
        obs=robot.observe_3d(reobserve=bool(turn));scene=obs['instances'];table=float(obs.get('z_table',.765))
        if not .735<table<.795:table=.765
        bins_update(scene,bins);items=[o for o in scene if o['category']!='basket' and len(pts(o))>=6]
        for o in items:
            cat=o['category'];f=feature(o,table)
            # If the head later labels a category previously known only from a wrist survey, keep its bin.
            if cat not in mapping and not cat.startswith('survey_group_'):
                syn=[c for c in mapping if c.startswith('survey_group_') and models.get(c)]
                if syn:
                    c=min(syn,key=lambda c:min(np.linalg.norm(g-f) for g in models[c]))
                    if min(np.linalg.norm(g-f) for g in models[c])<.82:
                        mapping[cat]=mapping.pop(c);models.setdefault(cat,[]).extend(models.pop(c))
                        for v in cache:
                            if v['category']==c:v['category']=cat
            remember(models,cat,f)
        cache=[o for o in cache if all(np.linalg.norm(xy(o)-xy(v))>.043 for v in items)];items=items+cache
        assign(items,bins,mapping);choices=[]
        for o in items:
            cat=o['category'];x=xy(o)
            if cat not in mapping:continue
            j=mapping[cat];b=bins[j]
            if inside(x,b):continue
            past=[t for t,k,v in hist if k==cat and np.linalg.norm(x-v)<.038];n=len(past)
            if n>=5:continue
            d=x-b[0];cost=float(d@d)+.19*(x[0]*b[0][0]<-.011)+.27*n+.084*bool(past and past[-1]==turn-1)
            choices.append((cost,o,j,n))
        if not choices:
            idle+=1
            if scans<6 and bins and robot.remaining_steps()>74:
                survey(robot,scans,bins,table,models,mapping,cache);scans+=1;continue
            if idle>=2:break
            continue
        idle=0;_,o,j,n=min(choices,key=lambda t:t[0]);hist.append((turn,o['category'],xy(o).copy()));b=bins[j];occupied=[xy(v) for v in items if inside(xy(v),b)]+drops[j][-4:]
        moved,at=sort_one(robot,o,b,n,items,table,occupied)
        if moved:cache=[v for v in cache if np.linalg.norm(xy(v)-xy(o))>.085]
        if at is not None:drops[j].append(at)
    for a in ARMS:
        if robot.remaining_steps()<8:break
        if robot.opening(a)<.82:robot.gripper(a,1)
        s=robot.observe_3d()['state']
        if np.max(np.abs(np.asarray(s[a+'_arm_joint_state'])-s['initial'][a]))>.08:robot.retreat_home(a)
    return 'program_complete'
