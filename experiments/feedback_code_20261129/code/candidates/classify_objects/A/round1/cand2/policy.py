import math
import itertools
import numpy as np
from collections import defaultdict

ARMS = ('left', 'right')
Q = {'left': np.array([.613,-.3593,.6163,.3392]), 'right': np.array([.3814,-.6197,.3785,.572])}
Q = {a:q/np.linalg.norm(q) for a,q in Q.items()}

def norm(v):
    return float(np.linalg.norm(v))

def cloud_of(obj):
    c = np.asarray(obj.get('cloud', []),dtype=float)
    if not c.size or c.size % 3: return np.empty((0,3))
    c = c.reshape(-1,3)
    return c[np.isfinite(c).all(axis=1)]

def unpack(obs):
    items, bins = [], []
    for o in obs['instances']:
        p = np.asarray(o.get('p',[]),dtype=float).ravel()
        if len(p)<3 or not np.isfinite(p[:3]).all(): continue
        cat = o['category']
        if cat != 'basket':
            items.append(dict(cat=cat,xy=p[:2].copy(),p=p,raw=o))
            continue
        yaw = 0.
        if len(p)>=7 and norm(p[3:7])>1e-6:
            w,x,y,z = p[3:7]/norm(p[3:7])
            yaw = math.atan2(2*(w*z+x*y),1-2*(y*y+z*z))
        cs,sn = math.cos(yaw), math.sin(yaw)
        R = np.array([[cs,-sn],[sn,cs]])
        c = cloud_of(o)
        d = np.asarray(o.get('d',[]),dtype=float).ravel()
        if len(d)>=2 and np.all(np.isfinite(d[:2])) and min(d[:2])>.045:
            h = d[:2]/2
        elif len(c)>=6:
            l = (c[:,:2]-p[:2])@R
            h = .5*(np.percentile(l,99,axis=0)-np.percentile(l,1,axis=0))
        else: h=np.array([.095,.085])
        top = float(np.percentile(c[:,2],94)) if len(c) else float(obs['z_table'])+.065
        bins.append(dict(xy=p[:2].copy(),R=R,h=np.clip(h,.035,.27),top=top))
    return items,bins

def update_bins(refs,seen):
    pairs=sorted((norm(b['xy']-r['xy']),i,j) for i,r in enumerate(refs) for j,b in enumerate(seen))
    used=set();done=set()
    for d,i,j in pairs:
        if d>.12: break
        if i in used or j in done: continue
        refs[i]=seen[j];used.add(i);done.add(j)
    for j,b in enumerate(seen):
        if j not in done and len(refs)<3: refs.append(b)

def inside(xy,b):
    return bool(np.all(np.abs((xy-b['xy'])@b['R'])<np.maximum(.02,b['h']-.011)))

def mapping(items,bins,assigned):
    groups=defaultdict(list)
    for o in items:
        if o['cat'] not in assigned: groups[o['cat']].append(o['xy'])
    available=[i for i in range(len(bins)) if i not in assigned.values()]
    cats=sorted(groups,key=lambda c:(-sum(any(inside(x,bins[i]) for i in available) for x in groups[c]),-len(groups[c]),c))[:len(available)]
    if not cats:return
    def cost(c,i):
        b=bins[i];v=0.
        for x in groups[c]:
            if inside(x,b):v-=2.
            else:
                v+=norm(x-b['xy'])
                if x[0]*b['xy'][0]<0:v+=1.8*min(abs(x[0]),abs(b['xy'][0]))
        return v
    pairs={(c,i):cost(c,i) for c in cats for i in available}
    best=min(itertools.permutations(available,len(cats)),key=lambda ids:sum(pairs[c,i] for c,i in zip(cats,ids)))
    assigned.update(zip(cats,best))

