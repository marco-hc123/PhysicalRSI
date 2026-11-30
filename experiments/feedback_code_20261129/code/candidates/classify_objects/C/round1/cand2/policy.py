import math
import numpy as np
from itertools import permutations
from collections import defaultdict

ARMS = ('left', 'right')

def unit(a):
    a = np.asarray(a, dtype=float)
    return a / max(float(np.linalg.norm(a)), 1e-12)

def mat(q):
    w,x,y,z = unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])

def quat(m):
    t = np.trace(m)
    if t > 0:
        s = math.sqrt(1+t)*2
        q = [s/4,(m[2,1]-m[1,2])/s,(m[0,2]-m[2,0])/s,(m[1,0]-m[0,1])/s]
    else:
        i = int(np.argmax(np.diag(m))); j=(i+1)%3; k=(i+2)%3
        s=2*math.sqrt(max(1e-12,1+m[i,i]-m[j,j]-m[k,k]))
        q=[0.,0.,0.,0.]; q[0]=(m[k,j]-m[j,k])/s; q[i+1]=s/4
        q[j+1]=(m[i,j]+m[j,i])/s; q[k+1]=(m[i,k]+m[k,i])/s
    q=unit(q)
    return (q if q[0]>=0 else -q).tolist()

def yaw(r,a):
    c,s=math.cos(a),math.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])@r

def tilt(r,xy,degrees):
    dx,dy=unit(xy); u=np.array([dy,-dx,0.]); a=math.radians(degrees)
    k=np.array([[0.,0.,u[1]],[0.,0.,-u[0]],[-u[1],u[0],0.]])
    return (np.eye(3)+math.sin(a)*k+(1-math.cos(a))*(k@k))@r

def neutral(arm):
    return mat([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])

def sign(arm):
    return 1 if arm=='left' else -1

def wrist(tcp,r):
    return np.asarray(tcp)-.145*r[:,0]

def xy(o):
    return np.array(o['p'][:2],dtype=float)

def norm(a):
    return float(np.linalg.norm(a))

def bin_model(o):
    c=np.asarray(o.get('cloud',[]),dtype=float); p=xy(o)
    if len(c)>100:
        v=c[:,:2]-np.median(c[:,:2],axis=0)
        _,e=np.linalg.eigh(v.T@v); axes=e[:,::-1]
        u=c[:,:2]@axes; lo,hi=np.percentile(u,[2,98],axis=0)
        ctr=axes@((lo+hi)/2)
        if norm(ctr-p)<.045: p=.75*ctr+.25*p
        radii=np.clip((hi-lo)/2,[.065,.045],[.17,.115])
    else:
        axes=np.eye(2); radii=np.array([.12,.077])
    return (p,axes,radii)

def inside(pos,b):
    return bool(np.all(np.abs((pos-b[0])@b[1]) < b[2]-.010))

def update_bins(bins,obs):
    for o in sorted((o for o in obs if o['category']=='basket'),key=lambda o:float(o['p'][0])):
        b=bin_model(o)
        ds=[norm(b[0]-k[0]) for k in bins]
        if not ds or min(ds)>.10:
            bins.append(b)
        else:
            i=int(np.argmin(ds)); old=bins[i]
            bins[i]=(.85*old[0]+.15*b[0],old[1],old[2])

def assign(tracks,bins,locked):
    groups=defaultdict(list)
    for t in tracks: groups[t['o']['category']].append(t['pos'])
    free=[i for i in range(len(bins)) if i not in locked.values()]
    cats=sorted((c for c in groups if c not in locked),key=lambda c:(-len(groups[c]),str(c)))[:len(free)]
    def cost(p,i):
        if inside(p,bins[i]):return -2.
        x=bins[i][0][0]; cross=p[0]*x<0 and abs(x)>.13
        return norm(p-bins[i][0]) + (.30+1.3*abs(p[0]) if cross and abs(p[0])>.13 else 0.)
    order=min(permutations(free,len(cats)),key=lambda inds:sum(sum(cost(p,i) for p in groups[c]) for c,i in zip(cats,inds)))
    a=dict(locked); a.update(zip(cats,order)); return a

