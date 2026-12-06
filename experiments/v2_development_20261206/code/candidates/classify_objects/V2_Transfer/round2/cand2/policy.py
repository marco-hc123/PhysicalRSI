import math
import itertools
from collections import defaultdict
import numpy as np

ARMS=('left','right')
L=.145

def unit(v):
    v=np.asarray(v,float)
    return v/max(1e-10,float(np.linalg.norm(v)))

def mat(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])

def quat(r):
    a,b,c,d,e,f,g,h,i=r.flatten();t=[1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]
    return unit([[t[0],h-f,c-g,d-b],[h-f,t[1],d+b,g+c],[c-g,d+b,t[2],f+h],[d-b,g+c,f+h,t[3]]][int(np.argmax(t))]).tolist()

def base(a):return mat([.613,-.3593,.6163,.3392] if a=='left' else [.3814,-.6197,.3785,.572])
def sign(a):return -1 if a=='left' else 1

def frame(d,j):
    d=unit(d);j=unit(j-d*(d@j));return np.column_stack((d,j,np.cross(d,j)))

def points(raw):
    p=np.asarray(raw,float)
    if p.ndim<2 or p.shape[-1]<3:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];return p[np.isfinite(p).all(axis=1)]

def basket(o):
    p=points(o['cloud']);xy=np.asarray(o['p'][:2],float);d=np.array([.25,.162]);rim=o['p'][2]+.035
    if len(p)>20:
        lo,hi=np.percentile(p,[.4,99.6],axis=0);span=hi[:2]-lo[:2];xy=np.where(span>[.17,.11],(lo[:2]+hi[:2])/2,xy);d=np.clip(span,[.215,.142],[.28,.196]);rim=hi[2]
    return xy,d,float(rim)

def inside(x,b):return bool(np.all(np.abs(x-b[0])<.5*b[1]-.008))

def geom(p,floor):
    orig=np.median(p[:,:2],axis=0);xy=p[:,:2]-orig;_,e=np.linalg.eigh(np.cov(xy.T));u=xy@e;lo,hi=np.percentile(u,[1.5,98.5],axis=0);d=np.maximum([.004,.006,.005],[*(hi-lo),np.percentile(p[:,2],95)-floor]);return orig,e,u,orig+e@((lo+hi)/2),d

def make(cat,p,z):
    if len(p)<4:return None
    _,_,_,x,d=geom(p,z)
    return dict(label=cat,cat=cat,p=p,xy=x,d=d,n=0,vis=1,placed=False,history=[],bad=0)

def thin(t):
    w,l,h=t['d'];return l>.082 and l>3.0*w and h<.033

def merge(ts,it,visual):
    if it is None:return
    pool=[]
    for i,t in enumerate(ts):
        dist=np.linalg.norm(t['xy']-it['xy']);compatible=t['label'] is None or it['label'] is None or t['label']==it['label']
        if compatible and dist<(.044 if t['placed'] or t.get('transfer',False) else .037):pool.append((dist,i))
    if pool:
        t=ts[min(pool)[1]]
        if not visual and t['vis']==2:return
        if not visual and t['placed']:return
        if not visual and t['label'] is not None and t['vis'] and len(it['p'])<len(t['p'])*.6:return
        for k in ('xy','d','p'):t[k]=it[k]
        if visual:t['label']=it['label'];t['cat']=it['label']
        t['vis']=2 if visual else 1
    else:
        it['vis']=2 if visual else 1;ts.append(it)

def observe(robot,ts,bs,z,refresh=True):
    obs=robot.observe_3d(reobserve=refresh)
    for o in obs['instances']:
        if o['category']=='basket':
            b=basket(o);d=[np.linalg.norm(b[0]-bb[0]) for bb in bs]
            if d and min(d)<.115:bs[int(np.argmin(d))]=b
            elif len(bs)<3:bs.append(b)
        else:merge(ts,make(o['category'],points(o['cloud']),z),True)

