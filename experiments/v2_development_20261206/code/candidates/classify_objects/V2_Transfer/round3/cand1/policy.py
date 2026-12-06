import math
import itertools
import numpy as np
from collections import defaultdict

ARMS=('left','right')
L=.145

def unit(v):
    v=np.asarray(v,float);return v/max(1.e-10,np.linalg.norm(v))

def mat(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])

def quat(r):
    a,b,c,d,e,f,g,h,i=r.flatten();t=[1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]
    rows=[[t[0],h-f,c-g,d-b],[h-f,t[1],b+d,c+g],[c-g,b+d,t[2],f+h],[d-b,c+g,f+h,t[3]]]
    return unit(rows[int(np.argmax(t))]).tolist()

def base(a):return mat([.613,-.3593,.6163,.3392] if a=='left' else [.3814,-.6197,.3785,.572])
def sign(a):return -1 if a=='left' else 1
def frame(x,y):
    x=unit(x);y=unit(y-x*np.dot(x,y));return np.column_stack((x,y,np.cross(x,y)))
def rot(v,a):return np.array([math.cos(a)*v[0]-math.sin(a)*v[1],math.sin(a)*v[0]+math.cos(a)*v[1]])
def cloud(raw):
    p=np.asarray(raw,float)
    if p.ndim<2 or p.shape[-1]<3:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];return p[np.isfinite(p).all(axis=1)]
def norm(v):return np.linalg.norm(v)
def move(bot,k,a,p,q,slow=False):return bot.move(k,a,np.asarray(p).tolist(),q,slow=slow)
def ik(bot,a,p,q):return bot.check_ik(a,p.tolist(),q,kinematic=True,details=True)

def basket(o):
    p=cloud(o['cloud']);xy=np.array(o['p'][:2]);d=np.array([.251,.162]);h=o['p'][2]+.036
    if len(p)>12:
        lo,hi=np.percentile(p,[.35,99.65],axis=0);w=hi[:2]-lo[:2];good=w>[.178,.12];xy=np.where(good,(lo[:2]+hi[:2])/2,xy);d=np.where(good,np.clip(w,[.20,.13],[.285,.195]),d);h=hi[2]
    return xy,d,h

def inside(x,b):return np.all(np.abs(x-b[0])<b[1]*.5-.006)

def geom(p,z):
    if len(p)>2600:p=p[::int(math.ceil(len(p)/2600))]
    c=p[:,:2].mean(axis=0);s=p[:,:2]-c;_,e=np.linalg.eigh(s.T@s);u=s@e;lo,hi=np.percentile(u,[1.2,98.8],axis=0);xy=c+e@((hi+lo)/2);d=np.maximum([.004,.008,.0035],np.r_[hi-lo,np.percentile(p[:,2],96)-z])
    return dict(p=p,xy=xy,d=d,e=e,u=(p[:,:2]-xy)@e)

def item(p,z,cat=None):
    if len(p)<5:return None
    v=geom(p,z);v.update(cat=cat,sig=v['d'].copy(),label=cat,placed=None,fail=0,n=0,hidden=False,seen=cat is not None,floor=z,staged=False);return v

def refresh(t,v):
    t.update({k:v[k] for k in ('xy','p','d','u','e','floor')});t['hidden']=False
    if v['cat'] is not None:t['cat']=v['cat'];t['seen']=True
    if t['placed'] is None and not t['staged']:t['sig']=v['sig'].copy()

def update(ob,bs,ts,z):
    used=set()
    for o in ob['instances']:
        if o['category']=='basket':
            b=basket(o);ds=[norm(a[0]-b[0]) for a in bs]
            if ds and min(ds)<.115:bs[int(np.argmin(ds))]=b
            elif len(bs)<3:bs.append(b)
            continue
        v=item(cloud(o['cloud']),z,o['category'])
        if v is None:continue
        opts=[]
        for i,t in enumerate(ts):
            if i in used or t['cat'] not in (None,v['cat']):continue
            dd=norm(v['xy']-t['xy']);rad=.065 if t['staged'] or t['placed'] is not None else .049
            if dd<rad:opts.append((dd+.004*(t['cat'] is None),i))
        if opts:
            i=min(opts)[1];t=ts[i];refresh(t,v)
            if t['placed'] is not None and not inside(t['xy'],bs[t['placed']]):t['placed']=None
        else:i=len(ts);ts.append(v)
        used.add(i)