def shape(o,table,retry):
    c=np.asarray(o.get('cloud',[]),dtype=float)
    if len(c)<5:return None
    c=c[np.all(np.isfinite(c),axis=1)]
    c=c[(c[:,2]>table-.018)&(c[:,2]<table+.22)]
    if len(c)<5:return None
    x=c[:,:2]; center=np.median(x,axis=0); d=x-center
    clip=np.percentile(abs(d),98,axis=0)+.004; keep=np.all(abs(d)<=clip,axis=1)
    c=c[keep]; x=c[:,:2]; mu=x.mean(axis=0); d=x-mu
    vals,vec=np.linalg.eigh(d.T@d/max(1,len(d))); major=vec[:,1]; minor=vec[:,0]
    uv=d@vec; lo,hi=np.percentile(uv,[3,97],axis=0); mid=(lo+hi)/2
    m=mid[1]; band=abs(uv[:,1]-m)<.016
    if np.sum(band)>=5: mid[0]=np.median(uv[band,0])
    pos=mu+vec@mid
    local=c[np.linalg.norm(x-pos,axis=1)<.019]
    if len(local)<8: local=c[np.linalg.norm(x-pos,axis=1)<.033]
    if len(local)<5: local=c
    top=float(np.percentile(local[:,2],88)); h=max(0.,top-table)
    z=table+(.51*h if h<.025 else .55*h)
    z=float(np.clip(z,table+(.011 if h<.025 else .016),table+.080))
    if retry: z=max(table+.009,z-.0025)
    return np.r_[pos,z],major,minor,float(vals[1]/max(vals[0],1e-8)),float(hi[1]-lo[1])

def grip_options(robot,arm,geom,retry):
    tcp,major,minor,ratio,length=geom; base=neutral(arm)
    v=math.atan2(minor[1],minor[0])-math.atan2(base[1,1],base[0,1]); angles=[0.]
    if ratio>1.32: angles=[v,v+math.pi,0.]
    pointing=[sign(arm)*(.55 if abs(tcp[0])<.18 else .20),1.]
    configs=[]
    for pitch in (0,24,41):
        for a in angles:
            r=tilt(yaw(base,a),pointing,pitch); w=wrist(tcp,r); q=quat(r)
            k=robot.check_ik(arm,w.tolist(),q,details=True,kinematic=True)
            miss=1-abs(float(np.dot(unit(r[:2,1]),minor)))
            rank=(.8*miss if ratio>1.32 else 0.)+pitch*.006+(.7 if not k['ok'] else 0.)+.012*min(float(k.get('joint_cost',8.)),20.)
            configs.append((rank,r,w,q))
    return sorted(configs,key=lambda v:v[0])

def pick_plan(robot,arm,geom,retry):
    opts=grip_options(robot,arm,geom,retry)
    for _,r,w,q in opts:
        heights=(max(w[2]+.072,1.011),w[2]+.052)
        for h in heights:
            high=np.r_[w[:2],h]; pre=robot.check_ik(arm,high.tolist(),q,details=True)
            if not pre['ok']: continue
            if robot.check_ik(arm,w.tolist(),q,start=pre['end'],details=True)['ok']:
                return r,w,q,high
    return None

def release_options(arm,geom,pick_r,b,table,occupants):
    tcp,major,minor,ratio,length=geom; base=neutral(arm); center,axes,rad=b; s=sign(arm)
    side=np.array([s*(.72 if abs(center[0])<.16 else .26),1.])
    az=math.atan2(axes[1,0],axes[0,0])-math.atan2(major[1],major[0]); az=(az+math.pi/2)%math.pi-math.pi/2
    pick_yaw=math.atan2(pick_r[1,1],pick_r[0,1])-math.atan2(base[1,1],base[0,1]); same=yaw(base,pick_yaw)
    along=yaw(same,az) if ratio>1.8 and length>.075 else same
    room=max(0.,min(.046,rad[0]-.024-length*.5)); delta=0.
    if occupants and room>.004:
        delta=max((-room,0.,room),key=lambda v:min(norm(center+v*axes[:,0]-p) for p in occupants))
    aim=center+delta*axes[:,0]
    z=table+.139+min(.014,max(0.,length-.08)*.14)
    # Incline toward the bin: the link stays back, but the grasp centre clears its wall.
    specs=[(along,48,side),(base,50,side),(same,40,side),(along,61,side),(base,64,side),(along,43,[0,1]),(base,40,[0,1]),(same,22,side),(same,0,side)]
    for inset,dz in ((0.,0.),(.014,-.009),(.022,.009)):
        p=aim+np.array([-s*inset,-inset*.55])
        for r0,angle,direction in specs:
            r=tilt(r0,direction,angle); w=wrist([p[0],p[1],z+dz],r)
            yield w,quat(r)

def transport(robot,arm,geom,r,b,table,occupants):
    for w,q in release_options(arm,geom,r,b,table,occupants):
        if not robot.check_ik(arm,w.tolist(),q):continue
        if robot.move('transport',arm,w.tolist(),q,slow=True):
            robot.gripper(arm,1); return True
    return False

def recover(robot,arm,high,q):
    if robot.opening(arm)<.84:
        if robot.move('recover_above_source',arm,high.tolist(),q): robot.gripper(arm,1)
        else: return False
    return robot.retreat_home(arm)