def patches(robot,a,bs,z):
    data=robot.observe_wrist(a);ext=None
    if isinstance(data,dict):raw=data.get('cloud',[]);ext=data.get('extrinsic_matrix')
    elif isinstance(data,(list,tuple)) and len(data)==4:raw=data[0];ext=data[3]
    else:return []
    p=points(raw)
    if len(p)<16:return []
    if len(p)>210000:p=p[::2]
    def quality(q):
        v=(abs(q[:,0])<.58)&(abs(q[:,1]+.14)<.25);return int(np.count_nonzero(v&(abs(q[:,2]-z)<.006)))
    if quality(p)<15 and ext is not None:
        m=np.asarray(ext,float)
        if m.shape==(4,4):
            r=m[:3,:3];v=m[:3,3];opts=[p,p@r.T+v,(p-v)@r];p=max(opts,key=quality)
    p=p[(sign(a)*p[:,0]>-.135)&(sign(a)*p[:,0]<.55)&(p[:,1]>-.345)&(p[:,1]<.055)&(p[:,2]>z+.0023)&(p[:,2]<z+.123)]
    for xy,d,h in bs:p=p[np.any(abs(p[:,:2]-xy)>d/2+.003,axis=1)]
    if len(p)<10:return []
    cells=defaultdict(list)
    for i,k in enumerate(np.floor(p[:,:2]/.0065).astype(int)):cells[tuple(k)].append(i)
    out=[]
    while cells:
        k,ids=cells.popitem();stack=[k]
        while stack:
            x,y=stack.pop()
            for dx,dy in ((1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1),(0,-1),(1,-1)):
                key=(x+dx,y+dy)
                if key in cells:ids.extend(cells.pop(key));stack.append(key)
        if len(ids)<10:continue
        pc=p[ids];it=make(None,pc,z);w,l,h=it['d']
        if .019<l<.219 and w<.124 and h<.119 and np.percentile(pc[:,2],10)<z+.048:out.append(it)
    return out

def scan(robot,ts,bs,z,seq):
    for a in ARMS:
        if robot.remaining_steps()<65:break
        q=quat(base(a));p=[[.349,-.172,1.108],[.295,-.138,1.118],[.142,-.165,1.11]][min(seq,2)];p[0]*=sign(a)
        if robot.move('survey',a,p,q):
            parts=patches(robot,a,bs,z);observe(robot,ts,bs,z)
            for it in sorted(parts,key=lambda it:-len(it['p'])):merge(ts,it,False)
            robot.retreat_home(a)

def metric(t,v):
    bias=np.array([.007,.012,.006]);return float(np.linalg.norm(np.log((t['d']+bias)/(v['d']+bias))))+1.05*(thin(t)!=thin(v))

def classify(ts):
    known=[t for t in ts if t['label'] is not None];refs=defaultdict(list)
    for t in known:t['cat']=t['label'];refs[t['cat']].append(t)
    unknown=sorted([t for t in ts if t['label'] is None],key=lambda t:(not t['placed'],not thin(t),-len(t['p'])))
    for t in unknown:
        fits=sorted((min(metric(t,v) for v in vs),str(c),c) for c,vs in refs.items());old=t['cat']
        if fits and (fits[0][0]<(.82 if len(refs)<2 else .74) or len(refs)>=3):c=fits[0][-1]
        elif t['placed'] and old is not None:c=old
        elif thin(t):c='unlabelled_slender'
        else:c='unlabelled_'+str(len(refs))
        t['cat']=c;refs[c].append(t)

def assign(ts,bs,locks):
    groups=defaultdict(list)
    for t in ts:groups[t['cat']].append(t)
    cats=sorted(groups,key=lambda c:(all(t['label'] is None for t in groups[c]),c not in locks,-len(groups[c])))[:len(bs)]
    best=None
    for ids in itertools.permutations(range(len(bs)),len(cats)):
        loss=0
        for c,i in zip(cats,ids):
            if c in locks and locks[c]!=i:loss+=7
            b=bs[i];bx=b[0][0]
            for t in groups[c]:
                x=t['xy'];v=np.linalg.norm(x-b[0]);v+=1.35*(x[0]*bx<-.027)+.55*(x[0]*bx<-.052)
                if inside(x,b):v-=7
                loss+=v
        if best is None or loss<best[0]:best=(loss,dict(zip(cats,ids)))
    return best[1] if best else {}

