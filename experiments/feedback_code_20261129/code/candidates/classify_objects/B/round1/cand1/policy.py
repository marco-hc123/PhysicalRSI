import math
import numpy as np
from itertools import permutations


def unit(x):
    x=np.asarray(x,dtype=float)
    return x/max(np.linalg.norm(x),1.e-12)


def mul(a,b):
    w,x,y,z=a; v,i,j,k=b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j+y*v+z*i-x*k,w*k+z*v+x*j-y*i])


def axis(i,a):
    q=np.zeros(4); q[0]=math.cos(a/2); q[i]=math.sin(a/2)
    return q


def wrap(a):
    return (a+math.pi)%(2*math.pi)-math.pi


def ori(arm,yaw=0.,tilt=0.,side=0.):
    q=unit([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    q=mul(axis(2,side),mul(axis(1,tilt),mul(axis(3,yaw),q)))
    return unit(q if q[0]>=0 else -q).tolist()


def columns(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]),np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])


def wrist(p,q):
    return np.asarray(p)-.145*columns(q)[0]


def pts(obj):
    a=np.asarray(obj.get('cloud',[]),dtype=float)
    if a.ndim!=2 or a.shape[1]<3:return np.zeros((0,3))
    a=a[:,:3];return a[np.isfinite(a).all(axis=1)]


def basket(obj,table):
    p=np.asarray(obj['p'],dtype=float); c=pts(obj)
    xy=p[:2].copy()
    if len(p)>=7:
        e,_=columns(unit(p[3:7]));e=unit(e[:2])
    else:e=np.array([1.,0.])
    if np.linalg.norm(e)<.5:e=np.array([1.,0.])
    f=np.array([-e[1],e[0]]);axes=np.array([e,f])
    d=np.asarray(obj.get('d',[]),dtype=float).reshape(-1)
    if len(d)>=2 and np.all(d[:2]>.085) and np.all(d[:2]<.40): half=d[:2]*.5
    elif len(c)>20:half=(np.percentile(c[:,:2]@axes.T,98,axis=0)-np.percentile(c[:,:2]@axes.T,2,axis=0))*.5
    else:half=np.array([.125,.08])
    half=np.clip(half,.052,.15)
    if half[0]<half[1]:axes=axes[[1,0]];half=half[::-1]
    rim=float(np.clip(np.percentile(c[:,2],97),table+.045,table+.10)) if len(c) else table+.075
    return {'xy':xy,'axes':axes,'half':half,'rim':rim}


def inside(x,b):
    return bool(np.all(np.abs(b['axes']@(x-b['xy']))<b['half']-.010))


def gather(robot,tracks,bins,scan,refresh):
    obs=robot.observe_3d(reobserve=refresh)
    table=float(obs.get('z_table',.765))
    if not .72<table<.80:table=.765
    scene=obs['instances']
    for o in scene:
        if o['category']!='basket':continue
        b=basket(o,table)
        ds=[np.linalg.norm(t['xy']-b['xy']) for t in bins]
        if ds and min(ds)<.065:bins[int(np.argmin(ds))]=b
        elif len(bins)<3:bins.append(b)
    used=set()
    for o in scene:
        cat=o['category']
        if cat=='basket':continue
        c=pts(o)
        if len(c)<5:continue
        xy=np.percentile(c[:,:2],[3,97],axis=0).mean(0)
        candidates=[(np.linalg.norm(t['xy']-xy),i) for i,t in enumerate(tracks) if t['cat']==cat and i not in used]
        if candidates and min(candidates)[0]<.052:
            i=min(candidates)[1];t=tracks[i]
        else:
            i=len(tracks);t={'cat':cat,'fails':0,'wait':0};tracks.append(t)
        used.add(i);t.update(xy=xy,c=c,seen=scan)
    return table


def mapping(tracks,bins,locked,scan):
    cats=sorted({t['cat'] for t in tracks}-set(locked))
    free=[i for i in range(len(bins)) if i not in locked.values()]
    n=min(len(cats),len(free));best=None;ans=dict(locked)
    costs={}
    for c in cats:
        group=[t for t in tracks if t['cat']==c]
        for i in free:
            b=bins[i];x,y=b['xy'];cost=0.
            for t in group:
                u,v=t['xy'];w=1. if scan-t['seen']<3 else .6
                if inside(t['xy'],b):k=-2.
                else:
                    k=math.hypot(x-u,y-v)
                    if abs(x)>.14:k+=3.8*max(0.,-np.sign(x)*u-.035)
                cost+=w*(k-.80)
            costs[c,i]=cost
    for cs in permutations(cats,n):
        for ids in permutations(free,n):
            s=sum(costs[c,i] for c,i in zip(cs,ids))
            if best is None or s<best:best=s;ans=dict(locked);ans.update(zip(cs,ids))
    return ans