def policy(robot,memory):
    bins=[]; locked={}; tracks=[]; tries=[]; delivered=[]; scan=False; idle=0
    for turn in range(28):
        if robot.remaining_steps()<53: break
        ob=robot.observe_3d(reobserve=scan); scan=False; obs=ob['instances']; table=float(ob.get('z_table',.765))
        update_bins(bins,obs)
        objs=sorted((o for o in obs if o['category']!='basket' and len(o.get('cloud',[]))>=5),key=lambda o:-len(o['cloud']))
        current=[]
        for o in objs:
            p=xy(o); cat=o['category']
            if any(cat==t['o']['category'] and norm(p-t['pos'])<.017 for t in current):continue
            current.append({'o':o,'pos':p,'t':turn})
        tracks=current+[t for t in tracks if turn-t['t']<=5 and not any(norm(t['pos']-k['pos'])<.034 for k in current)]
        if not bins or not tracks:
            idle+=1; scan=True
            if idle>=3:break
            continue
        assigned=assign(tracks,bins,locked); choices=[]
        for t in tracks:
            cat=t['o']['category']; p=t['pos']
            if cat not in assigned: continue
            i=assigned[cat]; b=bins[i]
            if inside(p,b):continue
            prev=[r for r in tries if r[0]==cat and norm(r[1]-p)<.031]
            if len(prev)>=3 or (prev and turn-prev[-1][2]<=1 and len(tracks)>1): continue
            g=shape(t['o'],table,len(prev));
            if g is None or inside(g[0][:2],b): continue
            val=norm(p-b[0])+.42*len(prev)+.18*(turn-t['t'])+.14*(len(t['o']['cloud'])<30)
            choices.append((val,t,g,len(prev),i))
        if not choices:
            idle+=1; scan=True
            if idle>=3:break
            continue
        idle=0; _,t,geom,retry,i=min(choices,key=lambda a:a[0]); p=t['pos']; cat=t['o']['category']; b=bins[i]; bx=b[0][0]
        tries.append((cat,p.copy(),turn)); arm0='left' if .62*p[0]+.38*bx<0 else 'right'; arms=[arm0,'right' if arm0=='left' else 'left']
        occupants=[k['pos'] for k in current if inside(k['pos'],b)]
        occupants+= [pp for ii,pp in delivered if ii==i]
        plan=None
        # Check both ends before committing to a cross-table grasp.
        for arm in arms:
            if sign(arm)*bx>.19:
                anydrop=False
                for w,qq in release_options(arm,geom,neutral(arm),b,table,occupants):
                    if robot.check_ik(arm,w.tolist(),qq,details=True,kinematic=True)['ok']:
                        anydrop=True; break
                if not anydrop:continue
            plan=pick_plan(robot,arm,geom,retry)
            if plan is not None:break
        staging=False
        if plan is None and p[0]*bx<0 and abs(bx)>.18 and abs(p[0])>.13:
            arm='left' if p[0]<0 else 'right'; plan=pick_plan(robot,arm,geom,retry); staging=plan is not None
        if plan is None:
            scan=True; continue
        r,w,q,high=plan
        if robot.opening(arm)<.86:robot.gripper(arm,1)
        if not robot.move('approach',arm,high.tolist(),q):scan=True;continue
        tracks=[k for k in tracks if norm(k['pos']-p)>.056]
        if not robot.move('contact',arm,w.tolist(),q):
            robot.retreat_home(arm); scan=True;continue
        robot.preclose_servo(arm,w.tolist(),q,max_steps=6); robot.steady_close(arm)
        lift=None
        for dz in (.132,.106,.082):
            up=w+[0,0,dz]
            if robot.check_ik(arm,up.tolist(),q) and robot.move('lift',arm,up.tolist(),q):lift=up;break
        if lift is None:
            if not recover(robot,arm,high,q):break
            continue
        if robot.opening(arm)<.011:
            robot.gripper(arm,1);robot.retreat_home(arm);scan=True;continue
        if not staging and transport(robot,arm,geom,r,b,table,occupants):
            locked[cat]=i; delivered.append((i,b[0].copy())); robot.retreat_home(arm); scan=True;continue
        # If a carry between opposite workspaces is impossible, leave the object in shared reach.
        if staging or (p[0]*bx<0 and abs(p[0])>.14 and abs(bx)>.18):
            dest=np.array([-.025*np.sign(p[0]),-.205]); candidates=[dest,dest+[0,-.055],dest+[0,.048]]
            dest=max(candidates,key=lambda pt:min([norm(pt-u['pos']) for u in current]+[1.]))
            w2=wrist([dest[0],dest[1],table+.058],r)
            if robot.check_ik(arm,w2.tolist(),q) and robot.move('transport',arm,w2.tolist(),q,slow=True):
                robot.gripper(arm,1);robot.retreat_home(arm);scan=True;continue
        if not recover(robot,arm,high,q):break
        scan=True
    return 'program_complete'