def sections(t,z):
    p=t['p'];ori,e,u,_,d=geom(p,z);a=u[:,1];b=u[:,0];lo,hi=np.percentile(a,[1.5,98.5]);n=t['n'];mid=(.50,.40,.61,.33,.70)[n%5];out=[]
    for f in (mid,.5,.36,.65,.25,.75,.17,.84):
        at=lo+f*(hi-lo);ids=np.where(abs(a-at)<max(.005,min(.014,.15*(hi-lo))))[0]
        if len(ids)<3:continue
        ids=ids[np.argsort(b[ids])];groups=np.split(ids,np.where(np.diff(b[ids])>.013)[0]+1)
        if len(groups)>1 and np.ptp(b[ids])<.064:groups=list(groups)+[ids]
        for g in groups:
            if len(g)<max(3,len(ids)*.12):continue
            l,r=np.percentile(b[g],[3,97]);w=r-l;ce=(l+r)/2;h=np.percentile(p[g,2],90)-z
            xy=ori+at*e[:,1]+ce*e[:,0];loss=.064*abs(mid-f)+2*max(0,w-.063)+.18*max(0,.017-w)+.17*abs(ce-np.median(b));out.append((loss,xy,h,e[:,0]))
    if not out:out=[(0,t['xy'],d[2],e[:,0])]
    res=[]
    for o in sorted(out,key=lambda o:o[0]):
        if all(np.linalg.norm(o[1]-v[1])>.006 for v in res):res.append(o)
    return res[:6]

def kin(robot,a,w,q):return robot.check_ik(a,w.tolist(),q,details=True,kinematic=True)

def pickplans(robot,t,a,z):
    bas=base(a);s=sign(a);strip=thin(t) or t['d'][2]<.021;n=t['n'];out=[];secs=sections(t,z);bj=unit(bas[:2,1]);rad=unit(t['xy']-np.array([s*.305,-.40]));up=np.array([0.,0.,1.]);down=-up
    # A thin item's midpoint can put link6 too low even for a valid vertical grasp. Probe a ladder of pad depths, not just different table locations.
    for passid in range(3):
        for loss,xy,h,j in secs[:(3 if passid==0 else 5)]:
            if j@bj<0:j=-j
            primary=j if t['d'][1]>1.17*t['d'][0] else bj
            rawh=max(.005,min(.055,(.50,.41,.58)[n%3]*h))
            if strip:
                hs=([rawh,.014,.020,.025] if n==0 else [[.015,.020,rawh,.025],[.011,.017,.023,.028],[.020,.013,.008,.026]][(n-1)%3])
            else:hs=[rawh,rawh+.006,max(.008,rawh-.006)]
            if passid==2:hs=[max(.018,rawh),max(.025,rawh+.009),max(.031,rawh+.015)]
            turns=([0,math.pi,None] if passid==0 else ([.28,-.28,.57,-.57,math.pi-.37,math.pi+.37] if passid==1 else [None,.85,-.85,math.pi/2,0,math.pi]))
            directs=([bas[:,0],down] if strip else [bas[:,0],np.r_[rad*math.sin(.28),-math.cos(.28)]]) if passid==0 else ([down,np.r_[rad*math.sin(.32),-math.cos(.32)]] if passid==1 else [bas[:,0],np.r_[rad*math.sin(.56),-math.cos(.56)],np.r_[s*.27,.22,-.937]])
            for dh_i,dh in enumerate(hs):
                tcp=np.r_[xy,z+dh]
                for k,turn in enumerate(turns):
                    if turn is None:j2=bj
                    else:j2=math.cos(turn)*primary+math.sin(turn)*np.array([-primary[1],primary[0]])
                    for di,direct in enumerate(directs):
                        r=frame(direct,np.r_[j2,0]);q=quat(r);w=tcp-L*r[:,0];ck=kin(robot,a,w,q)
                        if not ck['ok']:continue
                        high=w-r[:,0]*.022+up*max(.055,.102-(w[2]-z-.145));ch=kin(robot,a,high,q)
                        if not ch['ok']:
                            high=w+up*.061
                            if not kin(robot,a,high,q)['ok']:continue
                        dev=1-abs(j2@primary);cost=loss+.003*dh_i+.0011*min(12,ck['joint_cost'])+.012*dev+.0009*di+.0006*k
                        for old,oq in t['history'][-4:]:
                            if np.linalg.norm(old-tcp)<.0065 and abs(np.dot(q,oq))>.969:cost+=.047
                        out.append((cost,w,q,high,r,tcp))
                        break
                if len(out)>11:break
            if len(out)>=6:break
        if out:break
    return sorted(out,key=lambda o:o[0])

