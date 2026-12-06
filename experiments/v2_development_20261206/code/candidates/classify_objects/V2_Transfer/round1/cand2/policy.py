import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
L=.145

def unit(v):
    v=np.asarray(v,float)
    return v/max(float(np.linalg.norm(v)),1e-12)

def matrix(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])

def quat(r):
    a,b,c,d,e,f,g,h,i=r.flatten()
    t=[1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]
    rows=[[t[0],h-f,c-g,d-b],[h-f,t[1],b+d,c+g],[c-g,b+d,t[2],f+h],[d-b,c+g,f+h,t[3]]]
    return unit(rows[int(np.argmax(t))]).tolist()

def base(arm):
    return matrix([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])

def frame(direction,jaw):
    x=unit(direction); y=unit(jaw-np.dot(jaw,x)*x)
    return np.column_stack((x,y,np.cross(x,y)))

def pts(o):
    p=np.asarray(o['cloud'],float)
    if p.ndim!=2 or p.shape[1]<3:return np.empty((0,3))
    p=p[:,:3];return p[np.isfinite(p).all(axis=1)]

def basket_data(o):
    p=pts(o);xy=np.array(o['p'][:2]);d=np.array(o.get('d',[.25,.162])[:2]);rim=float(o['p'][2])+.035
    if len(p)>10:
        lo,hi=np.percentile(p,[.35,99.65],axis=0);width=hi[:2]-lo[:2]
        xy=np.where(width>[.17,.11],(lo[:2]+hi[:2])/2,xy)
        d=np.clip(width,[.21,.14],[.28,.20]);rim=hi[2]
    return (xy,d,rim)

def located(x,b):return np.all(np.abs(x-b[0]) < b[1]/2-.009)

def describe(p,z0):
    xy=p[:,:2];orig=np.mean(xy,axis=0);v,e=np.linalg.eigh((xy-orig).T@(xy-orig));uv=(xy-orig)@e
    lo,hi=np.percentile(uv,[2,98],axis=0)
    dim=np.maximum([.006,.009,.006],[hi[0]-lo[0],hi[1]-lo[1],np.percentile(p[:,2],94)-z0]);return orig,e,uv,dim

def obj(cat,p,z0,extra=False):
    if len(p)<5:return None
    orig,e,uv,d=describe(p,z0);xy=orig+e@np.mean(np.percentile(uv,[2,98],axis=0),axis=0)
    return dict(cat=cat,p=p,xy=xy,dim=d,extra=extra,n=0,done=False,visible=True)

def merge(tracks,it,rad=.039):
    if it is None:return
    pool=[(np.linalg.norm(t['xy']-it['xy']),i) for i,t in enumerate(tracks) if t['cat']==it['cat'] or (t['extra'] and not it['extra'])]
    if pool and min(pool)[0]<rad:
        t=tracks[min(pool)[1]];n=t['n'];t.update(it);t['n']=n
    else:tracks.append(it)

def update(scene,bs,tracks,z0):
    for o in scene:
        if o['category']=='basket':
            b=basket_data(o);dist=[np.linalg.norm(b[0]-a[0]) for a in bs]
            if dist and min(dist)<.115:bs[int(np.argmin(dist))]=b
            elif len(bs)<3:bs.append(b)
        else:merge(tracks,obj(o['category'],pts(o),z0))

def wrist_parts(robot,arm,bs,z0):
    w=robot.observe_wrist(arm)
    if isinstance(w,dict):raw=w.get('cloud',[])
    elif isinstance(w,(list,tuple)) and len(w)==4:raw=w[0]
    else:return []
    p=np.asarray(raw,float)
    if p.ndim<2 or p.shape[-1]<3:return []
    p=p.reshape(-1,p.shape[-1])[:,:3];p=p[np.isfinite(p).all(axis=1)]
    if len(p)<40:return []
    s=-1 if arm=='left' else 1
    p=p[(s*p[:,0]>.13)&(s*p[:,0]<.57)&(p[:,1]>-.33)&(p[:,1]<.01)]
    if len(p)<40 or np.count_nonzero(np.abs(p[:,2]-z0)<.006)<20:return []
    for xy,d,h in bs:p=p[np.any(np.abs(p[:,:2]-xy)>d/2+.009,axis=1)]
    p=p[(p[:,2]>z0+.0035)&(p[:,2]<z0+.118)]
    if len(p)<12:return []
    # Connected elevated patches in the world XY plane. Keep samples for local grasp fitting.
    cells=defaultdict(list)
    for i,(x,y) in enumerate(np.floor(p[:,:2]/.007).astype(int)):cells[(x,y)].append(i)
    parts=[]
    while cells:
        k,inds=cells.popitem();stack=[k]
        while stack:
            x,y=stack.pop()
            for a in (-1,0,1):
                for b in (-1,0,1):
                    key=(x+a,y+b)
                    if key in cells:inds.extend(cells.pop(key));stack.append(key)
        if len(inds)<14:continue
        pc=p[inds];item=obj('',pc,z0,True);d=item['dim']
        if .023<d[1]<.214 and d[0]<.12 and d[2]<.099 and np.percentile(pc[:,2],12)<z0+.048:parts.append(item)
    return parts

