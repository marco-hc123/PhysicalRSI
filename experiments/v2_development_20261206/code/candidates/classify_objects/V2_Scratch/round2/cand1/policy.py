import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
BASE={'left':[.613,-.3593,.6163,.3392],'right':[.3814,-.6197,.3785,.572]}
PI=math.pi

def unit(q):
    a=np.asarray(q,float);return a/max(1.e-10,np.linalg.norm(a))

def mul(a,b):
    w,x,y,z=a;W,X,Y,Z=b
    return np.array([w*W-x*X-y*Y-z*Z,w*X+x*W+y*Z-z*Y,w*Y-x*Z+y*W+z*X,w*Z+x*Y-y*X+z*W])

def quat(arm,yaw,tilt=0.,side=0.):
    q=mul([math.cos(yaw/2),0,0,math.sin(yaw/2)],unit(BASE[arm]));s=math.sin(tilt/2)/math.sqrt(1+side*side)
    return unit(mul([math.cos(tilt/2),s,-side*s,0],q)).tolist()

def wrist(tip,q):
    w,x,y,z=q
    return np.asarray(tip,float)-.145*np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])

def jaw(arm):
    w,x,y,z=unit(BASE[arm]);return math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))

def short(x):return (x+PI/2)%PI-PI/2

def ik(r,a,p,q):return r.check_ik(a,p.tolist(),q,details=True,kinematic=True)['ok']

def pts(o):
    p=np.asarray(o['cloud'],float)
    if p.ndim!=2 or p.shape[1]<3:return np.empty((0,3))
    p=p[:,:3];return p[np.isfinite(p).all(axis=1)]

def xy(o):return np.asarray(o['p'][:2],float)

def near(a,b,dist):return np.linalg.norm(xy(a)-xy(b))<dist

def binbox(o):
    p=pts(o)
    if len(p)>30:
        lo,hi=np.percentile(p,[1,99],axis=0)
        if min((hi-lo)[:2])>.10:return ((hi+lo)[:2]/2,(hi-lo)[:2]/2,float(hi[2]))
    d=np.asarray(o.get('d',[.25,.16,.07]),float);return xy(o),d[:2]/2,float(o['p'][2]+.5*d[2])

def inside(c,b,margin=.007):return bool(np.all(np.abs(c-b[0])<np.maximum(.025,b[1]-margin)))

def geom(o):
    p=pts(o);X=p[:,:2];m=X.mean(axis=0);v,E=np.linalg.eigh((X-m).T@(X-m)/len(p));u=E[:,1];w=E[:,0];t=(X-m)@u;s=(X-m)@w
    return p,m,u,w,t,s

def feature(o,table):
    p,m,u,w,t,s=geom(o);l,h=np.percentile(t,[2,98]);a,b=np.percentile(s,[2,98]);H=max(np.percentile(p[:,2],96)-table,np.ptp(np.percentile(p[:,2],[3,97])))
    return np.array([max(h-l,b-a,.008),max(.005,min(h-l,b-a)),max(.005,H)])

def ispen(f):return f[0]>.09 and f[0]>3.5*f[1] and f[2]<.031

def fd(f,g):
    z=np.log(f/g);return float(np.sqrt(z[0]**2+.58*z[1]**2+.48*z[2]**2))+.70*bool(ispen(f)!=ispen(g))

def grasp_shape(o,table,n):
    p,m,u,w,t,s=geom(o);lo,hi=np.percentile(t,[2,98]);L=hi-lo;W=np.ptp(np.percentile(s,[2,98]));mid=(lo+hi)/2
    k=mid+L*[0.,.075,-.12,.16,-.18,.02][n%6];sel=np.abs(t-k)<max(.009,min(.020,.18*L));sv=s[sel] if sel.sum()>=4 else s
    c=m+k*u+w*np.mean(np.percentile(sv,[6,94]));local=p[np.linalg.norm(p[:,:2]-c,axis=1)<max(.018,min(.032,W*.6))];top=float(np.percentile((local if len(local)>4 else p)[:,2],89));bottom=float(np.clip(np.percentile(p[:,2],4),table,table+.011));z=max(table+.008,bottom+.45*max(.006,top-bottom))
    return c,z,math.atan2(u[1],u[0]),float(L),float(W),top