def geometry(o,tab,tries):
    c=cloud_of(o['raw'])
    fg=c[(c[:,2]>tab+.002)&(c[:,2]<tab+.29)]
    if len(fg)>=12:c=fg
    if len(c)<4:
        return o['xy'].copy(),float(np.clip(o['p'][2],tab+.012,tab+.075)),np.array([1.,0.]),1.,.022
    xy=c[:,:2]; origin=np.median(xy,axis=0)
    lo,hi=np.percentile(xy,[1,99],axis=0);keep=np.all((xy>=lo-.002)&(xy<=hi+.002),axis=1)
    clean=xy[keep] if keep.sum()>=6 else xy
    _,V=np.linalg.eigh(np.cov((clean-origin).T))
    uv=(xy-origin)@V
    low,high=np.percentile(uv,[3,97],axis=0); width,length=np.maximum(high-low,.002)
    mid=.5*(low+high)
    if tries>=2: mid[1]+=(.10 if tries%2==0 else -.10)*length
    strip=uv[np.abs(uv[:,1]-mid[1])<max(.011,.14*length),0]
    if len(strip)>=6:mid[0]=np.mean(np.percentile(strip,[6,94]))
    center=origin+V@mid
    if tries==1:center=.7*center+.3*np.mean(np.percentile(xy,[3,97],axis=0),axis=0)
    r=np.linalg.norm(xy-center,axis=1)
    local=c[r<=.016,2]
    if len(local)<10:local=c[r<=.027,2]
    top=float(np.percentile(local if len(local)>=4 else c[:,2],90))
    height=max(.012,top-tab)
    z=tab+np.clip(.51*height-(.004 if tries%2 else 0.),.011,min(.085,max(.012,height-.005)))
    return center,float(z),V[:,0],float(length/width),float(np.clip(.5*max(width,length),.012,.067))

def yawed(q,t):
    c,s=math.cos(t/2),math.sin(t/2);w,x,y,z=q
    return np.array([c*w-s*z,c*x-s*y,c*y+s*x,c*z+s*w])

def offset(q):
    w,x,y,z=q
    return .145*np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)])

def rotations(a,minor,ratio,n):
    q=Q[a];w,x,y,z=q
    theta=math.atan2(minor[1],minor[0])-math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))
    theta=(theta+math.pi/2)%math.pi-math.pi/2
    if ratio>1.33:
        opt=[(yawed(q,theta),0.),(yawed(q,theta+math.pi),.02)]
        if abs(theta)>.16:opt.append((q,.12 if ratio<1.8 else .55))
    else:
        opt=[(q,0.),(yawed(q,math.pi/2 if n%2 else -math.pi/2),.10 if not n else -.025)]
    return opt

def arm_cost(a,x,b,where,last):
    sign=-1 if a=='left' else 1
    start=where.get(a)
    if start is None:start=np.array([.30*sign,-.38])
    return (.62*norm(start-x)+2.1*max(0.,-sign*x[0]-.035)+2.3*max(0.,-sign*b['xy'][0]-.045)
            +(.115 if last is not None and last!=a else 0.))

def release_sites(a,b,tab,z,rad,occupied):
    sign=-1 if a=='left' else 1
    room=np.maximum(.0,b['h']-.014-rad)
    pts=[]
    for u,v in [(0,0),(-.78,-.75),(.78,-.75),(-.78,.75),(.78,.75),(0,-.80),(-.85,0),(.85,0),(0,.80)]:
        pt=b['xy']+b['R']@(room*np.array([u,v]))
        if any(norm(pt-p)<.003 for _,p in pts):continue
        clear=min([norm(pt-p) for p in occupied]+[.2])
        reach=norm(pt-np.array([sign*.32,-.48]))
        score=.37*reach+3.*max(0.,.025+rad-clear)+.035*(abs(u)+abs(v))*rad
        pts.append((score,pt))
    lip=np.clip(b['top'],tab+.035,tab+.145)
    tcpz=float(np.clip(lip+(z-tab)+.016,tab+.092,tab+.218))
    return [np.r_[pt,tcpz] for _,pt in sorted(pts,key=lambda s:s[0])]

def kin(robot,a,p,q):
    return robot.check_ik(a,p.tolist(),q.tolist(),kinematic=True,details=True)

def plan(robot,a,g,b,tab,tries,occ):
    center,z,minor,ratio,rad=g; tcp=np.r_[center,z]
    options=[]
    for q,penalty in rotations(a,minor,ratio,tries):
        w=tcp-offset(q); high=w.copy();high[2]=max(tab+.250,w[2]+.064)
        k=kin(robot,a,w,q)
        if not k['ok'] or not kin(robot,a,high,q)['ok']:continue
        options.append((penalty+.045*float(k['joint_cost']),w,high,q))
    sites=release_sites(a,b,tab,z,rad,occ)
    for _,w,high,q in sorted(options,key=lambda s:s[0]):
        dest=[]
        for dp in sites:
            angles=[q] if abs(np.dot(q,Q[a]))>.999 else [q,Q[a]]
            for dq in angles:
                d=dp-offset(dq)
                if kin(robot,a,d,dq)['ok']:
                    dest.append((d,dq,dp[:2]));break
            if len(dest)>=3:break
        if dest and robot.check_ik(a,high.tolist(),q.tolist()):return w,high,q,dest
    return None