def geometry(c,table,retry):
    xy=c[:,:2];m=xy.mean(0);cov=(xy-m).T@(xy-m)/max(1,len(xy))
    v,M=np.linalg.eigh(cov);uv=(xy-m)@M
    lo,hi=np.percentile(uv,[3,97],axis=0);mid=(lo+hi)/2
    long=max(.004,hi[1]-lo[1]);width=max(.004,hi[0]-lo[0]);a=mid[1]
    if retry:
        a+=(-1 if retry%2 else 1)*min(.015,long*.12)
    near=np.abs(uv[:,1]-a)<min(.020,max(.008,long*.16))
    if near.sum()<4:near=np.abs(uv[:,1]-a)<=np.partition(np.abs(uv[:,1]-a),min(7,len(uv)-1))[min(7,len(uv)-1)]
    small=np.percentile(uv[near,0],[12,88]).mean();center=m+M@np.array([small,a])
    ds=np.linalg.norm(xy-center,axis=1);local=c[ds<=max(.015,np.partition(ds,min(14,len(ds)-1))[min(14,len(ds)-1)])]
    top=float(np.percentile(local[:,2],88));h=max(0.,top-table)
    z=table+max(.010,.54*h)-(.002 if retry else 0.)
    z=float(np.clip(z,table+.008,table+.077))
    angle=math.atan2(M[1,1],M[0,1])
    return np.r_[center,z],angle,long,width


def feasible(robot,arm,p,q):
    return robot.check_ik(arm,p.tolist(),q,kinematic=True,details=True)


def pick_options(robot,arm,tcp,angle,length,width,retry):
    _,close=columns(ori(arm));baseline=math.atan2(close[1],close[0]);d=wrap(angle+math.pi/2-baseline)
    yaws=sorted([d,wrap(d+math.pi)],key=abs)
    elongated=length>1.32*width
    if elongated:yaws+= [0.]
    else:yaws=[0.]+yaws
    poses=[];default=None;s=-1. if arm=='left' else 1.
    for tilt in ([0.,.32,.57] if not retry else [.23,0.,.52]):
        for j,y in enumerate(yaws):
            q=ori(arm,y,tilt,s*.09 if tilt else 0.)
            w=wrist(tcp,q);hi=w.copy();hi[2]+=max(.064,.862-tcp[2])
            if default is None or (abs(y)<.01 and tilt==0):default=(w,hi,q,y,tilt)
            k=feasible(robot,arm,w,q)
            if not k['ok']:continue
            hk=feasible(robot,arm,hi,q)
            if not hk['ok']:
                hi[2]-=.021;hk=feasible(robot,arm,hi,q)
            if hk['ok']:
                priority=.08*float(k['joint_cost'])+.04*float(hk['joint_cost'])+tilt*.50+(1. if elongated and j==2 else 0.)
                poses.append((priority,(w,hi,q,y,tilt)))
        if len(poses)>=2:break
    return [v for _,v in sorted(poses,key=lambda p:p[0])]+([default] if default is not None else [])


def drops(arm,b,tcp,angle,length,width,yaw,others,table):
    axes=b['axes'];s=-1. if arm=='left' else 1.;central=abs(b['xy'][0])<.14
    heading=math.atan2(axes[0,1],axes[0,0]);da=wrap(heading-angle);da=min([da,wrap(da+math.pi)],key=abs)
    angles=[wrap(yaw+da),yaw,0.] if length>1.45*width else [yaw,0.,wrap(yaw+da)]
    poses=[];keys=set()
    for ai,y in enumerate(angles):
        ang=angle+wrap(y-yaw)-heading
        ext=.5*np.array([abs(math.cos(ang))*length+abs(math.sin(ang))*width,abs(math.sin(ang))*length+abs(math.cos(ang))*width])
        room=np.maximum(.0,b['half']-.013-ext)
        u=axes@np.array([s,-.18]);spots=[]
        for frac in ([.77,.18,-.50] if central else [.30,-.48,.70]):
            off=np.sign(u)*room*np.array([frac,.25]);xy=b['xy']+off@axes
            dist=min([np.linalg.norm(xy-o) for o in others]+[.10])
            spots.append((max(0.,.080-dist)*8.+abs(xy[0]-(b['xy'][0]+s*(.06 if central else .0))),xy))
        spots.sort(key=lambda a:a[0])
        incl=[(.57,.23),(.76,.29),(.37,.12),(.0,.0)] if central else [(.30,.05),(.0,.0),(.56,.12)]
        for j,(_,xy) in enumerate(spots):
            for k,(tilt,side) in enumerate(incl):
                q=ori(arm,y,tilt,s*side)
                z=b['rim']+max(.018,min(.052,tcp[2]-table+.011));w=wrist(np.r_[xy,z],q)
                key=tuple(np.round(w,3))+tuple(np.round(q,3))
                if key in keys:continue
                keys.add(key);poses.append((ai*.74+j*.40+k*.29,(w,q,xy)))
    poses.sort(key=lambda p:p[0]);out=[p[1] for p in poses]
    bx,by=b['xy'];q=ori(arm);w=np.array([bx+s*.065,by-.055,.99] if central else [bx-.015,by-.015,1.00]);out.append((w,q,(w+.145*columns(q)[0])[:2]))
    return out


