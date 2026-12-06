import math
import numpy as np
from itertools import permutations
from collections import Counter


def unit(x):
    x=np.asarray(x,float)
    return x/max(1.e-10,np.linalg.norm(x))


def points(o):
    a=np.asarray(o['cloud'],float)
    if a.ndim!=2 or a.shape[1]<3:return np.zeros((0,3))
    a=a[:,:3]
    return a[np.isfinite(a).all(1)]


def quat(M):
    a,b,c,d,e,f,g,h,i=M.ravel()
    t=[1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]
    q=unit([[t[0],h-f,c-g,d-b],[h-f,t[1],b+d,c+g],[c-g,b+d,t[2],f+h],[d-b,c+g,f+h,t[3]]][int(np.argmax(t))])
    return (q if q[0]>=0 else -q).tolist()


def frame(yaw,tilt=0.,direction=(0.,1.)):
    # +X goes from wrist towards the fingertips. At zero tilt +Y is the planar jaw direction.
    u=unit(direction)
    x=np.r_[math.sin(tilt)*u,-math.cos(tilt)]
    j=np.array([math.cos(yaw),math.sin(yaw),0.])
    y=unit(j-x*(j@x))
    return np.column_stack([x,y,np.cross(x,y)])


def yaw0(arm):
    if arm=='left':w,x,y,z=unit([.613,-.3593,.6163,.3392])
    else:w,x,y,z=unit([.3814,-.6197,.3785,.572])
    return math.atan2(1-2*(x*x+z*z),2*(x*y-w*z))


def diff(a,b):return math.atan2(math.sin(a-b),math.cos(a-b))


def toward_side(arm,xy):
    shoulder=-.32 if arm=='left' else .32
    return unit([np.clip((xy[0]-shoulder)*2.6,-.95,.95),1.])


def basket(o,table):
    p=np.asarray(o['p'][:2],float)
    c=points(o)
    # In this task baskets sit flat. Resolve their two in-plane axes from the reported pose.
    w,x,y,z=unit(o['p'][3:7]); ang=math.atan2(2*(w*z+x*y),1-2*(y*y+z*z))
    ca,sa=math.cos(ang),math.sin(ang); A=np.array([[ca,-sa],[sa,ca]])
    if len(c)>=30:
        lo,hi=np.percentile(c[:,:2]@A,[.5,99.5],axis=0); span=hi-lo
        mid=(lo+hi)*.5@A.T
        if min(span)>.095 and np.linalg.norm(p-mid)<.14:p=mid
        top=np.percentile(c[:,2],99)
    else:
        span=np.asarray(o.get('d',[.25,.16])[:2],float);top=table+.074
    return {'p':p,'A':A,'half':np.clip(span*.5,.056,.145),'lip':float(np.clip(top,table+.055,table+.11))}


def inside(o,b):
    xy=np.array(o['p'][:2]);local=(xy-b['p'])@b['A']
    return bool(np.all(np.abs(local)<b['half']-.009))


def update_bins(scene,bins,table):
    seen=sorted([basket(o,table) for o in scene if o['category']=='basket'],key=lambda b:b['p'][0]); used=set()
    for b in seen:
        ds=[(np.linalg.norm(b['p']-r['p']),k) for k,r in enumerate(bins) if k not in used]
        if ds and min(ds)[0]<.125:
            k=min(ds)[1];used.add(k)
            if np.prod(b['half'])>=.85*np.prod(bins[k]['half']):bins[k]=b
        elif len(bins)<3:used.add(len(bins));bins.append(b)


def assign(items,bins,locked):
    cats=Counter(o['category'] for o in items)
    free=[i for i in range(len(bins)) if i not in locked.values()]
    pending=sorted((c for c in cats if c not in locked),key=lambda c:(-cats[c],c))[:len(free)]
    best=None
    for perm in permutations(free,len(pending)):
        cost=0.
        for cat,k in zip(pending,perm):
            b=bins[k];bx=b['p'][0];group=[o for o in items if o['category']==cat]
            for o in group:
                x,y=o['p'][:2]; dx=x-bx
                cost+=dx*dx+.2*(y-b['p'][1])**2
                if abs(bx)>.15 and bx*x<0:cost+=2.5*max(0.,abs(x)-.055)
                if inside(o,b):cost-=3.
                elif any(inside(o,r) for r in bins):cost+=1.
        if best is None or cost<best[0]:best=(cost,perm)
    res=dict(locked)
    if best:res.update(zip(pending,best[1]))
    return res