def destinations(robot,t,a,b,r,tcp,bs,ts,z,stage):
    xy,d,rim=b;s=sign(a);ori,e,u,oc,dim=geom(t['p'],z);long=dim[1]>.105 and dim[1]>2*dim[0];loc=r.T@np.r_[oc-tcp[:2],0.];n=sum(inside(v['xy'],b) and v is not t for v in ts)
    if stage:
        sites=[np.array([x,y]) for x in (-s*.025,-s*.005,s*.016) for y in (-.184,-.237,-.137)];center=max(sites,key=lambda p:min([np.linalg.norm(p-v['xy']) for v in ts if v is not t and not v['placed']]+[.22])-.12*abs(p[1]+.184));height=z+.048
    else:
        dx=([0.,-.012,.012][n%3] if long else [-.029,.030,.0,.045,-.043][n%5]);dy=([-.010,.014,.0][n%3] if long else [.0,.006,-.016][n%3]);center=xy+np.array([dx+(s*.012 if abs(xy[0])<.1 else 0.),dy]);height=min(z+.145,max(z+.119,rim+.047))
    ja=unit(r[:2,1]);jb=unit(base(a)[:2,1]);major=np.r_[e[:,1],0.];ml=r.T@major;rad=unit(np.array([-s*(.66 if abs(center[0])<.14 else .13),1.]));out=[]
    for ix,(tx,ty) in enumerate(((0,0),(s*.021,-.012),(s*.041,-.019),(s*.055,-.029))):
        if stage and ix:break
        target=center+[tx,ty];jy=np.array([0.,1. if ja[1]>=0 else -1.]);jaws=[ja,jb,jy,-jy] if not long or stage else [jy,-jy,ja,jb]
        # Account for the grasp yaw if the gripper closed on a diagonal.
        if long and not stage:
            theta=math.atan2(major[1],major[0]);ang=math.atan2(ja[1],ja[0])-theta;jj=np.array([math.cos(ang),math.sin(ang)]);jaws=[jj,-jj]+jaws
        for ti,tilt in enumerate((.54,.76,.33,.92,0.,1.04)):
            direct=np.r_[rad*math.sin(tilt),-math.cos(tilt)]
            for k,j in enumerate(jaws):
                rr=frame(direct,np.r_[j,0.]);end=rr@ml;penalty=.0
                if long and not stage:
                    dy=abs(end[1])*dim[1]/2+abs(target[1]-xy[1])+dim[0]*.4;penalty=.020*abs(end[1])+2.7*max(0,dy-d[1]/2+.013)
                q=quat(rr);w=np.r_[target,height]-rr@loc-L*direct;ck=kin(robot,a,w,q)
                if ck['ok']:
                    cost=.014*ix+.0024*ti+.003*k+.003*(1-r[:,1]@rr[:,1])+.0009*min(ck['joint_cost'],12)+penalty;out.append((cost,w,q,rr,target))
        if len(out)>=4:break
    return sorted(out,key=lambda o:o[0])

def move(robot,tag,a,w,q,slow=False):return robot.move(tag,a,np.asarray(w).tolist(),q,slow=slow)

def predict(t,r,tcp,rr,w,z,stage):
    pc=(t['p']-tcp)@r@rr.T+(w+L*rr[:,0]);pc[:,2]+=z+(.001 if stage else .011)-np.percentile(pc[:,2],2);it=make(t['label'],pc,z)
    for k in ('p','xy','d'):t[k]=it[k]
    t['vis']=0;t['placed']=not stage;t['transfer']=stage;t['n']=0;t['bad']=0;t['history']=[]