def source(r,arm,sh,n,table):
    c,z,ang,L,W,top=sh;d=short(ang+PI/2-jaw(arm));thin=top<table+.023;long=L>1.28*W
    ys=[d,d+PI,0.,d*.55,-.65,.65] if long else [0.,d,d+PI,-.65,.65]
    if n%4==3:ys=[d+PI,0.,d]+ys[3:]
    base=.003 if thin else 0.;base+=([0,.004,.008,-.002,.011,.001][n%6]);heights=[base,base+.006,base+.012,base+.018,base+.025,base+.032]
    tilts=[0.,.26,.47,-.23,.69] if thin or c[1]<-.09 else [.30,0.,.55,-.2,.75]
    # Tiered search: avoid spending all candidates at an infeasible tip height.
    opts=[]
    for dz in heights:
        zz=max(table+.007,z+dz)
        for ti,tilt in enumerate(tilts):
            side=float(np.clip((c[0]-(-.30 if arm=='left' else .30))*2,-.85,.85)) if ti>=2 else 0.
            for yaw in ys:
                q=quat(arm,yaw,tilt,side);p=wrist([*c,zz],q);k=r.check_ik(arm,p.tolist(),q,details=True,kinematic=True)
                if not k['ok']:continue
                for rise in (.108,.078):
                    hi=p+[0,0,rise]
                    if ik(r,arm,hi,q):
                        err=abs(short(jaw(arm)+yaw-ang-PI/2)) if long else 0.
                        score=min(6.,k['joint_cost'])*.12+err*(1.35 if thin else .75)+.27*abs(tilt)+(.10 if rise<.09 else 0)
                        opts.append((score,p,hi,q,yaw,tilt,side));break
            if len(opts)>=3:break
        if opts:break
    opts.sort(key=lambda v:v[0]);return opts[:4]

def drops(r,arm,b,sh,g,items):
    c,z,ang,L,W,top=sh;_,p,hi,sq,sy,st,ss=g;bc,half,rim=b;sg=-1 if arm=='left' else 1
    # A straight-on carry keeps both jaws level; use forward reach tilt as necessary.
    long=L>.093 and L>1.6*W;dyaw=short(-ang) if long else 0.;ys=[sy+dyaw,sy+dyaw+PI,sy,0.] if long else [sy,0.,sy+PI];ys=list(dict.fromkeys(ys));slack=max(0.,min(.051,half[0]-L*.50-.016));occ=[xy(o)[0]-bc[0] for o in items if inside(xy(o),b)]
    off=(slack if sum(occ)<0 else -slack) if occ else (sg*slack*.54 if abs(bc[0])<.13 else 0.);side=float(np.clip((bc[0]-sg*.32)*2.1,-1.,1.));cand=[];seen=set()
    for ox,oy in [(off,-.005),(sg*min(.045,slack),-.024),(0.,.006)]:
        for yaw in ys:
            for t,s in [(st,ss),(.30,side),(.56,side),(.78,side),(.97,side),(0.,0.)]:
                q=quat(arm,yaw,t,s);dest=wrist([bc[0]+ox,bc[1]+oy,rim+.055],q);key=tuple(np.round(dest,3))+tuple(np.round(q,2))
                if key in seen:continue
                seen.add(key)
                if ik(r,arm,dest,q):
                    score=math.acos(min(1.,abs(float(np.dot(sq,q)))))+.25*abs(t)+.38*abs(short(ang+yaw-sy))*long+1.7*abs(ox-off)+abs(oy+.005)
                    if long and abs(math.sin(ang+yaw-sy))*L>2*half[1]-.025:score+=1.
                    cand.append((score,dest,q))
            if len(cand)>=4:break
        if cand:break
    cand.sort(key=lambda x:x[0]);return cand[:5]