def try_transfer(robot,t,b,others,table,stages):
    tcp,angle,length,width=geometry(t['c'],table,t['fails']);bx=b['xy'][0];x=tcp[0]
    pref=('left' if bx<0 else 'right') if abs(bx)>.14 else ('left' if x<0 else 'right')
    arms=[pref,'right' if pref=='left' else 'left'];backup=[];chosen=None;drop=None
    for arm in arms:
        options=pick_options(robot,arm,tcp,angle,length,width,t['fails'])
        for oi,(w,hi,q,y,tilt) in enumerate(options):
            ds=drops(arm,b,tcp,angle,length,width,y,others,table)
            cand=(arm,w,hi,q,y,ds)
            if oi==len(options)-1:
                backup.append(cand);break
            good=next((v for v in ds[:8]+ds[-1:] if feasible(robot,arm,v[0],v[1])['ok']),None)
            if good is None:backup.append(cand);continue
            if robot.move('approach',arm,hi.tolist(),q):chosen=cand;drop=good;break
        if chosen is not None:break
    if chosen is None:
        for cand in backup:
            arm,w,hi,q,y,ds=cand
            if robot.move('approach',arm,hi.tolist(),q):chosen=cand;break
    if chosen is None:return None,False
    arm,w,hi,q,y,ds=chosen
    if robot.opening(arm)<.88:robot.gripper(arm,1)
    carried=False;released=None;staged=False
    if robot.move('contact',arm,w.tolist(),q):
        robot.preclose_servo(arm,w.tolist(),q,max_steps=7);robot.steady_close(arm)
        up=hi.copy();up[2]=max(up[2],w[2]+.861-tcp[2])
        if robot.opening(arm)>.008 and robot.move('lift',arm,up.tolist(),q):
            carried=robot.opening(arm)>.010
        if carried:
            seq=([drop] if drop is not None else [])+ds;tried=set();calls=0
            for dw,dq,center in seq:
                key=tuple(np.round(dw,4))+tuple(np.round(dq,4))
                if key in tried:continue
                tried.add(key)
                if not feasible(robot,arm,dw,dq)['ok'] and dw is not ds[-1][0]:continue
                calls+=1
                if robot.move('transport',arm,dw.tolist(),dq):
                    had=robot.opening(arm)>.009;robot.gripper(arm,1)
                    if had:released=np.asarray(center).copy()
                    carried=False;break
                if calls>=9:break
        if carried and abs(bx)>.14 and abs(x-bx)>.25 and stages<2:
            # Regrasp with the destination-side arm on a later iteration.
            for sy in [-.19,-.23,-.15]:
                xy=np.array([.025*np.sign(bx),sy]);z=max(table+.046,tcp[2]+.018)
                if any(np.linalg.norm(xy-a)<max(.065,length*.5+.035) for a in t['obstacles']):continue
                dq=ori(arm);dw=wrist(np.r_[xy,z],dq)
                if robot.move('transport',arm,dw.tolist(),dq):
                    had=robot.opening(arm)>.009;robot.gripper(arm,1);carried=False
                    if had:released=xy;staged=True
                    break
    if robot.opening(arm)<.82:
        if not carried or robot.move('recover_above_source',arm,hi.tolist(),q):robot.gripper(arm,1)
        else:
            # Rejected routes leave the arm at its last accepted lift.
            robot.gripper(arm,1)
    robot.retreat_home(arm)
    return released,staged


def policy(robot,memory):
    tracks=[];bins=[];locked={};history=[];empty=0;stages=0
    for scan in range(36):
        if robot.remaining_steps()<50:break
        table=gather(robot,tracks,bins,scan,scan==0 or empty>0 or scan%3==0)
        plan=mapping(tracks,bins,locked,scan);choices=[]
        for t in tracks:
            if t['cat'] not in plan or t['c'] is None or t['wait']>scan or scan-t['seen']>2:continue
            b=bins[plan[t['cat']]];xy=t['xy'];cat=t['cat']
            if inside(xy,b):continue
            prev=sum(1 for c,p in history if cat==c and np.linalg.norm(p-xy)<.032)
            if prev>=4:continue
            score=.32*prev+.22*(scan-t['seen'])+.10*t['fails']+.26*np.linalg.norm(b['xy']-xy)+.75*max(0.,xy[1]+.14)
            choices.append((score,t,b))
        if not choices:
            empty+=1
            if empty>=4:break
            continue
        empty=0;_,t,b=min(choices,key=lambda a:a[0]);cat=t['cat'];old=t['xy'].copy();history.append((cat,old))
        others=[a['xy'] for a in tracks if a is not t and inside(a['xy'],b)]
        t['obstacles']=[a['xy'] for a in tracks if a is not t and (scan-a['seen']<=3 or a['c'] is None)]
        dest,staged=try_transfer(robot,t,b,others,table,stages)
        if dest is not None:
            if staged:stages+=1
            else:locked[cat]=plan[cat]
            t.update(xy=dest,c=None,fails=0,wait=0)
        else:
            t['fails']+=1;t['wait']=scan+2
    return 'program_complete'