def featdist(a,b):return float(np.linalg.norm(np.log((a+[.009,.014,.006])/(b+[.009,.014,.006]))))

def integrate(parts,tracks):
    for it in sorted(parts,key=lambda t:-len(t['p'])):
        if any(np.linalg.norm(it['xy']-t['xy'])<.055 for t in tracks if not t['done']):continue
        fits=sorted((featdist(it['dim'],t['dim']),str(t['cat']),t['cat']) for t in tracks)
        cats=set(t['cat'] for t in tracks)
        if fits and (fits[0][0]<.80 or len(cats)>=3):it['cat']=fits[0][-1]
        else:it['cat']='view_group_'+str(len(cats))
        merge(tracks,it)

def assign(tracks,bs,prior):
    groups=defaultdict(list)
    for t in tracks:groups[t['cat']].append(t)
    cats=sorted(groups,key=lambda c:(all(t['extra'] for t in groups[c]),c not in prior,-len(groups[c]),str(c)))[:len(bs)]
    best=None
    for ids in itertools.permutations(range(len(bs)),len(cats)):
        cost=0
        for c,i in zip(cats,ids):
            if c in prior and prior[c]!=i:cost+=8
            b=bs[i]
            for t in groups[c]:
                x=t['xy'];cost+=np.linalg.norm(x-b[0]);cost+=.8*(x[0]*b[0][0]<-.031)
                cost-=4*located(x,b)
        if best is None or cost<best[0]:best=cost,dict(zip(cats,ids))
    return best[1] if best else {}

def sections(t,z0):
    p=t['p'];orig,e,u,d=describe(p,z0);a=u[:,1];b=u[:,0];lo,hi=np.percentile(a,[2,98]);out=[];n=t['n'];mid=[.50,.36,.65,.46,.56][n%5]
    for f in (mid,.48,.35,.65,.23,.77):
        at=lo+(hi-lo)*f;mask=np.abs(a-at)<max(.006,min(.015,.15*(hi-lo)));ids=np.where(mask)[0]
        if len(ids)<4:continue
        ids=ids[np.argsort(b[ids])];groups=np.split(ids,np.where(np.diff(b[ids])>.013)[0]+1)
        for group in groups:
            if len(group)<max(3,len(ids)*.12):continue
            l,r=np.percentile(b[group],[3,97]);w=r-l;center=(l+r)/2;h=np.percentile(p[group,2],88)-z0
            z=z0+max(.005,min(.054,(.51 if n%2==0 else .40)*h));xy=orig+at*e[:,1]+center*e[:,0]
            loss=.050*abs(f-mid)+2.2*max(0,w-.065)+.18*max(0,.017-w)+.16*abs(center-np.median(b))
            out.append((loss,np.r_[xy,z],np.r_[e[:,0],0.]))
    if not out:out=[(0,np.r_[t['xy'],z0+max(.006,min(.045,.50*d[2]))],np.r_[e[:,0],0.])]
    return sorted(out,key=lambda v:v[0])

def kin(robot,arm,p,q):return robot.check_ik(arm,p.tolist(),q,details=True,kinematic=True)

