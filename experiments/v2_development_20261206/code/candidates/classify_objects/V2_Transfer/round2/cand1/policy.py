import math
import itertools
import numpy as np
from collections import defaultdict

ARMS=('left','right')
L=.145

def unit(v):
    v=np.asarray(v,float);return v/max(1e-12,np.linalg.norm(v))

def matrix(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])

def quat(r):
    a,b,c,d,e,f,g,h,i=r.flatten();t=[1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]
    rows=[[t[0],h-f,c-g,d-b],[h-f,t[1],b+d,c+g],[c-g,b+d,t[2],f+h],[d-b,c+g,f+h,t[3]]]
    return unit(rows[int(np.argmax(t))]).tolist()

def sgn(a):return -1 if a=='left' else 1

def base(a):return matrix([.613,-.3593,.6163,.3392] if a=='left' else [.3814,-.6197,.3785,.572])

def frame(x,y):
    x=unit(x);y=unit(y-x*np.dot(x,y));return np.column_stack((x,y,np.cross(x,y)))

def cloud(raw):
    p=np.asarray(raw,float)
    if p.ndim<2 or p.shape[-1]<3:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];return p[np.isfinite(p).all(axis=1)]

def basket(o):
    p=cloud(o['cloud']);xy=np.array(o['p'][:2]);d=np.array([.251,.162]);rim=float(o['p'][2])+.036
    if len(p)>12:
        lo,hi=np.percentile(p,[.35,99.65],axis=0);width=hi[:2]-lo[:2];xy=np.where(width>[.178,.120],(lo[:2]+hi[:2])/2,xy);d=np.where(width>[.178,.12],np.clip(width,[.20,.13],[.285,.195]),d);rim=hi[2]
    return xy,d,rim

def inside(x,b):return np.all(np.abs(x-b[0])<b[1]/2-.008)

def geom(p,z):
    if len(p)>2500:p=p[::int(math.ceil(len(p)/2500))]
    c=p[:,:2].mean(axis=0);_,e=np.linalg.eigh((p[:,:2]-c).T@(p[:,:2]-c));u=(p[:,:2]-c)@e;l,h=np.percentile(u,[1.5,98.5],axis=0);ctr=c+e@((l+h)/2);d=np.maximum([.005,.009,.004],np.r_[h-l,np.percentile(p[:,2],95)-z]);return dict(p=p,xy=ctr,e=e,u=(p[:,:2]-ctr)@e,d=d)

def item(p,z,cat=None):
    if len(p)<5:return None
    g=geom(p,z);g.update(cat=cat,label=cat,done=False,n=0,fail=0,head=cat is not None,seen=True);return g

def refresh(t,v):
    for k in ('p','xy','e','u','d'):t[k]=v[k]
    if v['head']:t.update(cat=v['cat'],label=v['cat'],head=True)
    t['seen']=True

def update(obs,bs,ts,z):
    used=set()
    for o in obs['instances']:
        if o['category']=='basket':
            b=basket(o);ds=[np.linalg.norm(a[0]-b[0]) for a in bs]
            if ds and min(ds)<.11:bs[int(np.argmin(ds))]=b
            elif len(bs)<3:bs.append(b)
            continue
        v=item(cloud(o['cloud']),z,o['category'])
        if v is None:continue
        fits=[]
        for i,t in enumerate(ts):
            if i in used or (t['head'] and t['cat']!=v['cat']):continue
            d=np.linalg.norm(t['xy']-v['xy']);rad=.047 if not t['done'] else .061
            if d<rad:fits.append((d,i))
        if fits:
            i=min(fits)[1];refresh(ts[i],v)
        else:i=len(ts);ts.append(v)
        used.add(i)