def sort_one(r,o,b,items,table,n):
    sh=grasp_shape(o,table,n);c,z,ang,L,W,top=sh;bx=b[0][0];net=c[0]*1.5+bx
    if abs(c[0])>.14 and bx*c[0]<0:net=c[0]
    arms=list(ARMS if net<0 else reversed(ARMS));g0=None;chosen=None
    for arm in arms:
        gs=source(r,arm,sh,n,table)
        if gs and g0 is None:g0=(arm,gs)
        for g in gs[:3]:
            ds=drops(r,arm,b,sh,g,items)
            if ds and r.move('approach',arm,g[2].tolist(),g[3]):chosen=arm,g,ds;break
        if chosen:break
    if not chosen and g0 and abs(c[0]-bx)>.17:
        arm,gs=g0
        for g in gs[:2]:
            if r.move('approach',arm,g[2].tolist(),g[3]):chosen=arm,g,[];break
    if not chosen:return 'plan',None
    arm,g,ds=chosen;_,p,hi,q,sy,st,ss=g
    if r.opening(arm)<.89:r.gripper(arm,1)
    if not r.move('contact',arm,p.tolist(),q,slow=True):r.retreat_home(arm);return 'miss',None
    r.preclose_servo(arm,p.tolist(),q,max_steps=10);r.steady_close(arm)
    ok=r.move('lift',arm,(p+[0,0,.035]).tolist(),q,slow=True)
    if ok and r.opening(arm)>.003:ok=r.move('lift',arm,hi.tolist(),q,slow=True)
    result='miss';hint=None
    if ok and r.opening(arm)>.003:
        for _,dp,dq in ds:
            if r.move('transport',arm,dp.tolist(),dq,slow=True):
                low=dp-[0,0,.031];r.move('settle_above_basket',arm,low.tolist(),dq,slow=True);result='drop' if r.opening(arm)>.003 else 'lost';r.gripper(arm,1);r.move('clear_basket',arm,(dp+[0,0,.025]).tolist(),dq);break
        if result=='miss' and abs(bx-c[0])>.16:
            sg=1 if bx>=0 else -1;spots=[np.array([x,y]) for x in (sg*.032,0.,-sg*.032) for y in (-.18,-.24,-.125)]
            other=[xy(i) for i in items if i is not o];spots.sort(key=lambda s:-min([np.linalg.norm(s-u) for u in other]+[.22]))
            for s in spots:
                pp=wrist([*s,max(table+.043,z+.021)],q)
                if ik(r,arm,pp,q) and r.move('transfer_spot',arm,pp.tolist(),q,slow=True):r.gripper(arm,1);hint=s;result='transfer';break
    if result=='miss':
        r.move('recover_above_source',arm,hi.tolist(),q,slow=True);r.gripper(arm,1)
    r.retreat_home(arm);return result,hint

def wrist_items(data,bins,table):
    if isinstance(data,dict):raw=data.get('cloud',[])
    elif isinstance(data,(list,tuple)) and len(data)==4:raw=data[0]
    else:return []
    p=np.asarray(raw,float)
    if p.ndim<2 or p.shape[-1]<3:return []
    p=p.reshape(-1,p.shape[-1])[:,:3];p=p[np.isfinite(p).all(axis=1)]
    p=p[(abs(p[:,0])<.55)&(p[:,1]>-.39)&(p[:,1]<.035)&(p[:,2]>table-.02)&(p[:,2]<table+.25)]
    if len(p)<18:return []
    floor=p[abs(p[:,2]-table)<.009,2];plane=table
    if len(floor)>100:
        modes=np.round((floor-table)*1000).astype(int)+12;peak=np.bincount(modes).argmax()-12
        if abs(peak)<=6:plane=table+peak*.001
    p=p[p[:,2]>plane+.0025]
    for bc,half,rim in bins:p=p[~((abs(p[:,0]-bc[0])<half[0]+.005)&(p[:,1]>bc[1]-half[1]-.004))]
    if len(p)<12:return []
    # Connected occupied XY cells (world frame), retaining the original Z samples.
    grid=np.floor(p[:,:2]/.006).astype(int);cells,rev=np.unique(grid,axis=0,return_inverse=True);ids={tuple(k):i for i,k in enumerate(cells)};labels=np.full(len(cells),-1,int);num=0
    for i in range(len(cells)):
        if labels[i]>=0:continue
        stack=[i];labels[i]=num
        while stack:
            h=stack.pop();a,b=cells[h]
            for da,db in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
                j=ids.get((a+da,b+db),-1)
                if j>=0 and labels[j]<0:labels[j]=num;stack.append(j)
        num+=1
    ans=[];lab=labels[rev]
    for k in range(num):
        block=p[lab==k]
        if len(block)<16:continue
        lo,hi=np.percentile(block,[1,99],axis=0);span=hi-lo
        if max(span[:2])<.020 or max(span[:2])>.205 or hi[2]>plane+.103 or lo[2]>plane+.045 or hi[2]<plane+.0045:continue
        center=(lo+hi)/2
        if center[1]<-.348 or abs(center[0])>.498:continue
        o={'category':'','p':center.tolist(),'cloud':block,'wrist_only':True};f=feature(o,plane)
        if f[0]>.21 or f[1]>.108 or (f[1]<.008 and f[0]<.077):continue
        ans.append(o)
    return ans