def grasp_list(robot,t,arm,z0):
    bas=base(arm);out=[];seen=[];n=t['n'];ratio=t['dim'][1]/t['dim'][0]
    for loss,tcp,j in sections(t,z0):
        if any(np.linalg.norm(tcp-s)<.007 for s in seen):continue
        seen.append(tcp)
        if len(seen)>4:break
        j0=j if j@bas[:,1]>=0 else -j
        jaws=[j0,-j0,bas[:,1]] if ratio>1.18 else [bas[:,1],j0,-j0]
        for k,jaw in enumerate(jaws):
            for tilt in ([.27,0.] if tcp[1]>-.105 or n%3==2 else [0.,.23]):
                direct=np.array([0.,math.sin(tilt),-math.cos(tilt)]) if tilt else bas[:,0]
                r=frame(direct,jaw);w=tcp-L*r[:,0];q=quat(r);ck=kin(robot,arm,w,q)
                if not ck['ok']:continue
                high=w.copy();high[2]=max(1.025,w[2]+.080);ch=kin(robot,arm,high,q)
                if not ch['ok']:continue
                score=loss+.003*k+.006*(ratio>1.5 and k==2)+.0009*min(9.,ck['joint_cost'])+.0008*abs(tilt-(.25 if tcp[1]>-.105 else 0))
                out.append((score,w,q,high,r,tcp));break
        if out and len(seen)>=2:break
    return sorted(out,key=lambda v:v[0])

def place_list(robot,arm,t,r,tcp,b,stage,z0,tracks):
    sign=-1 if arm=='left' else 1;xy,d,rim=b;long=t['dim'][1]>.113 and t['dim'][1]>2*t['dim'][0];offset=t['xy']-tcp[:2];v=np.r_[np.clip(offset,-.053,.053),0.];local=r.T@v
    count=sum(u['cat']==t['cat'] and located(u['xy'],b) for u in tracks); dx=(.022 if count%2 else -.022) if not long else 0.
    if stage:
        xs=[-.006*sign,.03*sign];ys=[-.20,-.148,-.248];sites=[np.array([x,y]) for x in xs for y in ys];center=max(sites,key=lambda p:min([np.linalg.norm(p-u['xy']) for u in tracks if not u['done'] and u is not t]+[.2]));z=z0+.059
    else:
        center=xy+np.array([dx+(sign*.013 if abs(xy[0])<.1 else 0),.010]);z=max(z0+.126,min(z0+.15,rim+.055))
    j=r[:,1].copy();j[2]=0;j=unit(j);jb=base(arm)[:,1].copy();jb[2]=0;jb=unit(jb);jy=np.array([0.,1. if j[1]>=0 else -1.,0.]);jaws=([jy,-jy,j,jb] if long and not stage else [j,jb,jy,-jy]);out=[]
    medial=.66 if abs(center[0])<.15 else .16
    for ix,(tx,depth) in enumerate(((0.,0.),(sign*.024,-.013),(sign*.039,-.024))):
        if stage and ix:break
        for ti,angle in enumerate((.54,.78,.31,.96,0.)):
            vec=unit(np.array([-sign*medial,1.]))*math.sin(angle);direct=np.r_[vec,-math.cos(angle)]
            for k,jaw in enumerate(jaws):
                rr=frame(direct,jaw);p=np.r_[center+[tx,depth],z]-(rr@local)-L*direct;q=quat(rr);check=kin(robot,arm,p,q)
                if not check['ok']:continue
                change=1-r[:,1]@rr[:,1];cost=.018*ix+.002*ti+.004*k+.005*change+.0012*min(check['joint_cost'],10.)
                out.append((cost,p,q));
        if len(out)>=5:break
    return sorted(out,key=lambda v:v[0])

def motion(robot,phase,a,p,q,slow=False):return robot.move(phase,a,np.asarray(p).tolist(),q,slow=slow)