def wrist(bot,a,bs,z,focus=None,cap=None):
    w=bot.observe_wrist(a);p=cloud(w.get('cloud',[]) if isinstance(w,dict) else w[0]);s=sign(a)
    p=p[(abs(p[:,0])<.605)&(p[:,1]>-.53)&(p[:,1]<.16)&(p[:,2]<z+.16)&(p[:,2]>z-.03)]
    if focus is not None:p=p[np.all(abs(p[:,:2]-focus)<[.151,.142],axis=1)]
    for c,d,h in bs:p=p[np.any(abs(p[:,:2]-c)>d/2+.0015,axis=1)]
    f=p[np.abs(p[:,2]-z)<.014,2];zz=z
    if len(f)>75:
        vals,cnt=np.unique(np.round(f/.001).astype(int),return_counts=True);zz=vals[np.argmax(cnt)]*.001
        if abs(zz-z)>.008:zz=z
    table=p[abs(p[:,2]-zz)<.0018,:2];p=p[(p[:,2]>zz+.0020)&(p[:,2]<zz+(.128 if cap is None else cap))];ans=[]
    if len(p)<9:return ans,table
    if len(p)>50000:p=p[::2]
    cells=defaultdict(list)
    for i,(x,y) in enumerate(np.floor(p[:,:2]/.0055).astype(int)):cells[(x,y)].append(i)
    while cells:
        k,ids=cells.popitem();stack=[k]
        while stack:
            x,y=stack.pop()
            for dx in (-1,0,1):
                for dy in (-1,0,1):
                    key=(x+dx,y+dy)
                    if key in cells:ids.extend(cells.pop(key));stack.append(key)
        if len(ids)<10:continue
        pc=p[ids];v=item(pc,zz);d=v['d']
        if .016<d[1]<.219 and d[0]<.13 and d[2]<.123 and np.percentile(pc[:,2],8)<zz+.051:ans.append(v)
    return ans,table

def distance(t,v):
    a=np.log((t['sig']+[.009,.014,.006])/(v['sig']+[.009,.014,.006]));return norm(a*[.9,1.15,1.])

def covered(t,table):
    if len(table)<15:return False
    return np.count_nonzero(np.sum((table-t['xy'])**2,axis=1)<.020**2)>17

def integrate(vs,table,ts):
    used=set()
    for v in sorted(vs,key=lambda v:-len(v['p'])):
        opts=[]
        for i,t in enumerate(ts):
            if i in used or t['placed'] is not None:continue
            dd=norm(v['xy']-t['xy']);rad=.072 if t['staged'] or t['fail'] else .046
            if dd<rad:opts.append((dd+.011*min(3.,distance(t,v)),i))
        if opts:
            i=min(opts)[1];t=ts[i]
            if not t['seen'] or t['cat'] is None or t['fail']:refresh(t,v)
            t['hidden']=False
        else:i=len(ts);ts.append(v)
        used.add(i)
    for i,t in enumerate(ts):
        if i not in used and not t['seen'] and t['placed'] is None and covered(t,table) and all(norm(t['xy']-v['xy'])>.057 for v in vs):t['hidden']=True

def labels(ts):
    gs=[]
    for t in ts:
        tag=t['cat'];matches=[g for g in gs if tag is not None and g[0]==tag]
        if matches:matches[0][1].append(t)
        else:gs.append([tag,[t]])
    while len(gs)>1:
        best=None
        for i,(a,x) in enumerate(gs):
            for j in range(i):
                b,y=gs[j]
                if a is not None and b is not None:continue
                ds=[distance(t,v) for t in x for v in y];val=.76*min(ds)+.24*np.mean(ds)
                if best is None or val<best[0]:best=(val,i,j)
        if best is None or (len(gs)<=3 and best[0]>.61):break
        _,i,j=best;a,x=gs.pop(i);b,y=gs[j];gs[j]=[a if a is not None else b,x+y]
    for k,(a,vs) in enumerate(gs):
        for t in vs:t['label']=a if a is not None else 'shape'+str(k)