def execute(robot,t,b,bs,ts,z):
    x=t['xy'][0];bx=b[0][0];side='left' if bx<0 else 'right';src='left' if x<0 else 'right';first=side if abs(bx)>.15 and abs(x)<.145 else src;arms=[first,ARMS[1-ARMS.index(first)]];cache={};chosen=None
    floor=z
    if any(inside(t['xy'],bb) for bb in bs):floor=max(z+.008,min(np.percentile(t['p'][:,2],4)-.004,z+.065))
    for stage in (False,True):
        if stage and (abs(x)<.058 or t.get('transfer',False)):continue
        for a in arms:
            if stage and (a!=src or (src==side and abs(bx)>.14)):continue
            if sign(a)*x<-.225 or (not stage and sign(a)*bx<-.19):continue
            if a not in cache:cache[a]=pickplans(robot,t,a,floor)
            for _,w,q,high,r,tcp in cache[a][:7]:
                dest=destinations(robot,t,a,b,r,tcp,bs,ts,z,stage)
                if dest and move(robot,'approach',a,high,q):chosen=(a,w,q,high,r,tcp,dest,stage);break
            if chosen:break
        if chosen:break
    if chosen is None:return 'reject'
    a,w,q,high,r,tcp,dest,stage=chosen;t['history'].append((tcp.copy(),q));closed=False;out='miss'
    if robot.opening(a)<.88:robot.gripper(a,1)
    if move(robot,'contact',a,w,q,True):
        robot.preclose_servo(a,w.tolist(),q,max_steps=8);robot.steady_close(a);closed=True
        if robot.opening(a)>.002:
            clear=high.copy();clear[2]=max(clear[2],z+.27)
            if (move(robot,'lift',a,clear,q,True) or move(robot,'lift',a,high,q,True)) and robot.opening(a)>.002:
                tried=[]
                for _,p,qd,rr,target in dest:
                    if any(np.linalg.norm(p-v)<.006 and abs(np.dot(qd,qq))>.995 for v,qq in tried):continue
                    tried.append((p,qd))
                    if move(robot,'transport',a,p,qd,True):
                        lower=p-[0.,0.,.024 if stage else .021];settled=move(robot,'settle_over_goal',a,lower,qd,True);held=robot.opening(a)>.0015;robot.gripper(a,1);closed=False
                        if held:predict(t,r,tcp,rr,lower if settled else p,z,stage);out='stage' if stage else 'place'
                        move(robot,'clear_rim',a,p+[0,0,.017],qd);break
                    if len(tried)>=13:break
    if closed:
        if robot.opening(a)>.005:move(robot,'recover_above_source',a,high,q,True)
        robot.gripper(a,1);move(robot,'clear_source',a,high,q)
    robot.retreat_home(a);return out

def policy(robot,memory):
    obs=robot.observe_3d();z=float(obs['z_table']);bs=[];ts=[]
    for o in obs['instances']:
        if o['category']=='basket':bs.append(basket(o))
        else:merge(ts,make(o['category'],points(o['cloud']),z),True)
    scan(robot,ts,bs,z,0);locks={};scanned=0
    for turn in range(64):
        if robot.remaining_steps()<51:break
        for t in ts:t['vis']=0
        observe(robot,ts,bs,z);classify(ts);goals=assign(ts,bs,locks);choices=[]
        for t in ts:
            c=t['cat']
            if c not in goals or t['bad']>=2 or t['n']>=5:continue
            b=bs[goals[c]]
            if inside(t['xy'],b):continue
            if t['placed'] and not t['vis']:continue
            stage=(b[0][0]*t['xy'][0]<-.035);dist=np.linalg.norm(t['xy']-b[0]);nb=sum(v['cat']==c and not inside(v['xy'],b) for v in ts);rank=.48*t['n']+.24*stage+.10*(not t['vis'])+.28*t['bad']+.042*nb+dist-.25*t.get('transfer',False)
            choices.append((rank,t,b))
        if not choices:
            if scanned>=2 or robot.remaining_steps()<115:break
            scanned+=1;scan(robot,ts,bs,z,scanned)
            for t in ts:
                if t['bad'] and t['vis']:t['bad']=max(0,t['bad']-1)
            continue
        _,t,b=min(choices,key=lambda v:v[0]);c=t['cat'];out=execute(robot,t,b,bs,ts,z)
        if out=='place':locks[c]=goals[c]
        elif out!='stage':t['n']+=1;t['bad']+=int(out=='reject')
    for a in ARMS:
        if robot.remaining_steps()<10:break
        if robot.opening(a)<.82:robot.gripper(a,1)
        state=robot.observe_3d()['state']
        if np.max(np.abs(np.asarray(state[a+'_arm_joint_state'])-state['initial'][a]))>.09:robot.retreat_home(a)
    return 'program_complete'