def parts(robot,a,bs,z):
    w=robot.observe_wrist(a)
    if isinstance(w,dict):p=cloud(w.get('cloud',[]))
    elif isinstance(w,(tuple,list)) and len(w)==4:p=cloud(w[0])
    else:return []
    s=sgn(a);p=p[(s*p[:,0]>-.16)&(s*p[:,0]<.59)&(p[:,1]>-.36)&(p[:,1]<.036)&(p[:,2]<z+.14)&(p[:,2]>z-.032)]
    for c,d,h in bs:p=p[np.any(np.abs(p[:,:2]-c)>d/2+.003,axis=1)]
    floor=p[np.abs(p[:,2]-z)<.021,2];zz=z
    if len(floor)>50:
        vals,cnt=np.unique(np.round(floor/.001).astype(int),return_counts=True);zz=vals[np.argmax(cnt)]*.001
    p=p[(p[:,2]>zz+.0024)&(p[:,2]<zz+.121)]
    if len(p)<10:return []
    if len(p)>44000:p=p[::2]
    cells=defaultdict(list)
    for i,(x,y) in enumerate(np.floor(p[:,:2]/.007).astype(int)):cells[(x,y)].append(i)
    ans=[]
    while cells:
        k,ii=cells.popitem();stack=[k]
        while stack:
            x,y=stack.pop()
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    k=(x+dx,y+dy)
                    if k in cells:ii.extend(cells.pop(k));stack.append(k)
        if len(ii)<11:continue
        pc=p[ii];v=item(pc,z);d=v['d']
        if .020<d[1]<.212 and d[0]<.126 and d[2]<.116 and np.percentile(pc[:,2],10)<zz+.054:ans.append(v)
    return ans

def integrate(vs,ts):
    for v in sorted(vs,key=lambda a:-len(a['p'])):
        matches=[(np.linalg.norm(v['xy']-t['xy']),i) for i,t in enumerate(ts)]
        if matches and min(matches)[0]<.044:
            t=ts[min(matches)[1]]
            if not t['head'] and not t['done']:refresh(t,v)
        else:ts.append(v)

def feat(d):return np.log(d+np.array([.008,.012,.005]))

def fd(t,u):
    v=feat(t['d'])-feat(u['d']);return np.linalg.norm(v*[.85,1.12,.98])

def labels(ts,locked):
    # Constrained agglomeration. Named head observations and already-used basket labels anchor the clusters.
    groups=[]
    for t in ts:
        tag=t['cat'] if t['head'] else t['label'] if t['label'] in locked else None
        match=[g for g in groups if tag is not None and g[0]==tag]
        if match:match[0][1].append(t)
        else:groups.append([tag,[t]])
    while len(groups)>1:
        best=None
        for i,(a,x) in enumerate(groups):
            for j in range(i):
                b,y=groups[j]
                if a is not None and b is not None:continue
                vals=[fd(t,u) for t in x for u in y];score=min(vals)*.78+.22*np.mean(vals)
                if best is None or score<best[0]:best=(score,i,j)
        if best is None or (len(groups)<=3 and best[0]>.60):break
        _,i,j=best;a,x=groups.pop(i);b,y=groups[j];groups[j]=[a if a is not None else b,x+y]
    names=set(a for a,x in groups if a is not None);k=0
    for a,x in groups:
        if a is None:
            while 'shape'+str(k) in names:k+=1
            a='shape'+str(k);names.add(a)
        for t in x:t['label']=a

def assign(ts,bs,locked):
    cats=list(dict.fromkeys(t['label'] for t in ts));cats.sort(key=lambda c:(c not in locked,not any(t['head'] for t in ts if t['label']==c),-sum(t['label']==c for t in ts)));cats=cats[:len(bs)]
    best=None
    for ids in itertools.permutations(range(len(bs)),len(cats)):
        val=0.
        for c,i in zip(cats,ids):
            b=bs[i];bx=b[0][0];val+=50*(c in locked and locked[c]!=i)
            for t in ts:
                if t['label']!=c:continue
                x=t['xy'];val+=np.linalg.norm(x-b[0])+.96*(abs(bx)>.15 and x[0]*np.sign(bx)<-.105)-4*inside(x,b)
        if best is None or val<best[0]:best=(val,dict(zip(cats,ids)))
    return best[1] if best else {}