def assign(ts,bs):
    cats=list(dict.fromkeys(t['label'] for t in ts));cats.sort(key=lambda c:-sum(t['label']==c for t in ts));cats=cats[:len(bs)];best=None
    for ids in itertools.permutations(range(len(bs)),len(cats)):
        loss=0.
        for c,i in zip(cats,ids):
            b=bs[i];bx=b[0][0]
            for t in ts:
                if t['label']!=c:continue
                x=t['xy'];wrong=abs(bx)>.15 and x[0]*np.sign(bx)<-.075;loss+=norm(x-b[0])+wrong*(.68+1.3*abs(x[0]))-5*inside(x,b)-4*(t['placed']==i)
        if best is None or loss<best[0]:best=(loss,dict(zip(cats,ids)))
    return best[1]

def sites(t):
    e=t['e'];v=t['u'];p=t['p'];a=v[:,1];b=v[:,0];z=t['floor'];lo,hi=np.percentile(a,[1,99]);out=[];f0=(.50,.37,.64,.47,.28,.73)[t['n']%6]
    for f in (f0,.5,.36,.65,.23,.77):
        at=lo+(hi-lo)*f;ids=np.where(abs(a-at)<max(.005,min(.015,.14*(hi-lo))))[0]
        if len(ids)<3:continue
        ids=ids[np.argsort(b[ids])];parts=np.split(ids,np.where(np.diff(b[ids])>.012)[0]+1)
        for k,sub in enumerate([ids]+(list(parts) if len(parts)>1 else [])):
            if len(sub)<3:continue
            l,h=np.percentile(b[sub],[3,97]);w=h-l;xy=t['xy']+e@[(l+h)/2,at];hei=max(.004,np.percentile(p[sub,2],93)-z);cost=.045*abs(f-f0)+1.8*max(0.,w-.062)+.002*k+.12*abs(l+h)/2
            out.append((cost,xy,hei))
    ans=[]
    for cand in sorted(out,key=lambda c:c[0]):
        if all(norm(cand[1]-u[1])>.006 for u in ans):ans.append(cand)
    return ans[:4] or [(0.,t['xy'],t['d'][2])]

