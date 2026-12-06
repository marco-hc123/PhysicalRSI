import math
import itertools
import numpy as np

ARMS=('left','right')
BASE={'left':[.613,-.3593,.6163,.3392],'right':[.3814,-.6197,.3785,.572]}

def unit(x):
    x=np.asarray(x,dtype=float)
    return x/max(1.e-10,np.linalg.norm(x))

def mul(a,b):
    w,x,y,z=a; t,i,j,k=b
    return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])

def axis(v,t):
    return np.r_[math.cos(t/2),math.sin(t/2)*unit(v)]

def mat(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def wrap(t):return (t+math.pi)%(2*math.pi)-math.pi

def pose(arm,yaw,tilt,direction):
    q=mul(axis([0,0,1],yaw),BASE[arm]); v=unit(direction)
    q=mul(axis([v[1],-v[0],0],tilt),q)
    return (q if q[0]>=0 else -q).tolist()

def link(tcp,q):return np.asarray(tcp)-.145*mat(q)[:,0]

def side(a):return -1 if a=='left' else 1

def cloud(o):
    p=np.asarray(o.get('cloud',[]),dtype=float).reshape(-1,3)
    return p[np.all(np.isfinite(p),axis=1)]

def xy(o):return np.asarray(o['p'][:2],dtype=float)

def basket_info(o):
    c=cloud(o); ctr=xy(o); q=o['p'][3:7]; m=mat(q)[:2,:2] if len(q)==4 else np.eye(2)
    if len(c)>30:
        uv=(c[:,:2]-ctr)@m; lo,hi=np.percentile(uv,[1,99],axis=0)
        dims=hi-lo; ctr=ctr+m@((hi+lo)/2); rim=np.percentile(c[:,2],97)
    else:
        dims=np.array(o.get('d',[.25,.16])[:2]);rim=.84
    dims=np.clip(dims,.13,.30)
    return {'xy':ctr,'m':m,'d':dims,'rim':float(np.clip(rim,.82,.875))}

def inside(o,b):return bool(np.all(abs((xy(o)-b['xy'])@b['m'])<.5*b['d']-.009))

def register(obs,bins):
    for o in obs:
        if o['category']!='basket':continue
        b=basket_info(o)
        if not bins or min(np.linalg.norm(b['xy']-x['xy']) for x in bins)>.09:bins.append(b)
        else:
            j=min(range(len(bins)),key=lambda i:np.linalg.norm(bins[i]['xy']-b['xy']))
            if np.linalg.norm(b['xy']-bins[j]['xy'])>.017:bins[j]=b

def assign(items,bins,assigned):
    free=[i for i in range(len(bins)) if i not in assigned.values()]; cats=sorted(set(o['category'] for o in items)-set(assigned),key=lambda c:(-sum(o['category']==c for o in items),c))[:len(free)]
    if not cats:return
    def cost(cat,b):
        val=0
        for o in items:
            if inside(o,b):val+=(-2 if o['category']==cat else 2)
            if o['category']!=cat:continue
            dx,dy=xy(o)-b['xy']; val+=.6*dx*dx+.15*dy*dy+1.7*max(0.,abs(dx)-.245)**2
        return val
    idx=min(itertools.permutations(free,len(cats)),key=lambda t:sum(cost(c,bins[i]) for c,i in zip(cats,t)))
    assigned.update(zip(cats,idx))

def shape(o,n,table):
    c=cloud(o); p=c[:,:2]; mu=p.mean(0); v,e=np.linalg.eigh((p-mu).T@(p-mu)/len(p)); a=e[:,1]; b=e[:,0]; uv=(p-mu)@e
    lo,hi=np.percentile(uv,[2,98],axis=0); span=hi-lo; ratio=v[1]/max(1.e-8,v[0]); mid=(lo+hi)/2
    mid[1]+=(0.,-.095,.105,0.)[min(n,3)]*span[1]
    band=uv[np.abs(uv[:,1]-mid[1])<max(.011,.12*span[1])]
    if len(band)>=6:mid[0]=np.mean(np.percentile(band[:,0],[8,92]))
    center=mu+e@mid; ds=np.linalg.norm(p-center,axis=1); local=c[ds<.018]
    if len(local)<8:local=c[np.argsort(ds)[:max(8,len(p)//7)]]
    top=float(np.percentile(local[:,2],90)); floor=min(.768,max(.753,table)); h=max(.004,top-floor)
    z=float(np.clip(floor+.48*h-.003*min(n,2),.774 if n==0 else .771,.839)); z=min(z,max(.771,top-.002))
    return np.r_[center,z],b,a,ratio,span[1],np.r_[mu+e@((lo+hi)*.5)-center,0.]

def ik(robot,arm,p,q):return robot.check_ik(arm,p.tolist(),q,details=True,kinematic=True)

def move(robot,stage,arm,p,q,slow=False):return robot.move(stage,arm,np.asarray(p,dtype=float).tolist(),q,slow=slow)

def grasp_options(robot,arm,tcp,minor,ratio,n,near):
    g=mat(BASE[arm])[:,1]; delta=wrap(math.atan2(minor[1],minor[0])-math.atan2(g[1],g[0])); d=sorted([delta,wrap(delta+math.pi)],key=abs); direction=unit([np.clip((tcp[0]-.27*side(arm))*2,-.65,.65),1.])
    if ratio<1.32:d=[0.,d[0]]
    if n%3==1:d=list(reversed(d))
    lean=.32 if near or n else 0.; tilts=[lean,0.] if lean else [0.,.25]; vals=[];seen=set()
    for y,pen in [(a,0.) for a in d]+[(wrap(d[0]+.32),.35),(wrap(d[0]-.32),.35),(0.,.55)]:
        for t in tilts:
            key=(round(y,3),round(t,3))
            if key in seen:continue
            seen.add(key); q=pose(arm,y,t,direction); p=link(tcp,q); high=p+[0,0,.083]; r=ik(robot,arm,p,q)
            if not r['ok'] or not ik(robot,arm,high,q)['ok']:continue
            vals.append((pen+.08*min(6,float(r['joint_cost']))+.17*abs(t-lean),y,q,p,high))
        if len(vals)>=4:break
    return sorted(vals,key=lambda v:v[0])

def pickup(robot,o,b,n,table):
    tcp,minor,major,ratio,length,offset=shape(o,n,table); x=tcp[0]; bx=b['xy'][0]; near=tcp[1]>b['xy'][1]-.14
    arm_order=sorted(ARMS,key=lambda a:max(0,-side(a)*x-.03)*1.8+max(0,-side(a)*bx-.04)*.92-side(a)*x*.18)
    if n>=2 and abs(x)<.14:arm_order.reverse()
    for arm in arm_order:
        for _,yaw,q,p,hi in grasp_options(robot,arm,tcp,minor,ratio,n,near)[:4]:
            if not move(robot,'approach',arm,hi,q):continue
            if robot.opening(arm)<.88:robot.gripper(arm,1)
            if not move(robot,'contact',arm,p,q,True):
                robot.retreat_home(arm);continue
            robot.preclose_servo(arm,p.tolist(),q,max_steps=10);robot.steady_close(arm)
            first=p+[0,0,.036]; raised=move(robot,'lift',arm,first,q,True)
            if raised and robot.opening(arm)>.0035:
                top=p+[0,0,max(.095,b['rim']+.056-tcp[2])]; raised=move(robot,'lift',arm,top,q,True) or move(robot,'lift',arm,hi,q,True)
                if raised and robot.opening(arm)>.0035:return (arm,yaw,q,hi,tcp,major,length,offset)
            move(robot,'recover_above_source',arm,hi,q,True);robot.gripper(arm,1);robot.retreat_home(arm);return None
    return None

def deliver(robot,pick,b,occupied):
    arm,y0,q0,hi,tcp,major,length,off=pick; c=b['xy'].copy(); longaxis=b['m'][:,int(np.argmax(b['d']))]; rect=length>.095
    if occupied and not rect:
        spots=[c+s*.044*longaxis for s in (-1,1)]; c=max(spots,key=lambda p:min(np.linalg.norm(xy(o)-p) for o in occupied))
    c[1]+=.006
    lateral=np.clip((c[0]-.29*side(arm))*2.7,-.83,.83); reach=unit([lateral,1.]); along=math.atan2(longaxis[1],longaxis[0])-math.atan2(major[1],major[0]); ys=sorted([wrap(y0+along),wrap(y0+along+math.pi)],key=lambda y:abs(wrap(y-y0))+.35*abs(y)); ys=(ys+[y0,0.]) if rect else [y0,0.,wrap(y0+math.pi)]
    # Incline the link toward the bin: the wrist can stay on the near side without releasing there.
    seen=set(); tried=0; inv=mat(q0).T; h=b['rim']+(.069 if rect else .055)
    for tilt,direction in [(1.0,reach),(.76,reach),(1.24,reach),(.95,[0,1]),(.56,[0,1]),(1.38,reach),(.24,reach)]:
        for yaw in ys:
            q=pose(arm,yaw,tilt,direction); key=tuple(np.round(q,3))
            if key in seen:continue
            seen.add(key); R=mat(q); release=np.r_[c,h]-(R@inv@off); dst=link(release,q)
            if not ik(robot,arm,dst,q)['ok']:continue
            # Reorient above the table, not while sweeping the object across the front wall.
            if tried==0:
                via=dst.copy();via[1]-=.080;via[2]+=.014
                if ik(robot,arm,via,q)['ok']:
                    if move(robot,'transport',arm,via,q,True) and robot.opening(arm)<.002:return False
            tried+=1
            if move(robot,'transport',arm,dst,q,True):
                robot.gripper(arm,1);return True
            if tried>=10:return False
    return False

def recover(robot,pick,items):
    arm,yaw,q,hi,tcp,major,length,off=pick
    # For an unreachable opposite-side destination, leave the object in a clear, shared part of the workspace.
    if robot.opening(arm)>.004:
        spots=[np.array([x,y]) for x in (-.045,.0,.045) for y in (-.175,-.225)]
        spots.sort(key=lambda p:min([np.linalg.norm(p-xy(o)) for o in items]+[1.]),reverse=True)
        for spot in spots[:3]:
            dst=link(np.r_[spot,.819],q); above=dst+[0,0,.067]
            if ik(robot,arm,dst,q)['ok'] and move(robot,'recover_above_source',arm,above,q,True) and move(robot,'recover_above_source',arm,dst,q,True):
                robot.gripper(arm,1);move(robot,'lift',arm,above,q);return
    move(robot,'recover_above_source',arm,hi,q,True);robot.gripper(arm,1)

def policy(robot,memory):
    bins=[];assigned={};history=[];idle=0
    for turn in range(32):
        if robot.remaining_steps()<59:break
        obs=robot.observe_3d(reobserve=True); scene=obs['instances'];register(scene,bins)
        items=[o for o in scene if o['category']!='basket' and len(cloud(o))>=6]; assign(items,bins,assigned);choices=[]
        for o in items:
            cat=o['category'];p=xy(o)
            if cat not in assigned:continue
            b=bins[assigned[cat]]
            if inside(o,b):continue
            past=[i for i,(k,pos) in enumerate(history) if k==cat and np.linalg.norm(p-pos)<.038];n=len(past)
            if n>=4:continue
            dist=np.linalg.norm(p-b['xy']);priority=dist+.29*n+.06*(bool(past) and past[-1]==len(history)-1)-.04*sum(i['category']==cat and inside(i,b) for i in items)
            choices.append((priority,o,b,n))
        if not choices:
            idle+=1
            if idle>=2:break
            continue
        idle=0;_,o,b,n=min(choices,key=lambda t:t[0]);history.append((o['category'],xy(o).copy()))
        pick=pickup(robot,o,b,n,float(obs['z_table']))
        if pick is None:continue
        arm=pick[0];placed=deliver(robot,pick,b,[k for k in items if inside(k,b)])
        if not placed:recover(robot,pick,items)
        robot.retreat_home(arm)
    for arm in ARMS:
        if robot.remaining_steps()<10:break
        if robot.opening(arm)<.8:robot.gripper(arm,1)
        state=robot.observe_3d()['state']
        if max(abs(np.asarray(state[arm+'_arm_joint_state'])-state['initial'][arm]))>.08:robot.retreat_home(arm)
    return 'program_complete'