def sections(t,z):
    p=t['p'];e=t['e'];v=t['u'];a=v[:,1];b=v[:,0];lo,hi=np.percentile(a,[1,99]);out=[];n=t['n'];f0=(.50,.36,.65,.52,.27,.72)[n%6]
    for f in (f0,.5,.32,.67,.20,.80):
        at=lo+(hi-lo)*f;ids=np.where(abs(a-at)<max(.006,min(.016,.14*(hi-lo))))[0]
        if len(ids)<3:continue
        ids=ids[np.argsort(b[ids])];split=np.split(ids,np.where(np.diff(b[ids])>.012)[0]+1);opts=[ids]+(list(split) if len(split)>1 else [])
        for idx,sub in enumerate(opts):
            if len(sub)<3:continue
            l,h=np.percentile(b[sub],[3,97]);w=h-l;xy=t['xy']+e@np.array([(l+h)/2,at]);height=max(.005,np.percentile(p[sub,2],90)-z)
            loss=.047*abs(f-f0)+1.9*max(0.,w-.064)+.003*(idx>0)+.10*abs((l+h)/2)
            out.append((loss,xy,height))
    if not out:out.append((0.,t['xy'],t['d'][2]))
    sites=[]
    for v in sorted(out,key=lambda x:x[0]):
        if all(np.linalg.norm(v[1]-q[1])>.006 for q in sites):sites.append(v)
    return sites[:5]

def ik(bot,a,p,q):return bot.check_ik(a,p.tolist(),q,kinematic=True,details=True)

def rot(v,ang):
    c=math.cos(ang);s=math.sin(ang);return np.array([c*v[0]-s*v[1],s*v[0]+c*v[1]])

def picks(bot,t,a,z):
    bas=base(a);home=unit(bas[:2,1]);short=t['e'][:,0].copy();short*=1 if short@home>=0 else -1
    sites=sections(t,z);thin=t['d'][2]<.021;elong=t['d'][1]>1.38*t['d'][0];n=t['n'];s=sgn(a);out=[]
    pref=short if elong else home
    def options(level):
        if level==0:return [(pref,0.),(short,.002),(home,.005 if elong else 0.),(-short,.003),(rot(pref,.34),.003),(rot(pref,-.34),.003)]
        if level==1:return [(rot(pref,ang),.004+.001*abs(ang)) for ang in (.62,-.62,1.0,-1.0,2.65,-2.65,0.,math.pi)]
        return [(rot(home,ang),.008) for ang in (0.,.43,-.43,.86,-.86,1.4,-1.4,2.4,-2.4,math.pi)]
    for level in range(3):
        seen=set()
        for si,(loss,xy,h) in enumerate(sites[:(3 if level!=1 else 2)]):
            if thin:
                h0=(.0135,.009,.018,.0065,.021,.010)[n%6];zs=[h0,.019 if h0<.016 else .011] if level<2 else [.023,.006,.016]
            else:
                h0=min(.057,max(.011,h*(.54,.44,.64,.38)[n%4]));zs=[h0] if level<2 else [h0+.009,max(.009,h0-.007)]
            for j2,pen in options(level):
                along=np.array([-j2[1],j2[0]]);toward=unit(xy-np.array([s*.31,-.54]));along*=1 if along@toward>=0 else -1
                if level==0:leans=[(np.zeros(2),0),(along,.23),(toward,.35)]
                elif level==1:leans=[(along,.44),(toward,.55),(along,0.),(-along,.22)]
                else:leans=[(toward,.74),(along,.67),(toward,.30),(along,0.)]
                for horiz,ang in leans:
                    direct=np.r_[horiz*math.sin(ang),-math.cos(ang)];r=frame(direct,np.r_[j2,0.]);q=quat(r)
                    for iz,dz in enumerate(zs):
                        tcp=np.r_[xy,z+dz];w=tcp-L*direct;key=tuple(np.round(np.r_[w,q],4))
                        if key in seen:continue
                        seen.add(key);ck=ik(bot,a,w,q)
                        if not ck['ok']:continue
                        high=w.copy();high[2]+=max(.079,min(.108,1.022-w[2]));high[:2]-=.022*direct[:2]
                        if not ik(bot,a,high,q)['ok']:
                            high=w-.061*direct
                            if not ik(bot,a,high,q)['ok']:continue
                        score=loss+pen+.0025*iz+.002*ang+.001*min(ck['joint_cost'],9)+(.014 if thin else .004)*abs(r[2,1])
                        out.append((score,w,q,high,r,tcp))
                if len(out)>=9:break
            if len(out)>=5 or (out and si>=1):break
        if out:break
    return sorted(out,key=lambda v:v[0])