def picks(bot,t,a):
    loc=sites(t);home=unit(base(a)[:2,1]);short=t['e'][:,0].copy();short*=1 if short@home>=0 else -1;n=t['n'];d=t['d'];elong=d[1]>1.42*d[0];thin=d[2]<.022 or (d[0]<.020 and elong);pref=short if elong or d[0]>.057 else home;s=sign(a);out=[];tested=set();z=t['floor']
    for level in range(3):
        if level==0:js=[pref,rot(pref,.22),rot(pref,-.22),-pref,short,home]
        elif level==1:js=[rot(short,k) for k in (.42,-.42,.7,-.7,2.72,-2.72)]+[home,-home]
        else:js=[rot(home,k) for k in (0,.48,-.48,1.,-1.,1.55,-1.55,2.6,-2.6,math.pi)]
        for si,(loss,xy,h) in enumerate(loc[:3]):
            if thin:dz=(.0108,.008,.014,.0065,.017,.010)[n%6];zs=[dz] if level<2 else [dz,.019,.007]
            else:dz=np.clip(h*(.51,.43,.59,.37)[n%4],.010,.060);zs=[dz] if level<2 else [dz+.009,max(.008,dz-.007)]
            toward=unit(xy-[s*.31,-.54]);start=len(out)
            for j in js:
                along=np.array([-j[1],j[0]]);along*=1 if along@toward>=0 else -1
                leans=[(along,0.),(along,.24),(along,.41),(toward,.35)] if level==0 else [(along,.48),(toward,.58),(along,0.),(-along,.29),(along,.70)] if level==1 else [(toward,.75),(along,.64),(toward,.31),(along,.05)]
                for hv,ang in leans:
                    direct=np.r_[hv*math.sin(ang),-math.cos(ang)];r=frame(direct,np.r_[j,0.]);q=quat(r)
                    for iz,dd in enumerate(zs):
                        tcp=np.r_[xy,z+dd];w=tcp-L*direct;key=tuple(np.round(np.r_[w,q],4))
                        if key in tested:continue
                        tested.add(key);ck=ik(bot,a,w,q)
                        if not ck['ok']:continue
                        high=w.copy();high[2]+=np.clip(1.023-w[2],.067,.107);high[:2]-=.013*direct[:2]
                        if not ik(bot,a,high,q)['ok']:
                            high=w-.067*direct
                            if not ik(bot,a,high,q)['ok']:continue
                        pen=.0017*ang+.0011*min(ck['joint_cost'],10)+.003*iz+(.034 if thin else .010)*abs(r[2,1]);pen+=(.036 if thin else .015)*(1-abs(j@short)) if elong else .002*(1-abs(j@home));out.append((loss+pen,w,q,high,r,tcp))
                if len(out)-start>=12:break
            if len(out)>=6 or (out and si>=1):break
        if out:break
    return sorted(out,key=lambda c:c[0])

def places(bot,a,t,r,tcp,b,stage,z,ts):
    xy,d,rim=b;s=sign(a);long=t['d'][1]>.100 and t['d'][1]>2.25*t['d'][0];local=r.T@np.r_[np.clip(t['xy']-tcp[:2],-.080,.080),0.];axis=r.T@np.r_[t['e'][:,1],0.];count=sum(u['placed'] is not None and inside(u['xy'],b) for u in ts)
    if stage:
        opts=[np.array([x*s,y]) for x in (-.026,.002,.028) for y in (-.198,-.237,-.161)];xy=max(opts,key=lambda v:min([norm(v-u['xy']) for u in ts if u is not t and not u['hidden']]+[.18]));release=z+np.clip(tcp[2]-t['floor']+.018,.026,.065)
    else:
        xy=xy+[(0 if long else (-.025,.027,.0)[count%3])+(.008*s if abs(xy[0])<.13 else 0.),(.006,-.002,.003)[count%3]];release=max(z+.090,rim+.019+min(.031,.38*t['d'][2]))
    j=unit(np.r_[r[:2,1],0.]);hj=unit(np.r_[base(a)[:2,1],0.]);jy=np.array([0.,1. if j[1]>=0 else -1.,0.]);jaws=[jy,-jy,j,hj,unit(j+.8*jy)] if long and not stage else [j,hj,jy,-jy,-j];out=[]
    for ix,(tx,ty) in enumerate(((0.,0.),(.019*s,-.009),(.038*s,-.015),(.055*s,-.023))):
        c=xy+[tx,ty];med=.72 if s*c[0]<.16 else .16
        for ti,ang in enumerate((.51,.75,.30,.94,.0)):
            direct=np.r_[unit([-s*med,1.])*math.sin(ang),-math.cos(ang)]
            for k,jaw in enumerate(jaws):
                rr=frame(direct,jaw);q=quat(rr);low=np.r_[c,release]-rr@local-L*direct;p=low+[0.,0.,.028 if stage else .025];ck=ik(bot,a,p,q)
                if not ck['ok']:continue
                cost=.012*ix+.0017*ti+.0014*k+.005*(1-r[:,1]@rr[:,1])+.0009*min(ck['joint_cost'],10.)
                if long and not stage:cost+=.048*abs((rr@axis)[1])
                if stage:cost+=.004*(1-np.dot(r[:,0],rr[:,0]))
                out.append((cost,p,q,c,rr,low))
        if len(out)>=4:break
    return sorted(out,key=lambda c:c[0])