def feature(o,table,attempt):
    c=points(o)
    if len(c)<5:return None
    xy=c[:,:2];org=np.mean(xy,0);d=xy-org
    vals,V=np.linalg.eigh(d.T@d);a=d@V[:,1];v=d@V[:,0];lo,hi=np.percentile(a,[2,98]);L=hi-lo
    mid=(lo+hi)/2; spans=np.percentile(xy,[2,98],axis=0);center=spans.mean(0)
    # Choose a populated cross-section. Move along the object on subsequent tries rather than just repeating a missed pinch.
    fs=([.5,.43,.57,.34,.66] if attempt==0 else ([.37,.64,.46,.54,.28,.72] if attempt%2 else [.62,.33,.70,.45,.5]))
    opts=[]
    for k,f in enumerate(fs):
        pos=lo+f*L;mask=np.abs(a-pos)<np.clip(.16*L,.008,.017)
        if mask.sum()<4:continue
        l,r=np.percentile(v[mask],[5,95]);width=r-l;off=(r+l)*.5
        score=k*.002+max(0.,width-.061)*2+abs(off)*.08
        opts.append((score,pos,off))
    if opts:
        _,pos,off=min(opts,key=lambda t:t[0]);pin=org+pos*V[:,1]+off*V[:,0]
    else:pin=center
    dist=np.linalg.norm(xy-pin,axis=1);local=c[dist<.016]
    if len(local)<5:local=c[np.argsort(dist)[:min(25,len(c))]]
    top=np.percentile(local[:,2],91);low=np.percentile(c[:,2],3)
    # A measured underside may be invisible, but do not assume everything rests directly on the table when recovering at a rim.
    floor=max(table,min(low-.003,top-.015)) if low>table+.031 else table
    h=max(.004,top-floor)
    z=np.clip(floor+.49*h-(.0025 if attempt%2 else 0),table+.006,max(table+.006,top-.004))
    if h>.075:z=max(z,top-.039)
    return np.r_[pin,z],center,V[:,0],(vals[1]+1.e-9)/(vals[0]+1.e-9),L,float(np.percentile(c[:,2],4))


def kin(robot,arm,w,q):
    r=robot.check_ik(arm,w.tolist(),q,details=True,kinematic=True)
    return float(r['joint_cost']) if r['ok'] else None


def pick_plans(robot,arm,F,table,attempt,near):
    tcp,center,j,ratio,L,_=F;nat=yaw0(arm);ang=math.atan2(j[1],j[0]);ang=nat+diff(ang,nat)
    if abs(ang-nat)>math.pi/2:ang=nat+diff(ang+math.pi,nat)
    angles=[ang,ang+math.pi,ang+.40*diff(nat,ang),nat] if ratio>1.32 else [nat,ang,nat+.68,nat-.68]
    if attempt>=2:angles+= [nat+.95,nat-.95]
    out=[]; direction=toward_side(arm,tcp[:2]);seen=set()
    for tilt in ([.30,.04,.60] if near else [.04,.37,.61]):
        for index,az in enumerate(angles):
            key=(round(math.cos(az)*15),round(math.sin(az)*15),tilt)
            if key in seen:continue
            seen.add(key);R=frame(az,tilt,direction);q=quat(R);w=tcp-.145*R[:,0];cost=kin(robot,arm,w,q)
            if cost is None:continue
            high=w+np.array([0.,0.,max(.069,table+.118-tcp[2])]);hc=kin(robot,arm,high,q)
            if hc is None:
                high=w+[0,0,.063];hc=kin(robot,arm,high,q)
                if hc is None:continue
            mismatch=abs(math.sin(az-ang)) if ratio>1.32 else 0.
            score=.08*(cost+.4*hc)+.92*mismatch+.12*abs(tilt-(.3 if near else .04))+.02*index
            out.append((score,w,q,high,R,az))
        if out and tilt!=.04 and len(out)>=2:break
    return sorted(out,key=lambda t:t[0])