def places(bot,a,t,r,tcp,b,stage,z,ts):
    xy,d,rim=b;s=sgn(a);long=t['d'][1]>.112 and t['d'][1]>2.1*t['d'][0];local=r.T@np.r_[np.clip(t['xy']-tcp[:2],-.068,.068),0.];axis=r.T@np.r_[t['e'][:,1],0.]
    count=sum(u['done'] and inside(u['xy'],b) for u in ts)
    if stage:
        sites=[np.array([x*s,y]) for x in (-.04,-.005,.028) for y in (-.207,-.156,-.248)];xy=max(sites,key=lambda p:min([np.linalg.norm(p-u['xy']) for u in ts if u is not t and not u['done']]+[.20]));xy=xy.copy();zdrop=z+.057
    else:
        xy=xy+np.array([(0 if long else (-.028,.029,0.)[count%3])+(s*.012 if abs(xy[0])<.12 else 0.),(.009,-.008,0.)[count%3]]);zdrop=max(z+.124,min(z+.15,rim+.054))
    out=[];j=unit(np.r_[r[:2,1],0.]);basej=unit(np.r_[base(a)[:2,1],0.]);jy=np.array([0.,1. if j[1]>=0 else -1.,0.]);jaws=[jy,-jy,j,basej,np.array([1.,0.,0.])] if long and not stage else [j,basej,jy,-jy,-j]
    for ix,(tx,ty) in enumerate(((0,0),(.024*s,-.012),(.045*s,-.019))):
        center=xy+[tx,ty];med=.66 if abs(center[0])<.15 else .16
        for ti,ang in enumerate((.54,.78,.31,.96,0.)):
            direct=np.r_[unit([-s*med,1.])*math.sin(ang),-math.cos(ang)]
            for k,jaw in enumerate(jaws):
                rr=frame(direct,jaw);q=quat(rr);p=np.r_[center,zdrop]-rr@local-L*direct;ck=ik(bot,a,p,q)
                if not ck['ok']:continue
                cost=.020*ix+.0018*ti+.002*k+.004*(1-r[:,1]@rr[:,1])+.0011*min(ck['joint_cost'],10.)
                if long and not stage:cost+=.036*abs((rr@axis)[1])
                out.append((cost,p,q,center,rr))
        if len(out)>=3:break
    return sorted(out,key=lambda v:v[0])

def move(bot,phase,a,p,q,slow=False):return bot.move(phase,a,np.asarray(p).tolist(),q,slow=slow)

def park(bot,away):
    if away[0] and bot.remaining_steps()>6:bot.retreat_home(away[0])
    away[0]=None