def park(bot,away):
    if away[0] and bot.remaining_steps()>5:bot.retreat_home(away[0])
    away[0]=None

def localize(bot,a,t,ts,bs,z,after=False):
    vs,table=wrist(bot,a,bs,z,t['xy'],min(.118,max(t['d'][2]+.020,.029)))
    matches=[]
    for v in vs:
        dd=norm(v['xy']-t['xy']);fd=distance(t,v)
        if dd>(.095 if t['staged'] or after else .066):continue
        if dd>.029 and any(norm(v['xy']-u['xy'])<dd-.012 for u in ts if u is not t and not u['hidden'] and u['placed'] is None):continue
        if fd>1.32 and dd>.032:continue
        matches.append((dd+.021*fd,v))
    if matches:
        v=min(matches,key=lambda c:c[0])[1];dd=norm(v['xy']-t['xy']);align=abs(v['e'][:,1]@t['e'][:,1]);changed=dd>.004 or (align<.988 and t['d'][1]>1.55*t['d'][0]) or abs(t['d'][2]-v['d'][2])>.007
        if v['d'][1]>.66*t['d'][1] or not t['seen'] or after:
            refresh(t,v);return 'new' if changed else 'ok'
        return 'ok'
    if covered(t,table) and (not t['seen'] or t['fail'] or after) and not any(norm(t['xy']-v['xy'])<.042 for v in vs):
        t['hidden']=True;return 'empty'
    return 'ok'

def execute(bot,t,idx,bs,z,ts,away):
    b=bs[idx];x=t['xy'][0];bx=b[0][0];ds='left' if bx<0 else 'right';ps='left' if x<0 else 'right';primary=ds if abs(bx)>.15 else ps;chosen=None;cache={};bad=[]
    for stage in (False,True):
        if stage and (abs(x)<.061 or abs(bx)<.145):break
        for a in (primary,ARMS[1-ARMS.index(primary)]):
            if x*sign(a)<-.20 or (stage and a==ds):continue
            if not stage and abs(bx)>.17 and a!=ds:continue
            if away[0] is not None and away[0]!=a:park(bot,away)
            if a not in cache:cache[a]=picks(bot,t,a)
            for _,w,q,high,r,tcp in cache[a][:10]:
                if any(aa==a and norm(h-high)<.008 and abs(np.dot(qq,q))>.989 for aa,h,qq in bad):continue
                dest=places(bot,a,t,r,tcp,b,stage,z,ts)
                if not dest:continue
                ok=move(bot,'approach',a,high,q)
                if not ok and away[0]==a:
                    park(bot,away);ok=move(bot,'approach',a,high,q)
                if not ok:
                    bad.append((a,high,q));continue
                away[0]=a;chosen=(a,w,q,high,r,tcp,dest,stage);break
            if chosen:break
        if chosen:break
    if not chosen:return 'reject'
    a,w,q,high,r,tcp,dest,stage=chosen
    if bot.opening(a)<.9:bot.gripper(a,1)
    change=localize(bot,a,t,ts,bs,z)
    if change=='empty':return 'stale'
    if change=='new':
        new=picks(bot,t,a)
        for _,w2,q2,h2,r2,tcp2 in new[:7]:
            ds2=places(bot,a,t,r2,tcp2,b,stage,z,ts)
            if not ds2:continue
            if (abs(np.dot(q2,q))<.965 or norm(h2-high)>.031) and not move(bot,'align_above',a,h2,q2):continue
            w,q,high,r,tcp,dest=w2,q2,h2,r2,tcp2,ds2;break
    if not move(bot,'contact',a,w,q,True):return 'miss'
    bot.preclose_servo(a,w.tolist(),q,max_steps=7);bot.steady_close(a);loaded=bot.opening(a)>.0018
    if loaded:
        clear=high.copy();clear[2]=max(high[2],1.041);loaded=(move(bot,'lift',a,clear,q,True) or move(bot,'lift',a,high,q,True)) and bot.opening(a)>.0018
    if loaded:
        attempts=[]
        for _,p,qd,center,rr,low in dest:
            if any(norm(p-pp)<.007 and abs(np.dot(qq,qd))>.99 for pp,qq in attempts):continue
            attempts.append((p,qd))
            if move(bot,'transport',a,p,qd,True):
                held=bot.opening(a)>.0018
                if held:move(bot,'settle_over_goal',a,low,qd,True);held=bot.opening(a)>.0018
                bot.gripper(a,1);up=p.copy();up[2]+=.055 if stage else .027;move(bot,'clear_rim',a,up,qd)
                if held or not stage:
                    rel=t['p']-np.r_[t['xy'],t['floor']];pc=rel@(rr@r.T).T;pc[:,:2]+=center;pc[:,2]+=z-np.percentile(pc[:,2],2);t.update(geom(pc,z));t.update(placed=None if stage else idx,staged=stage,floor=z,seen=False,hidden=False)
                    if stage:localize(bot,a,t,ts,bs,z,True)
                    return 'stage' if stage else 'place'
                t['hidden']=True;return 'stale'
            if len(attempts)>=7:break
    if bot.opening(a)>.006:move(bot,'recover',a,high,q,True)
    bot.gripper(a,1);move(bot,'clear_source',a,high,q);localize(bot,a,t,ts,bs,z,True);return 'miss'