def drop_poses(arm,F,plan,b,items,stage,wide=False):
    _,w,q,high,R,az=plan;tcp,center,j,ratio,L,bottom=F
    pos=b['p'].copy();nat=yaw0(arm);sgn=-1 if arm=='left' else 1
    # Leave some separation between small occupants. Keep long objects centrally located.
    occ=[np.asarray(o['p'][:2]) for o in items if inside(o,b)] if not stage else []
    axis=b['A'][:,int(np.argmax(b['half']))];locs=[0.,.028,-.028] if L<.13 else [0.,.012,-.012]
    if occ:pos+=axis*max(locs,key=lambda v:min(np.linalg.norm(pos+v*axis-p) for p in occ))
    if not stage:pos[1]+=.007
    delta=R.T@np.r_[center-tcp[:2],0.];direction=toward_side(arm,pos)
    # Rotate long articles so that they fit along the long side when possible.
    if L>.125 and ratio>2 and not stage:
        major=math.atan2(j[1],j[0])+math.pi/2
        turn=diff(math.atan2(axis[1],axis[0]),major)
        if abs(turn)>math.pi/2:turn=diff(turn+math.pi,0.)
        yaws=[az+turn,az,nat]
    else:yaws=[az,nat,az+.5*diff(nat,az)]
    down=float(np.clip(tcp[2]-bottom,.008,.041));z=b['lip']+down+(.026 if not stage else .010)
    # Prefer raised, inward positions; vary wrist tilt rather than releasing in front of the basket.
    if wide:args=[(.65,.0,.012),(.82,sgn*.020,.012),(.49,sgn*.027,.006),(.28,sgn*.034,.009),(.85,sgn*.038,.0),(.07,sgn*.031,.0)]
    else:args=[(.42,0.,0.),(.60,sgn*.012,.004),(.17,sgn*.012,.005),(.76,sgn*.020,.001)]
    for tilt,sx,extra in args:
        for i,az2 in enumerate(yaws):
            if i and abs(diff(az2,yaws[0]))<.07:continue
            M=frame(az2,tilt,direction);tip=np.r_[pos+[sx,0],z+extra];tip[:2]-=(M@delta)[:2]
            yield tip-.145*M[:,0],quat(M),M


def transact(robot,item,b,items,bins,table,attempt,staged_count):
    F=feature(item,table,attempt)
    if F is None:return False,False
    tcp=F[0];sx=tcp[0];bx=b['p'][0];near=any(np.all(np.abs((tcp[:2]-r['p'])@r['A'])<r['half']+[.045,.052]) for r in bins)
    arms=sorted(['left','right'],key=lambda a:-(sx+.92*bx)*(1 if a=='right' else -1))
    options=[];stagebin={'p':np.array([np.clip(.14*bx,-.045,.045),-.19]),'lip':table+.022,'half':np.array([.09,.07]),'A':np.eye(2)}
    # Prefer direct routes with feasible pick and release endpoints. If necessary leave the object at a reachable transfer site on the table.
    for ai,arm in enumerate(arms):
        plans=pick_plans(robot,arm,F,table,attempt,near)
        for idx,plan in enumerate(plans[:3]):
            for stage in (False,True):
                if stage and (abs(sx)<.13 or staged_count>=2 or idx>0):continue
                dest=stagebin if stage else b;found=None
                for wide in (False,True):
                    for ww,qq,M in drop_poses(arm,F,plan,dest,items,stage,wide):
                        if kin(robot,arm,ww,qq) is not None:found=(ww,qq,M);break
                    if found is not None:break
                if found is not None:
                    options.append((plan[0]+ai*.24+idx*.045+stage*5,arm,plan,dest,stage,found));break
        if ai==0 and any(not o[4] for o in options):break
    for _,arm,plan,dest,stage,found in sorted(options,key=lambda o:o[0]):
        _,w,q,high,R,az=plan
        if not robot.move('approach',arm,high.tolist(),q):continue
        if robot.opening(arm)<.9:robot.gripper(arm,1)
        if not robot.move('contact',arm,w.tolist(),q,slow=True):robot.retreat_home(arm);return False,False
        robot.preclose_servo(arm,w.tolist(),q,max_steps=8);robot.steady_close(arm)
        l=w+[0.,0.,.033];ok=robot.move('lift',arm,l.tolist(),q,slow=True)
        raised=high.copy();raised[2]=max(high[2],w[2]+b['lip']+.051-tcp[2]);up=False
        if ok and robot.opening(arm)>.008:
            if robot.move('lift',arm,raised.tolist(),q):up=True
            elif robot.move('lift',arm,high.tolist(),q):up=True
        if not up or robot.opening(arm)<.008:
            if not up and robot.opening(arm)>.008:robot.move('recover_above_source',arm,high.tolist(),q)
            robot.gripper(arm,1);robot.retreat_home(arm);return False,False
        # Re-plan from the actual lift posture if a checked release endpoint has no route from here.
        trial=[found]+list(drop_poses(arm,F,plan,dest,items,stage))+list(drop_poses(arm,F,plan,dest,items,stage,True));tested=set();bridge=False
        for ww,qq,M in trial:
            key=tuple(np.round(np.r_[ww,qq],4))
            if key in tested:continue
            tested.add(key)
            if kin(robot,arm,ww,qq) is None:continue
            # For long moves rotate the carried article clear of the rim, before crossing it.
            if not bridge and np.linalg.norm(tcp[:2]-dest['p'])>.16:
                midway=.52*ww+.48*raised;midway[2]=max(ww[2]+.018,midway[2]);bridge=True
                if kin(robot,arm,midway,qq) is not None:robot.move('carry_clear',arm,midway.tolist(),qq,slow=True)
            if robot.move('transport',arm,ww.tolist(),qq,slow=True):
                held=robot.opening(arm)>.008
                if held and not stage and robot.remaining_steps()>34:
                    # Lower vertically over the opening, not during the approach across its wall.
                    lower=ww-[0.,0.,.017]
                    robot.move('place',arm,lower.tolist(),qq,slow=True)
                robot.gripper(arm,1)
                robot.retreat_home(arm)
                return held,stage
        if robot.move('recover_above_source',arm,high.tolist(),q):robot.gripper(arm,1)
        robot.retreat_home(arm)
        if robot.opening(arm)<.9:robot.gripper(arm,1)
        return False,False
    return False,False