def execute(bot,t,b,z,ts,away):
    x=t['xy'][0];bx=b[0][0];ps='left' if x<0 else 'right';ds='left' if bx<0 else 'right';primary=ds if abs(bx)>.15 else ps;cache={};chosen=None
    for stage in (False,True):
        if stage and (abs(x)<.065 or abs(bx)<.145):break
        for a in (primary,ARMS[1-ARMS.index(primary)]):
            if x*sgn(a)<-.205 or (stage and a==ds) or (not stage and abs(bx)>.17 and a!=ds):continue
            if a not in cache:cache[a]=picks(bot,t,a,z)
            for _,w,q,high,r,tcp in cache[a][:5]:
                dest=places(bot,a,t,r,tcp,b,stage,z,ts)
                if not dest:continue
                if away[0]!=a:park(bot,away)
                if move(bot,'approach',a,high,q):chosen=(a,w,q,high,r,tcp,dest,stage);away[0]=a;break
            if chosen:break
        if chosen:break
    if not chosen:return 'reject'
    a,w,q,high,r,tcp,dest,stage=chosen;closed=False;result='miss'
    if bot.opening(a)<.9:bot.gripper(a,1)
    if move(bot,'contact',a,w,q,True):
        bot.preclose_servo(a,w.tolist(),q,max_steps=7);bot.steady_close(a);closed=True
        if bot.opening(a)>.002:
            clear=high.copy();clear[2]=max(clear[2],1.043)
            if (move(bot,'lift',a,clear,q,True) or move(bot,'lift',a,high,q,True)) and bot.opening(a)>.002:
                attempted=[]
                for _,p,qd,center,rr in dest:
                    if any(np.linalg.norm(p-v)<.006 and abs(np.dot(qd,u))>.993 for v,u in attempted):continue
                    attempted.append((p,qd))
                    if move(bot,'transport',a,p,qd,True):
                        low=p-[0,0,.027 if not stage else .033];move(bot,'settle_over_goal',a,low,qd,True);bot.gripper(a,1);closed=False
                        rel=t['p']-np.r_[t['xy'],z];pc=rel@(rr@r.T).T;pc[:,:2]+=center;pc[:,2]+=z-np.percentile(pc[:,2],2);t.update(geom(pc,z));t['done']=not stage;t['seen']=False
                        move(bot,'clear_rim',a,p+[0,0,.024],qd);result='stage' if stage else 'place';break
                    if len(attempted)>=9:break
    if closed:
        if bot.opening(a)>.008:move(bot,'recover_above_source',a,high,q,True)
        bot.gripper(a,1);move(bot,'clear_source',a,high,q)
    if result!='place':park(bot,away)
    return result

def survey(bot,bs,ts,z,arms,second=False):
    vs=[]
    for a in arms:
        if bot.remaining_steps()<64:break
        q=quat(base(a));x=.316 if second else .350;y=-.154 if second else -.17
        if move(bot,'survey',a,[sgn(a)*x,y,1.126],q) or move(bot,'survey',a,[sgn(a)*x,y,1.098],q):
            vs.extend(parts(bot,a,bs,z));update(bot.observe_3d(reobserve=True),bs,ts,z);bot.retreat_home(a)
    integrate(vs,ts)

def policy(robot,memory):
    ob=robot.observe_3d();z=float(ob['z_table']);ts=[];bs=[];update(ob,bs,ts,z);survey(robot,bs,ts,z,ARMS);locked={};away=[None];rescans=0
    for turn in range(46):
        if robot.remaining_steps()<45:break
        for t in ts:t['seen']=False
        update(robot.observe_3d(reobserve=True),bs,ts,z);labels(ts,locked);mapping=assign(ts,bs,locked);opts=[]
        for t in ts:
            c=t['label']
            if c not in mapping:continue
            b=bs[mapping[c]]
            if inside(t['xy'],b):continue
            if t['done'] and t['seen']:t['done']=False
            if t['done'] or t['fail']>=5:continue
            x=t['xy'][0];bx=b[0][0];pending=sum(u['label']==c and not u['done'] and not inside(u['xy'],b) for u in ts);side='left' if (bx if abs(bx)>.15 else x)<0 else 'right'
            rank=.42*t['fail']+.56*(abs(bx)>.16 and x*np.sign(bx)<-.125)+.055*(not t['seen'])+.07*(away[0] is not None and away[0]!=side)+.044*pending+np.linalg.norm(t['xy']-b[0])+.048*(t['d'][2]<.020)
            opts.append((rank,t,b,mapping[c]))
        if not opts:
            if rescans or robot.remaining_steps()<93:break
            park(robot,away);survey(robot,bs,ts,z,ARMS,True);rescans+=1;continue
        _,t,b,idx=min(opts,key=lambda v:v[0]);c=t['label'];result=execute(robot,t,b,z,ts,away);t['n']+=1
        if result=='place':locked[c]=idx;t['fail']=0
        elif result=='stage':t['fail']=0
        else:t['fail']+=2 if result=='reject' else 1
    park(robot,away)
    return 'program_complete'