def move(robot,label,a,p,q):
    return robot.move(label,a,p.tolist(),q.tolist())

def policy(robot,memory):
    obs=robot.observe_3d(); bins=[]; assigned={}; history=[]; land=defaultdict(list)
    where={a:None for a in ARMS}; last=None; open_cmd={a:False for a in ARMS}
    dirty=set(); verified_idle=False
    def park(a):
        if a in dirty and robot.retreat_home(a):
            dirty.discard(a);where[a]=None
    def openg(a,force=False):
        if force or (not open_cmd[a] and robot.opening(a)<.86):robot.gripper(a,1)
        open_cmd[a]=True
    for turn in range(36):
        if robot.remaining_steps()<18:break
        if turn:obs=robot.observe_3d(reobserve=True)
        tab=float(obs['z_table']);items,seen=unpack(obs);update_bins(bins,seen);mapping(items,bins,assigned)
        choices=[]
        for o in items:
            cat=o['cat'];x=o['xy']
            if cat not in assigned:continue
            bi=assigned[cat];b=bins[bi]
            if inside(x,b):continue
            past=[r for r in history if r[0]==cat and norm(x-r[1])<.039]
            n=len(past)
            if n>=4:continue
            arms=sorted(ARMS,key=lambda a:arm_cost(a,x,b,where,last)+(.48 if n and past[-1][2]==a and past[-1][3]=='route' else 0.))
            near=min([norm(x-j['xy']) for j in items if j is not o]+[.4])
            pri=arm_cost(arms[0],x,b,where,last)+.82*norm(x-b['xy'])+.64*n+1.5*max(.0,.075-near)
            choices.append((pri,o,b,bi,n,arms))
        chosen=None
        for _,o,b,bi,n,arms in sorted(choices,key=lambda s:s[0]):
            occ=[j['xy'] for j in items if j is not o and inside(j['xy'],b)]+land[bi]
            g=geometry(o,tab,n)
            for a in arms:
                p=plan(robot,a,g,b,tab,n,occ)
                if p is not None:
                    chosen=o,bi,a,p;break
            if chosen is not None:break
        if chosen is None:
            if verified_idle:break
            for a in list(ARMS):park(a)
            last=None;verified_idle=True;continue
        verified_idle=False;o,bi,a,p=chosen;w,high,q,dests=p
        if last is not None and last!=a and where[last] is not None:
            x=where[last];sg=-1 if last=='left' else 1
            if min(norm(x-o['xy']),norm(x-dests[0][2]))<.22 or x[0]*sg<.035:park(last)
        last=a;dirty.add(a);rec=[o['cat'],o['xy'].copy(),a,'route'];history.append(rec)
        if not move(robot,'approach',a,high,q):
            park(a);continue
        where[a]=high[:2].copy();openg(a)
        if not move(robot,'contact',a,w,q):
            park(a);continue
        robot.preclose_servo(a,w.tolist(),q.tolist(),max_steps=5)
        robot.steady_close(a);open_cmd[a]=False;rec[3]='grasp'
        if not move(robot,'lift',a,high,q):
            up=w.copy();up[2]+=.035
            if not move(robot,'lift',a,up,q) or not move(robot,'lift',a,high,q):
                openg(a,True);park(a);continue
        if robot.opening(a)<.009:
            openg(a,True);continue
        released=False
        for d,dq,pt in dests:
            if move(robot,'transport',a,d,dq):
                openg(a,True);land[bi].append(pt.copy());where[a]=d[:2].copy()
                rec[3]='release';released=True;break
        if not released:
            rec[3]='route'
            if move(robot,'recover_above_source',a,high,q):
                openg(a,True);park(a)
            else:
                park(a);openg(a,True)
    for a in ARMS:
        if a in dirty and robot.remaining_steps()>0:
            if not open_cmd[a]:openg(a)
            park(a)
    return 'program_complete'