def learn(ex,cat,o,table):
    f=feature(o,table)
    if cat and all(fd(f,g)>.09 for g in ex[cat]) and len(ex[cat])<45:ex[cat].append(f)

def merge(cache,o):
    for j,a in enumerate(cache):
        if near(a,o,.036) and (a['category']==o['category'] or not a['category'] or not o['category']):
            if not a['category'] or o['category']:cache[j]=o
            return
    cache.append(o)

def head(r,bins,ex,table,refresh):
    obs=r.observe_3d(reobserve=refresh);items=[]
    for o in sorted(obs['instances'],key=lambda a:a['p'][0]):
        if o['category']=='basket':
            b=binbox(o)
            if not bins or min(np.linalg.norm(v[0]-b[0]) for v in bins)>.14:bins.append(b)
        elif len(pts(o))>=6:
            items.append(o)
            if not any(inside(xy(o),b,-.005) for b in bins):learn(ex,o['category'],o,table)
    return items

def scan(r,arm,c,cache,bins,ex,table):
    moved=False
    for lift,tilt in ((.182,0.),(.145,.18),(.12,.36)):
        q=quat(arm,0.,tilt);p=wrist([*c,table+lift],q)
        if ik(r,arm,p,q) and r.move('inspect_table',arm,p.tolist(),q):moved=True;break
    if not moved:return
    scene=head(r,bins,ex,table,True)
    for o in scene:merge(cache,o)
    chunks=wrist_items(r.observe_wrist(arm),bins,table)
    for o in chunks:
        matched=[a for a in cache if a['category'] and near(a,o,.037)]
        if matched:
            a=min(matched,key=lambda a:np.linalg.norm(xy(o)-xy(a)));learn(ex,a['category'],o,table)
        else:merge(cache,o)
    r.retreat_home(arm)

def label(items,ex,assigned,bins,table):
    # Unknown wrist components may introduce a category, but never displace a native label.
    known=set(ex)|set(assigned)|{o['category'] for o in items if o['category']};novel=[]
    for o in items:
        if o['category']:continue
        f=feature(o,table);scores=sorted((min(fd(f,g) for g in v),k) for k,v in ex.items() if v)
        if scores and (scores[0][0]<.58 or len(known)>=len(bins)):o['category']=scores[0][1]
        else:novel.append((f,o))
    novel.sort(key=lambda v:-v[0][0]);pending=[]
    for f,o in novel:
        scores=sorted((min(fd(f,g) for g in v),k) for k,v in ex.items() if v)
        if scores and (scores[0][0]<.61 or len(known)>=len(bins)):cat=scores[0][1]
        elif len(known)<len(bins):
            j=0
            while 'shape'+str(j) in known:j+=1
            cat='shape'+str(j);known.add(cat);ex[cat].append(f)
        else:continue
        o['category']=cat