def policy(robot,memory):
    obs=robot.observe_3d();table=float(obs['z_table']);bins=[];locked={};records=[];stagecnt=Counter();cache=[];scans=0
    for turn in range(34):
        if robot.remaining_steps()<58:break
        if turn:obs=robot.observe_3d(reobserve=True)
        scene=obs['instances'];update_bins(scene,bins,table)
        items=[o for o in scene if o['category']!='basket' and len(points(o))>=5]
        for old,t in cache:
            if turn-t<=3 and all(o['category']!=old['category'] or np.linalg.norm(np.asarray(o['p'][:2])-old['p'][:2])>.046 for o in items):items.append(old)
        cache=[(o,turn) for o in scene if o['category']!='basket' and len(points(o))>=5]
        assigned=assign(items,bins,locked);choices=[]
        outside=Counter(o['category'] for o in items if o['category'] in assigned and not inside(o,bins[assigned[o['category']]]))
        for o in items:
            c=o['category']
            if c not in assigned:continue
            b=bins[assigned[c]];xy=np.array(o['p'][:2]);
            if inside(o,b):continue
            hist=[r for r in records if r[0]==c and np.linalg.norm(r[1]-xy)<.033]
            if len(hist)>=4:continue
            path=np.linalg.norm(xy-b['p']);cross=abs(b['p'][0])>.14 and xy[0]*b['p'][0]<0 and abs(xy[0])>.11
            score=.8*len(hist)+path+.28*cross+.07*outside[c]-.09*(c in locked)-.03*o.get('confidence',0.)
            choices.append((score,o,b,len(hist)))
        if not choices:
            if scans>=2:break
            # Change occlusion at the work surface, retaining newly revealed instances for the next pick.
            arm=('left','right')[scans];side=-1 if arm=='left' else 1;scans+=1
            R=frame(yaw0(arm),.22,(0,1));w=np.array([side*.29,-.19,1.105]);q=quat(R)
            if robot.move('inspect',arm,w.tolist(),q):
                extra=robot.observe_3d(reobserve=True)['instances'];update_bins(extra,bins,table)
                cache.extend((o,turn) for o in extra if o['category']!='basket' and len(points(o))>=5);robot.retreat_home(arm)
            continue
        _,item,b,n=min(choices,key=lambda e:e[0]);c=item['category'];xy=np.array(item['p'][:2]);cache=[(o,t) for o,t in cache if np.linalg.norm(np.array(o['p'][:2])-xy)>.052]
        ok,stage=transact(robot,item,b,items,bins,table,n,stagecnt[c]);records.append((c,xy))
        if ok:
            locked[c]=assigned[c]
            if stage:stagecnt[c]+=1
    return 'program_complete'