def survey(bot,bs,ts,z,away,k=0):
    park(bot,away)
    for a in ARMS:
        if bot.remaining_steps()<52:break
        s=sign(a);q=quat(base(a));xs=(.345,.278,.39,.16);ys=(-.172,-.202,-.238,-.244);x=xs[k%4];y=ys[k%4]
        ok=False
        for xx,yy,h in ((x,y,1.126),(x,y,1.087),(.30,-.215,1.09),(.36,-.225,1.063)):
            if move(bot,'survey',a,[s*xx,yy,h],q):ok=True;break
        if ok:
            for t in ts:t['seen']=False
            update(bot.observe_3d(reobserve=True),bs,ts,z);vs,table=wrist(bot,a,bs,z);integrate(vs,table,ts);bot.retreat_home(a)

def policy(robot,memory):
    ob=robot.observe_3d();z=float(ob['z_table']);ts=[];bs=[];away=[None];update(ob,bs,ts,z);survey(robot,bs,ts,z,away);rescans=0;dry=0
    for _ in range(65):
        if robot.remaining_steps()<32:break
        for t in ts:t['seen']=False
        update(robot.observe_3d(reobserve=True),bs,ts,z);active=[t for t in ts if not t['hidden']];labels(active);mapping=assign(active,bs);opts=[]
        for t in active:
            c=t['label']
            if c not in mapping:continue
            i=mapping[c];b=bs[i]
            if inside(t['xy'],b) or t['fail']>=5:continue
            x=t['xy'][0];bx=b[0][0];side='left' if (bx if abs(bx)>.15 else x)<0 else 'right';pending=sum(u['label']==c and not inside(u['xy'],b) for u in active)
            rank=.31*t['fail']+.55*(abs(bx)>.16 and x*np.sign(bx)<-.13)+.037*(not t['seen'])+.10*(away[0] is not None and away[0]!=side)+.045*pending+norm(t['xy']-b[0])-.28*t['staged']
            opts.append((rank,t,i))
        if not opts or (dry>=4 and rescans<2):
            if rescans>=4 or robot.remaining_steps()<52:break
            rescans+=1;dry=0;survey(robot,bs,ts,z,away,rescans)
            for t in ts:
                if not t['hidden'] and t['fail']>=4:t['fail']=2
            continue
        _,t,i=min(opts,key=lambda v:v[0]);result=execute(robot,t,i,bs,z,ts,away);t['n']+=1
        if result in ('place','stage'):dry=0;t['fail']=0
        else:
            dry+=1;t['fail']+=2 if result=='reject' else 1
            if result=='reject' or (result=='miss' and t['fail']%2==0):park(robot,away)
    park(robot,away);return 'program_complete'