def assign(items,bins,assigned):
    by=defaultdict(list)
    for o in items:
        if o['category']:by[o['category']].append(xy(o))
    free=[j for j in range(len(bins)) if j not in assigned.values()];cats=sorted((k for k in by if k not in assigned),key=lambda k:(k.startswith('shape'),-len(by[k])))[:len(free)]
    if not cats:return
    def cost(js):
        total=0.
        for cat,j in zip(cats,js):
            b=bins[j];a=[]
            for c in by[cat]:
                d=c-b[0];cross=abs(b[0][0])>.13 and c[0]*b[0][0]<-.008;a.append(float(d@d)+(.26+abs(c[0]) if cross else 0.)-2*inside(c,b))
            total+=sum(a)+.40*max(a)
        return total
    assigned.update(zip(cats,min(itertools.permutations(free,len(cats)),key=cost)))

def reconcile(items,assigned,ex,bins,table):
    # If a category first seen only in a wrist view gets a native name, preserve its bin.
    names={o['category'] for o in items if o['category'] and not o['category'].startswith('shape')}
    for cat in names:
        if cat in assigned:continue
        syn=[s for s in assigned if s.startswith('shape') and ex.get(s)];f=ex.get(cat,[])
        if not f or not syn:continue
        ds=sorted((min(fd(a,b) for a in ex[s] for b in f),s) for s in syn)
        if ds[0][0]<.58 or len(set(assigned.values()))>=len(bins):
            s=ds[0][1];assigned[cat]=assigned.pop(s);ex[cat].extend(ex.pop(s))
            for a in items:
                if a['category']==s:a['category']=cat

def policy(robot,memory):
    r=robot;bins=[];cache=[];assigned={};ex=defaultdict(list);hist=[];table=float(r.observe_3d().get('z_table',.765))
    if not .71<table<.82:table=.765
    for a in head(r,bins,ex,table,False):merge(cache,a)
    # The parked grippers often mask objects at the two outer edges.
    for arm,xx in [('left',-.315),('right',.315)]:
        if r.remaining_steps()>220:scan(r,arm,[xx,-.16],cache,bins,ex,table)
    passes=0
    for turn in range(45):
        if r.remaining_steps()<58:break
        now=head(r,bins,ex,table,True)
        for o in now:
            cache[:]=[a for a in cache if not (near(a,o,.040) and (a['category']==o['category'] or a.get('wrist_only',False)))];merge(cache,o)
        items=list(cache);reconcile(items,assigned,ex,bins,table);label(items,ex,assigned,bins,table);assign(items,bins,assigned);choices=[]
        for o in items:
            cat=o['category'];c=xy(o)
            if cat not in assigned:continue
            b=bins[assigned[cat]]
            if inside(c,b):continue
            ns=[v for k,pos,v in hist if k==cat and np.linalg.norm(c-pos)<.033];n=len(ns)
            if n>=6 or ns.count('plan')>=3:continue
            d=c-b[0];cost=float(d@d)+.21*(b[0][0]*c[0]<-.012)+.28*n+.028*o.get('wrist_only',False)
            choices.append((cost,o,b,n))
        if not choices:
            if passes>=3 or r.remaining_steps()<84:break
            targets=[[('left',-.115,-.175),('right',.13,-.175)],[('left',-.34,-.238),('right',.345,-.236)],[('left',-.22,-.097),('right',.235,-.095)]][passes];passes+=1
            for arm,x,y in targets:
                if r.remaining_steps()>75:scan(r,arm,[x,y],cache,bins,ex,table)
            continue
        _,o,b,n=min(choices,key=lambda v:v[0]);res,hint=sort_one(r,o,b,items,table,n);hist.append((o['category'],xy(o).copy(),res))
        if res in ('drop','lost','transfer') or (n>=1 and not any(near(o,a,.030) for a in now)):
            cache[:]=[a for a in cache if a is not o and not (a['category']==o['category'] and near(a,o,.025))]
        if hint is not None:
            shift=hint-xy(o);p=pts(o).copy();p[:,:2]+=shift;merge(cache,dict(o,p=[*hint,o['p'][2]],cloud=p))
    for arm in ARMS:
        if r.remaining_steps()<6:break
        if r.opening(arm)<.85:r.gripper(arm,1)
        st=r.observe_3d()['state']
        if np.max(np.abs(np.asarray(st[arm+'_arm_joint_state'])-st['initial'][arm]))>.08:r.retreat_home(arm)
    return 'program_complete'
