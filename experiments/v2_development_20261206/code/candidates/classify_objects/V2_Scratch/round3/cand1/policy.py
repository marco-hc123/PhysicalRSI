import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
BASE={'left':[.613,-.3593,.6163,.3392],'right':[.3814,-.6197,.3785,.572]}
PI=math.pi

def side(a):return -1 if a=='left' else 1

def unit(v):
    v=np.asarray(v,float);return v/max(np.linalg.norm(v),1e-10)

def mul(a,b):
    w,x,y,z=a;t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])

def rot(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def short(v):return (v+PI/2)%PI-PI/2

def wrap(v):return (v+PI)%(2*PI)-PI

def pose(a,y,t,lat=0,level=False):
    q=mul([math.cos(y/2),0,0,math.sin(y/2)],BASE[a]);ax=unit([1,-lat])
    if level:
        v=unit(rot(q)[:2,1]);ax=v if ax@v>=0 else -v
    s=math.sin(t/2);q=mul([math.cos(t/2),s*ax[0],s*ax[1],0],q)
    return (q if q[0]>=0 else -q).tolist()

def link(t,q):return np.asarray(t)-.145*rot(q)[:,0]

def pts(o):
    p=np.asarray(o.get('cloud',[]),float)
    if p.ndim!=2 or p.shape[1]<3:return np.empty((0,3))
    p=p[:,:3];return p[np.isfinite(p).all(axis=1)]

def xy(o):return np.asarray(o['p'][:2],float)

def dist(o,v):return np.linalg.norm(xy(o)-xy(v))

def mv(r,stage,a,p,q,slow=False):return bool(r.move(stage,a,np.asarray(p).tolist(),q,slow=slow))

def ik(r,a,p,q):return r.check_ik(a,np.asarray(p).tolist(),q,details=True,kinematic=True)

def inside(p,b):return np.all(abs(p-b[0])<b[1]-.007)

def margin(p,b):
    d=abs(p-b[0])-b[1];return np.linalg.norm(np.maximum(d,0))+min(0.,max(d))

def update_bins(obs,bins):
    for o in sorted(obs,key=lambda v:v['p'][0]):
        if o['category']!='basket':continue
        p=pts(o)
        if len(p)>30:
            l,h=np.percentile(p,[1,99],axis=0);c=(l[:2]+h[:2])*.5;half=(h[:2]-l[:2])*.5;z=h[2]
        else:c=xy(o);half=np.asarray(o.get('d',[.25,.16,.074])[:2])*.5;z=o['p'][2]+.036
        b=(c,np.clip(half,.062,.155),np.clip(z,.815,.89));ds=[np.linalg.norm(v[0]-c) for v in bins]
        if not ds or min(ds)>.14:bins.append(b)
        elif min(ds)<.09 and max(abs(bins[np.argmin(ds)][1]-b[1]))<.016:bins[np.argmin(ds)]=b

def frame(o):
    p=pts(o);m=np.mean(p[:,:2],axis=0);u=p[:,:2]-m;e,E=np.linalg.eigh(u.T@u/len(p));v=u@E;l,h=np.percentile(v,[2,98],axis=0)
    return p,m,E,v,(l+h)*.5,np.maximum(h-l,.002),e[1]/max(1e-8,e[0])

def feature(o,table):
    p,m,E,v,mid,d,ratio=frame(o);z=np.percentile(p[:,2],96)-table
    # Profile on a common, scale-independent grid (low weight compared with dimensions).
    uv=np.clip(((v-mid)/d+.5)*[5,8],0,[4.999,7.999]).astype(int);occ=np.zeros((5,8),bool);occ[uv[:,0],uv[:,1]]=1
    return np.r_[np.log(np.maximum([d[1],d[0],z],[.014,.007,.007]))*[1.22,1.0,.78],.48*np.mean(occ),.30*np.clip((np.median(p[:,2])-table)/max(.008,z),0,1)]

def remember(models,c,f):
    arr=models.setdefault(c,[])
    if len(arr)<36 and all(np.linalg.norm(f-g)>.075 for g in arr):arr.append(f)

def distance(f,fs):return min([float(np.linalg.norm(f-g)) for g in fs]+[10.])

def learn_live(items,models,mapping,cache,table):
    for o in items:
        c=o['category'];f=feature(o,table)
        if c not in models or c not in mapping:
            syn=[s for s in models if s.startswith('survey:')]
            if syn:
                s=min(syn,key=lambda k:distance(f,models[k]))
                if distance(f,models[s])<.90 and c not in mapping:
                    if s in mapping:mapping[c]=mapping.pop(s)
                    models.setdefault(c,[]).extend(models.pop(s));
                    for v in cache:
                        if v['category']==s:v['category']=c
        remember(models,c,f)

def label(cache,models,table,bins):
    unknown=[o for o in cache if not o['category']]
    if not unknown:return
    fs=[feature(o,table) for o in unknown];ds=lambda f:min([distance(f,gs) for gs in models.values()]+[10.])
    while len(models)<len(bins):
        i=max(range(len(fs)),key=lambda i:ds(fs[i]));f=fs[i];gap=ds(f)
        if gap<.54:break
        j=0
        while 'survey:'+str(j) in models:j+=1
        models['survey:'+str(j)]=[f]
    if not models:return
    for f,o in zip(fs,unknown):o['category']=min(models,key=lambda c:distance(f,models[c]))
    for f,o in zip(fs,unknown):
        c=o['category'];d=distance(f,models[c]);other=min([distance(f,gs) for k,gs in models.items() if k!=c]+[10.])
        if c.startswith('survey:') or d<.62 and other>d+.16:remember(models,c,f)

def assign(items,bins,mapping):
    free=[i for i in range(len(bins)) if i not in mapping.values()];groups=defaultdict(list)
    for o in items:
        if o['category']:groups[o['category']].append(xy(o))
    cats=sorted(set(groups)-set(mapping),key=lambda c:-len(groups[c]))[:len(free)]
    def cost(c,b):
        scores=[]
        for p in groups[c]:
            d=p-b[0];cross=abs(b[0][0])>.13 and p[0]*b[0][0]<-.005
            scores.append(d@d+(1.3*abs(p[0])+.12 if cross else 0)-2*inside(p,b))
        return sum(scores)+.45*max(scores)
    if cats:
        order=min(itertools.permutations(free,len(cats)),key=lambda order:sum(cost(c,bins[i]) for c,i in zip(cats,order)));mapping.update(zip(cats,order))

def world(w,ctr,table):
    if not isinstance(w,dict) or w.get('cloud') is None:return None
    p=np.asarray(w['cloud'],float)
    if p.ndim<2 or p.shape[-1]<3:return None
    p=p.reshape(-1,p.shape[-1])[:,:3];p=p[::max(1,len(p)//100000)];p=p[np.isfinite(p).all(axis=1)]
    if len(p)<30:return None
    cand=[p];T=np.asarray(w.get('extrinsic_matrix',[]),float)
    if T.shape==(4,4):cand.extend([p@T[:3,:3].T+T[:3,3],(p-T[:3,3])@T[:3,:3]])
    def support(v):return np.count_nonzero((abs(v[:,2]-table)<.006)&(abs(v[:,0]-ctr[0])<.255)&(abs(v[:,1]-ctr[1])<.23))
    best=max(cand,key=support);return best if support(best)>28 else None

def components(w,ctr,table,bins,local=False):
    p=world(w,ctr,table)
    if p is None:return []
    rad=.14 if local else .26
    p=p[(abs(p[:,0]-ctr[0])<rad)&(abs(p[:,0])<.49)&(p[:,1]>-.37)&(p[:,1]<.10)&(abs(p[:,1]-ctr[1])<rad)]
    g=p[abs(p[:,2]-table)<.008,2];floor=np.median(g) if len(g)>30 else table
    p=p[(p[:,2]>floor+.0030)&(p[:,2]<floor+.116)]
    for c,half,z in bins:p=p[np.any(abs(p[:,:2]-c)>half+.004,axis=1)]
    if len(p)<12:return []
    cells=defaultdict(list)
    for i,k in enumerate(np.floor(p[:,:2]/.006).astype(int)):cells[(k[0],k[1])].append(i)
    left=set(cells);out=[]
    while left:
        stack=[left.pop()];ids=[]
        while stack:
            x,y=stack.pop();ids.extend(cells[x,y])
            for u in (-1,0,1):
                for v in (-1,0,1):
                    k=(x+u,y+v)
                    if k in left:left.remove(k);stack.append(k)
        if len(ids)<14:continue
        cc=p[ids];l,h=np.percentile(cc,[1,99],axis=0);d=h-l;c=(h+l)*.5
        if not .024<np.linalg.norm(d[:2])<.219 or h[2]-floor<.006 or min(d[:2])<.005:continue
        if abs(c[0])>.466 or abs(c[0]-ctr[0])>rad-.022:continue
        if not local and (max(abs(l[0]-ctr[0]),abs(h[0]-ctr[0]))>rad-.002 or l[1]<-.367):continue
        out.append({'category':'','p':c.tolist(),'cloud':cc,'wrist':True})
    return out

def detections(ob):return [o for o in ob['instances'] if o['category']!='basket' and len(pts(o))>=6]

def survey(r,j,bins,table,models,mapping,cache):
    sx=(-.30,.30,0.,-.37,.37,-.19,.19)[j%7];sy=(-.17,-.17,-.22,-.19,-.19,-.095,-.095)[j%7];ctr=np.array([sx,sy]);a='left' if sx<=0 else 'right';q=pose(a,0,0)
    for z in (.23,.19,.157):
        p=link(np.r_[ctr,table+z],q)
        if ik(r,a,p,q)['ok'] and mv(r,'survey',a,p,q):break
    else:return
    ob=r.observe_3d(reobserve=True);update_bins(ob['instances'],bins);live=detections(ob);learn_live(live,models,mapping,cache,table)
    for o in live:
        cache[:]=[v for v in cache if dist(o,v)>.039]
        if not any(inside(xy(o),b) for b in bins):cache.append(o)
    for o in components(r.observe_wrist(a),ctr,table,bins):
        if not any(dist(o,v)<.042 for v in cache+live):cache.append(o)
    r.retreat_home(a)

def shape(o,table,bins,n,others):
    p,m,E,v,mid,d,ratio=frame(o);cen=m+E@mid;theta=math.atan2(E[1,1],E[0,1]);best=None
    thin=d[1]>.079 and d[0]<.027
    shifts=(0.,-.16,.16,-.28,.28) if thin or ratio>1.65 else (0.,-.13,.13)
    want=(0.,-.15,.19,-.26,.27)[n%5]
    for f in shifts:
        s=mid.copy();s[1]+=f*d[1];band=abs(v[:,1]-s[1])<max(.009,min(.022,.17*d[1]))
        if sum(band)<4:continue
        u0,u1=np.percentile(v[band,0],[5,95]);s[0]=.5*(u0+u1);at=m+E@s;top=np.percentile(p[band,2],87);w=u1-u0
        clear=min([margin(at,b) for b in bins]+[.14]);nb=min([np.linalg.norm(at-xy(t)) for t in others if t is not o and dist(o,t)>.026]+[.20]);score=1.65*min(clear,.066)+.55*min(nb,.067)-.057*abs(f-want)-.75*max(0.,w-.051)
        if thin:score+=.60*min(w,.021)+.47*min(.023,top-table)
        if best is None or score>best[0]:best=score,at,top
    if best is None:at=cen;top=np.percentile(p[:,2],88)
    else:_,at,top=best
    bot=np.clip(np.percentile(p[:,2],4),table,table+.013);z=np.clip(bot+(.42 if thin else .48)*(top-bot)-.001*(n%2),table+.004,max(table+.005,top-.001));tip=np.r_[at,z]
    return tip,theta,ratio,d,np.r_[cen-at,0],thin

def picks(r,a,sh,n,bins):
    tip,theta,ratio,d,off,thin=sh;g=rot(BASE[a])[:,1];gy=math.atan2(g[1],g[0]);delta=short(theta+PI/2-gy);near=min([margin(tip[:2],b) for b in bins]+[.30]);lat=np.clip((tip[0]-side(a)*.28)*2,-.85,.85)
    base=delta if ratio>1.4 else 0.;out=[]
    if ratio>1.4:ys=[base,wrap(base+PI),wrap(base+.37),wrap(base-.37),0.,wrap(base+.75),wrap(base-.75)]
    else:ys=[0.,delta,-.63,.63,wrap(delta+PI)]
    if near<.064:ys.extend([short(-gy),short(-gy+.26),short(-gy-.26)])
    # Penalize poses that place an open fingertip inside the basket wall, even if link IK is possible there.
    seen=set();spec=[]
    for y in ys:
        for t,level in ([(0,False),(.22,True),(.40,True),(.32,False),(.57,True),(.61,False)] if thin else [(0,False),(.28,False),(.49,False),(.32,True),(.69,False)]):
            q=pose(a,y,t,lat,level);key=tuple(np.round(q,3))
            if key in seen:continue
            seen.add(key);R=rot(q);ax=R[:,1];p=link(tip,q);clear=near
            if near<.105:
                clear=min(margin(tip[:2]+s*ax[:2]-h*R[:2,0],b) for b in bins for s in (-.046,0,.046) for h in (.0,.040))
            ang=abs(short(y-delta)) if ratio>1.4 else .16*abs(wrap(y));flip=.055*(int(abs(wrap(y-base))>PI/2)!=(n%3==1));des=.27 if near<.08 and not thin else (.22 if n%3==1 else 0.)
            score=.72*ang+flip+.60*abs(t-des)+(1.12 if thin else .36)*abs(ax[2])+53*max(0.,.010-clear)
            if near<.065:score+=.22*max(0.,.22-R[1,0])
            spec.append((score,p,q,y))
    spec.sort(key=lambda v:v[0]);seen=set()
    for dz in (0.,.004,.009,.015,.023,.033):
        for pre,p,q,y in spec:
            key=tuple(q)
            if key in seen:continue
            pp=p+[0,0,dz];k=ik(r,a,pp,q)
            if not k['ok']:continue
            hi=pp+[0,0,.089 if near>.058 else .104]
            if not ik(r,a,hi,q)['ok']:continue
            seen.add(key);score=pre+.095*min(k['joint_cost'],6)+28*dz
            out.append((score,pp,hi,p,q,y))
            if len(out)>=6:break
        if len(out)>=5 or (out and dz>=.009):break
    return sorted(out,key=lambda v:v[0])[:4]

def lands(a,b,sh,y0,q0,occ,n):
    tip,theta,ratio,d,off,thin=sh;c,half,rim=b;long=d[1]>.098;lat=np.clip((c[0]-.29*side(a))*2.3,-.9,.9);sy=wrap(y0+short(-theta));ys=([sy,wrap(sy+PI),y0,0.] if long else [y0,0.,short(y0),.72,-.72]);space=np.maximum(.003,np.minimum([.058,.026],half-[.022,.021]-.5*np.array([d[1],d[0]])))
    spots=[c+space*[x,y] for x in (-1,0,1) for y in (-.8,0,.8)]
    center=max(spots,key=lambda p:min([np.linalg.norm(p-u) for u in occ]+[.3])-.24*np.linalg.norm(p-c));inv=rot(q0).T
    for cc in (center,c+np.array([side(a)*space[0]*.68,-.008])):
        for t in (.52,.74,.34,.96,1.15,.12):
            for y in ys:
                q=pose(a,y,t,lat);z=rim+(.045 if long else .040);p=link(np.r_[cc,z]-rot(q)@inv@off,q);yield p,q,cc

def transfer(r,a,sh,q,b,items,table):
    sgn=np.sign(b[0][0]);spots=[np.array([x*sgn,y]) for x in (.045,.018,-.018) for y in (-.155,-.208,-.25)];spots.sort(key=lambda p:min([np.linalg.norm(xy(o)-p) for o in items]+[.3])-.3*abs(p[0]-.04*sgn),reverse=True)
    for cc in spots[:7]:
        dst=link(np.r_[cc,max(table+.030,sh[0][2]+.010)],q);hi=dst+[0,0,.069]
        if ik(r,a,dst,q)['ok'] and mv(r,'transfer_above',a,hi,q) and mv(r,'transfer_spot',a,dst,q,True):
            r.gripper(a,1);mv(r,'clear_transfer',a,hi,q);return cc
    return None

def sort_one(r,o,b,bins,n,items,table,occ):
    sh=shape(o,table,bins,n,items);x=sh[0][0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.7*max(0,-side(a)*x-.03)+.88*max(0,-side(a)*bx-.05)-.13*x*side(a));fb=None;plan=None
    for a in order:
        for _,p,hi,p0,q,y in picks(r,a,sh,n,bins)[:3]:
            if fb is None:fb=(a,p,hi,p0,q,y,[])
            ds=[]
            for dp,dq,cc in lands(a,b,sh,y,q,occ,n):
                if ik(r,a,dp,dq)['ok']:ds.append((dp,dq,cc))
                if len(ds)>=3:break
            if ds and mv(r,'approach',a,hi,q):plan=(a,p,hi,p0,q,y,ds);break
        if plan:break
    if not plan and fb and abs(bx-x)>.20 and mv(r,'approach',fb[0],fb[2],fb[4]):plan=fb
    if not plan:return False,None,None
    a,p,hi,p0,q,y,ds=plan
    if r.opening(a)<.87:r.gripper(a,1)
    # Verify a survey-only or previously missed target at the overhead pose. Only apply small, shape-consistent corrections.
    if o.get('wrist') or n:
        parts=components(r.observe_wrist(a),sh[0][:2],table,bins,True)
        if parts:
            v=min(parts,key=lambda t:dist(t,o));sh2=shape(v,table,bins,n,items);dxy=sh2[0]-sh[0];ferr=np.linalg.norm(np.log(np.maximum(sh2[3],.008)/np.maximum(sh[3],.008)))
            if dist(v,o)<.045 and np.linalg.norm(dxy[:2])<.043 and ferr<.55 and (not sh[5] or abs(short(sh[1]-sh2[1]))<.36):
                dxy[2]=np.clip(dxy[2],-.007,.007)
                if ik(r,a,p+dxy,q)['ok']:p=p+dxy;p0=p0+dxy;hi=hi+dxy
    for dz in (0.,.003,.006,.010,.016):
        t=p0+[0,0,dz]
        if t[2]>=p[2]:break
        if ik(r,a,t,q)['ok']:p=t;break
    if not mv(r,'contact',a,p,q,True):r.retreat_home(a);return False,None,None
    servo=p.copy();servo[2]=max(p0[2],p[2]-.015);r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a)
    nearest=min(bins,key=lambda b:margin(sh[0][:2],b));near=margin(sh[0][:2],nearest);held=r.opening(a)>.002
    if held and near<.058:
        dr=sh[0][:2]-np.clip(sh[0][:2],nearest[0]-nearest[1],nearest[0]+nearest[1]);dr=unit(dr)*.025;via=p+np.r_[dr,.030];held=mv(r,'extract',a,via,q,True) and r.opening(a)>.002
        if held:hi=hi+np.r_[dr,0.]
    if held:held=mv(r,'lift',a,hi,q,True) and r.opening(a)>.002
    at=None;stage=None;opened=False
    if held:
        tried=0;seen=set()
        for dp,dq,cc in itertools.chain(ds,lands(a,b,sh,y,q,occ,n)):
            key=tuple(np.round(dp,3))+tuple(np.round(dq,3))
            if key in seen:continue
            seen.add(key)
            if not ik(r,a,dp,dq)['ok']:continue
            tried+=1
            if tried==1 and (abs(bx-x)>.34 or (sh[3][1]>.12 and abs(short(sh[1]))>.72)):
                mv(r,'orient_above_table',a,dp+[0,-.084,.035],dq,True)
                if r.opening(a)<.002:break
            if mv(r,'transport',a,dp,dq,True):
                if r.opening(a)>.002:at=cc.copy()
                r.gripper(a,1);opened=True;mv(r,'clear_basket',a,dp+[0,0,.036],dq);break
            if tried>=7:break
        if not opened and abs(x-bx)>.19 and r.opening(a)>.002:stage=transfer(r,a,sh,q,b,items,table);opened=stage is not None
    if not opened:
        r.gripper(a,1);mv(r,'clear_source',a,hi,q)
    r.retreat_home(a);return True,at,stage

def policy(robot,memory):
    bins=[];models={};mapping={};cache=[];hist=[];drops=defaultdict(list);scans=0
    for turn in range(72):
        if robot.remaining_steps()<38:break
        ob=robot.observe_3d(reobserve=bool(turn));table=float(ob.get('z_table',.765));table=table if .735<table<.795 else .765;update_bins(ob['instances'],bins);live=detections(ob);learn_live(live,models,mapping,cache,table)
        cache=[o for o in cache if all(dist(o,v)>.041 for v in live)]
        if not bins:continue
        if scans<2:
            for o in live:
                if not any(inside(xy(o),b) for b in bins):cache.append(o)
            survey(robot,scans,bins,table,models,mapping,cache);scans+=1;continue
        label(cache,models,table,bins);items=live+cache;assign(items,bins,mapping);choices=[]
        for o in items:
            c=o['category'];p=xy(o)
            if c not in mapping:continue
            j=mapping[c];b=bins[j]
            if inside(p,b):continue
            past=[t for t,k,s in hist if k==c and np.linalg.norm(s-p)<.044];n=len(past)
            if n>=6:continue
            dx=p-b[0];score=dx@dx+.20*(p[0]*b[0][0]<-.012)+.29*n+.07*bool(past and past[-1]==turn-1)+.026*bool(o.get('wrist'))
            choices.append((score,o,j,n))
        if not choices or min(t[3] for t in choices)>=3 and scans<4 and robot.remaining_steps()>190:
            if scans<8 and robot.remaining_steps()>56:survey(robot,scans,bins,table,models,mapping,cache);scans+=1;continue
            if not choices:break
        _,o,j,n=min(choices,key=lambda t:t[0]);c=o['category'];hist.append((turn,c,xy(o).copy()));b=bins[j];occ=drops[j][-4:]+[xy(v) for v in items if inside(xy(v),b)];moved,at,stage=sort_one(robot,o,b,bins,n,items,table,occ)
        if at is not None:drops[j].append(at)
        if at is not None or stage is not None or moved and n>=1:cache=[v for v in cache if dist(o,v)>.042]
        if stage is not None:
            shift=stage-xy(o);v=dict(o);v['p']=(np.asarray(o['p'])+np.r_[shift,0]).tolist();v['cloud']=pts(o)+np.r_[shift,0];v['wrist']=True;cache.append(v)
    for a in ARMS:
        if robot.remaining_steps()<8:break
        if robot.opening(a)<.83:robot.gripper(a,1)
        s=robot.observe_3d()['state']
        if np.max(abs(np.asarray(s[a+'_arm_joint_state'])-s['initial'][a]))>.08:robot.retreat_home(a)
    return 'program_complete'