def execute(robot,t,b,z0,tracks):
    x=t['xy'][0];bx=b[0][0];side='left' if bx<0 else 'right';pickside='left' if x<0 else 'right'
    first=side if abs(bx)>.14 else pickside
    if abs(x)>.16:first=pickside
    arms=[first,ARMS[1-ARMS.index(first)]];chosen=None
    for stage in (False,True):
        if stage and (abs(bx)<.14 or abs(x)<.068):break
        for arm in arms:
            if stage and arm==side:continue
            if (arm=='right' and x<-.19) or (arm=='left' and x>.19):continue
            if not stage and abs(bx)>.18 and arm!=side:continue
            picks=grasp_list(robot,t,arm,z0)
            for _,w,q,high,r,tcp in picks[:5]:
                dest=place_list(robot,arm,t,r,tcp,b,stage,z0,tracks)
                if not dest:continue
                if motion(robot,'approach',arm,high,q):chosen=(arm,w,q,high,r,tcp,dest,stage);break
            if chosen:break
        if chosen:break
    if not chosen:return 'reject'
    arm,w,q,high,r,tcp,dests,stage=chosen
    if robot.opening(arm)<.9:robot.gripper(arm,1)
    result='miss';closed=False
    if motion(robot,'contact',arm,w,q,True):
        robot.preclose_servo(arm,w.tolist(),q,max_steps=8);robot.steady_close(arm);closed=True
        if robot.opening(arm)>.004 and motion(robot,'lift',arm,w+[0,0,.034],q,True) and robot.opening(arm)>.005:
            clear=high.copy();clear[2]=max(clear[2],1.043)
            if (motion(robot,'lift',arm,clear,q,True) or motion(robot,'lift',arm,high,q,True)) and robot.opening(arm)>.005:
                attempted=[]
                for _,p,qd in dests:
                    if any(np.linalg.norm(p-s)<.006 and abs(np.dot(qd,qq))>.993 for s,qq in attempted):continue
                    attempted.append((p,qd))
                    if motion(robot,'transport',arm,p,qd,True):
                        lower=p-np.array([0,0,.026 if not stage else .031]);motion(robot,'settle_over_goal',arm,lower,qd,True)
                        robot.gripper(arm,1);closed=False;result='stage' if stage else 'place';motion(robot,'clear_rim',arm,p+[0,0,.012],qd);break
                    if len(attempted)>=16:break
    if closed:
        if robot.opening(arm)>.008:
            motion(robot,'recover_above_source',arm,high,q,True)
        robot.gripper(arm,1)
        motion(robot,'clear_source',arm,high,q)
    robot.retreat_home(arm);return result

def policy(robot,memory):
    obs=robot.observe_3d();z0=float(obs['z_table']);tracks=[];bs=[];update(obs['instances'],bs,tracks,z0);parts=[]
    for arm in ARMS:
        s=-1 if arm=='left' else 1;q=quat(base(arm));p=[s*.353,-.167,1.11]
        if robot.remaining_steps()>900 and motion(robot,'survey',arm,p,q):
            parts.extend(wrist_parts(robot,arm,bs,z0));update(robot.observe_3d(reobserve=True)['instances'],bs,tracks,z0);robot.retreat_home(arm)
    integrate(parts,tracks);prior={};stale=0
    for turn in range(38):
        if robot.remaining_steps()<52:break
        for t in tracks:t['visible']=False
        obs=robot.observe_3d(reobserve=True);update(obs['instances'],bs,tracks,z0);prior=assign(tracks,bs,prior);choices=[]
        for t in tracks:
            if t['done'] or t['cat'] not in prior or t['n']>=5:continue
            b=bs[prior[t['cat']]]
            if located(t['xy'],b):continue
            # Prefer observed sources, fresh grasp sections and completing related items.
            pending=sum(u['cat']==t['cat'] and not u['done'] and not located(u['xy'],b) for u in tracks)
            cross=(b[0][0]*t['xy'][0]<-.037);rank=.48*t['n']+.32*cross+.10*(not t['visible'])+.035*pending+np.linalg.norm(t['xy']-b[0])+.06*(t['dim'][2]<.018)
            choices.append((rank,t,b))
        if not choices:
            if stale>=1 or robot.remaining_steps()<125:break
            stale+=1;parts=[]
            for arm in ARMS:
                s=-1 if arm=='left' else 1;q=quat(base(arm))
                if motion(robot,'survey',arm,[s*.365,-.17,1.10],q):
                    parts.extend(wrist_parts(robot,arm,bs,z0));update(robot.observe_3d(reobserve=True)['instances'],bs,tracks,z0);robot.retreat_home(arm)
            integrate(parts,tracks);continue
        _,t,b=min(choices,key=lambda v:v[0]);out=execute(robot,t,b,z0,tracks);t['n']+=1
        if out in ('place','stage'):t['done']=True
        elif out=='reject':t['n']+=1
    for arm in ARMS:
        if robot.remaining_steps()<9:break
        if robot.opening(arm)<.82:robot.gripper(arm,1)
        state=robot.observe_3d()['state']
        if max(abs(np.asarray(state[arm+'_arm_joint_state'])-state['initial'][arm]))>.08:robot.retreat_home(arm)
    return 'program_complete'
