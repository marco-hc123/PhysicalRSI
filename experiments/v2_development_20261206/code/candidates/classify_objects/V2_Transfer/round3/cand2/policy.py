import itertools
import math
from collections import defaultdict
import numpy as np

ARMS=('left','right')
L=.145
UP=np.array([0.,0.,1.])

def sign(a):return -1 if a=='left' else 1

def unit(x):
    x=np.asarray(x,float);return x/max(1e-12,np.linalg.norm(x))

def mat(q):
    w,x,y,z=unit(q);return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])

def base(a):return mat([.613,-.3593,.6163,.3392] if a=='left' else [.3814,-.6197,.3785,.572])

def quat(r):
    a,b,c,d,e,f,g,h,i=r.flatten();v=[1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i];return unit([[v[0],h-f,c-g,d-b],[h-f,v[1],d+b,c+g],[c-g,b+d,v[2],h+f],[d-b,g+c,f+h,v[3]]][int(np.argmax(v))]).tolist()

def frame(d,j):
    d=unit(d);j=unit(j-d*(j@d));return np.column_stack((d,j,np.cross(d,j)))

def rot(j,a):return math.cos(a)*j+math.sin(a)*np.array([-j[1],j[0]])

def pts(raw):
    p=np.asarray(raw,float)
    if p.ndim<2 or p.shape[-1]<3:return np.empty((0,3))
    p=p.reshape(-1,p.shape[-1])[:,:3];return p[np.isfinite(p).all(axis=1)]

def basket(o):
    p=pts(o['cloud']);xy=np.asarray(o['p'][:2]);d=np.array([.251,.162]);rim=o['p'][2]+.036
    if len(p)>18:
        lo,hi=np.percentile(p,[.35,99.65],axis=0);dd=hi[:2]-lo[:2];ok=dd>[.178,.12];xy=np.where(ok,(lo[:2]+hi[:2])/2,xy);d=np.where(ok,np.clip(dd,[.20,.13],[.285,.195]),d);rim=hi[2]
    return xy,d,rim

def inside(x,b):return bool(np.all(abs(x-b[0])<b[1]/2-.008))

def geom(p,z):
    if len(p)>3200:p=p[::int(math.ceil(len(p)/3200))]
    c=p[:,:2].mean(axis=0);u=p[:,:2]-c;_,e=np.linalg.eigh(u.T@u);u=u@e;l,h=np.percentile(u,[1.5,98.5],axis=0);mid=(l+h)/2
    return dict(p=p,e=e,u=u-mid,xy=c+e@mid,d=np.maximum([.004,.006,.004],np.r_[h-l,np.percentile(p[:,2],95)-z]))

def track(g,cat):
    t=dict(g);t.update(key=cat,cat=cat,ref=g['d'].copy(),done=False,transfer=False,n=0,bad=0,vis=2 if cat is not None else 1,hist=[],ghost=0);return t

def head(ob,ts,bs,z):
    used=set()
    for o in ob['instances']:
        c=o['category'];p=pts(o['cloud'])
        if c=='basket':
            b=basket(o);ds=[np.linalg.norm(bb[0]-b[0]) for bb in bs]
            if ds and min(ds)<.112:bs[int(np.argmin(ds))]=b
            elif len(bs)<3:bs.append(b)
        elif len(p)>=4:
            g=geom(p,z);choices=[]
            for i,t in enumerate(ts):
                if i in used or (t['key'] is not None and t['key']!=c):continue
                d=np.linalg.norm(t['xy']-g['xy']);r=.071 if t['done'] or t['transfer'] else (.064 if t['n'] else .044)
                if d<r:choices.append((d+.003*(t['key'] is None),i))
            if choices:
                i=min(choices)[1];t=ts[i];t.update(g);t.update(key=c,cat=c,vis=2,ghost=0)
                if not t['done'] and not t['transfer']:t['ref']=g['d'].copy()
            else:i=len(ts);ts.append(track(g,c))
            used.add(i)

def world(robot,a,z):
    w=robot.observe_wrist(a)
    if isinstance(w,dict):raw=w.get('cloud',[]);ex=w.get('extrinsic_matrix')
    elif isinstance(w,(tuple,list)) and len(w)==4:raw=w[0];ex=w[3]
    else:return np.empty((0,3))
    p=pts(raw)
    if len(p)>230000:p=p[::2]
    def quality(x):return np.count_nonzero((abs(x[:,0])<.63)&(abs(x[:,1]+.13)<.32)&(abs(x[:,2]-z)<.015))
    if quality(p)<12 and ex is not None:
        m=np.asarray(ex,float)
        if m.shape==(4,4):
            r=m[:3,:3];v=m[:3,3];p=max((p,p@r.T+v,(p-v)@r),key=quality)
    return p

def parts(p,bs,z,local=None):
    p=p[(abs(p[:,0])<.575)&(p[:,1]>-.39)&(p[:,1]<.055)&(p[:,2]>z-.022)&(p[:,2]<z+.14)]
    if local is not None:p=p[np.linalg.norm(p[:,:2]-local['xy'],axis=1)<max(.088,local['d'][1]*.65+.04)]
    for c,d,h in bs:p=p[np.any(abs(p[:,:2]-c)>d/2+.001,axis=1)]
    floor=p[np.abs(p[:,2]-z)<.009];zz=z
    if len(floor)>45:
        v,k=np.unique(np.round(floor[:,2]*1000).astype(int),return_counts=True);zz=v[np.argmax(k)]*.001
    cap=.121 if local is None else min(.115,max(.027,local['d'][2]+.019))
    p=p[(p[:,2]>zz+.0020)&(p[:,2]<zz+cap)]
    if len(p)>55000:p=p[::2]
    cs=defaultdict(list)
    for i,k in enumerate(np.floor(p[:,:2]/.0065).astype(int)):cs[tuple(k)].append(i)
    out=[]
    while cs:
        key,ids=cs.popitem();st=[key]
        while st:
            x,y=st.pop()
            for dx,dy in ((1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1),(0,-1),(1,-1)):
                k=(x+dx,y+dy)
                if k in cs:ids.extend(cs.pop(k));st.append(k)
        if len(ids)<10:continue
        pc=p[ids];g=geom(pc,zz);w,l,h=g['d']
        if .018<l<.220 and w<.127 and h<.119 and np.percentile(pc[:,2],10)<zz+.054:out.append(g)
    return out,floor

def distance(x,y):return float(np.linalg.norm(x-y))

def survey(robot,ts,bs,z,arms,seq):
    for a in arms:
        if robot.remaining_steps()<55:break
        s=sign(a);x,y,h=[(.350,-.17,1.126),(.308,-.155,1.113),(.235,-.186,1.119)][min(seq,2)];q=quat(base(a))
        if not (robot.move('survey',a,[s*x,y,h],q) or robot.move('survey',a,[s*x,y,1.098],q)):
            robot.retreat_home(a);continue
        vals,floor=parts(world(robot,a,z),bs,z);head(robot.observe_3d(reobserve=True),ts,bs,z);used=set()
        for g in sorted(vals,key=lambda v:-len(v['p'])):
            if s*g['xy'][0]<-.16:continue
            ds=[(distance(t['xy'],g['xy']),i) for i,t in enumerate(ts) if i not in used]
            if ds and min(ds)[0]<.048:
                i=min(ds)[1];t=ts[i];t['ghost']=0
                if t['vis']!=2 and not t['done'] and (t['key'] is None or len(g['p'])>.45*len(t['p'])):
                    t.update(g);t['vis']=1
                    if not t['transfer']:t['ref']=g['d'].copy()
            else:i=len(ts);ts.append(track(g,None))
            used.add(i)
        for i,t in enumerate(ts):
            if i not in used and t['vis']!=2 and not t['done'] and t['n'] and np.count_nonzero(np.linalg.norm(floor[:,:2]-t['xy'],axis=1)<.021)>20:t['ghost']+=1
        robot.retreat_home(a)

def strip(d):return d[1]>.082 and d[1]>3*d[0] and d[2]<.034

def fd(t,u):
    x=t['ref'];y=u['ref'];k=np.array([.008,.012,.005]);return float(np.linalg.norm(np.log((x+k)/(y+k))*[.87,1.09,.98]))+.65*(strip(x)!=strip(y))

def classify(ts,locks):
    groups=[]
    for i,t in enumerate(ts):
        c=t['key'] if t['key'] is not None else t['cat'] if t['done'] and t['cat'] in locks else None
        same=[g for g in groups if c is not None and g[0]==c]
        if same:same[0][1].append(i)
        else:groups.append([c,[i]])
    while len(groups)>1:
        best=None
        for i,(a,x) in enumerate(groups):
            for j in range(i):
                b,y=groups[j]
                if a is not None and b is not None:continue
                vals=[fd(ts[k],ts[l]) for k in x for l in y];v=.83*min(vals)+.17*np.mean(vals)
                if best is None or v<best[0]:best=(v,i,j)
        if best is None or (len(groups)<=3 and best[0]>.76):break
        _,i,j=best;a,x=groups.pop(i);b,y=groups[j];groups[j]=[a if a is not None else b,x+y]
    for c,ids in groups:
        if c is None:c='shape_'+str(min(ids))
        for i in ids:ts[i]['cat']=c

def assign(ts,bs,locks):
    cats=list(dict.fromkeys(t['cat'] for t in ts));cats.sort(key=lambda c:(not any(t['key'] is not None for t in ts if t['cat']==c),c not in locks,-sum(t['cat']==c for t in ts)));cats=cats[:len(bs)];best=None
    for perm in itertools.permutations(range(len(bs)),len(cats)):
        loss=0.
        for c,i in zip(cats,perm):
            b=bs[i];s=np.sign(b[0][0]);loss+=12*(c in locks and locks[c]!=i)
            for t in ts:
                if t['cat']!=c:continue
                x=t['xy'];v=distance(x,b[0]);v-=6*inside(x,b)
                if abs(b[0][0])>.15:v+=1.45*np.clip((-.07-s*x[0])/.095,0.,1.)
                loss+=v*(.5 if t['ghost'] else 1.)
        if best is None or loss<best[0]:best=(loss,dict(zip(cats,perm)))
    return best[1] if best else {}

def sections(t,z):
    p=t['p'];a=t['u'][:,1];b=t['u'][:,0];e=t['e'];lo,hi=np.percentile(a,[1,99]);mid=(.50,.39,.64,.50,.30,.71,.42)[t['n']%7];out=[]
    for f in (mid,.5,.36,.66,.22,.78,.14,.86):
        at=lo+(hi-lo)*f;ids=np.flatnonzero(abs(a-at)<max(.0055,min(.016,.14*(hi-lo))))
        if len(ids)<3:continue
        ids=ids[np.argsort(b[ids])];spl=np.split(ids,np.flatnonzero(np.diff(b[ids])>.011)+1)
        for k,g in enumerate([ids]+(list(spl) if len(spl)>1 else [])):
            if len(g)<max(3,.10*len(ids)):continue
            l,r=np.percentile(b[g],[3,97]);w=r-l;ce=(l+r)/2;xy=t['xy']+e@[ce,at];h=max(.004,np.percentile(p[g,2],92)-z);loss=.050*abs(f-mid)+1.95*max(0.,w-.063)+.002*(k>0)+.12*abs(ce)+.18*max(0,.009-w)
            out.append((loss,xy,h))
    res=[]
    for v in sorted(out,key=lambda v:v[0]):
        if all(distance(v[1],u[1])>.006 for u in res):res.append(v)
    return res[:6] or [(0,t['xy'],t['d'][2])]

def move(bot,tag,a,w,q,slow=False):return bot.move(tag,a,np.asarray(w).tolist(),q,slow=slow)

def ik(bot,a,w,q):return bot.check_ik(a,w.tolist(),q,kinematic=True,details=True)

def picks(bot,t,a,z,bs,level):
    bas=base(a);s=sign(a);n=t['n'];small=t['d'][2]<.022 or strip(t['ref']);home=unit(bas[:2,1]);short=t['e'][:,0].copy();short*=1 if short@home>=0 else -1;pref=short if t['d'][1]>1.25*t['d'][0] else home;out=[];seen=set()
    for ix,(loss,xy,h) in enumerate(sections(t,z)[:3 if level==0 else 5]):
        near=min([np.linalg.norm(np.maximum(0,abs(xy-c)-d/2)) for c,d,rim in bs]+[1.])<.044
        radial=unit(xy-np.array([s*.31,-.53]));j0=pref
        if small and near and abs(pref[1])>.55:
            turn=(.69,.99,.43,-.86)[n%4];j0=rot(pref,turn if abs(rot(pref,turn)[1])<=abs(rot(pref,-turn)[1]) else -turn)
        elif n and n%3!=0:j0=rot(pref,(0.,.33,-.40)[n%3])
        if small:
            h0=(max(.007,min(.012,h*.69)),.013,.009,.0175,.006,.020)[n%6];hs=[h0,.014 if abs(h0-.014)>.002 else .009,.020,.024]
        else:
            h0=min(.057,max(.009,h*(.53,.43,.62,.37,.50)[n%5]));hs=[h0,max(.008,h0-.006),h0+.007]
        if level==0:jaws=[(j0,0.),(pref,.001),(-j0,.002),(home,.003),(rot(j0,.34),.004),(rot(j0,-.34),.004)]
        else:jaws=[(rot(pref,v),.001*abs(v)) for v in (.68,-.68,1.,-1.,2.64,-2.64,math.pi,.2,-.2)]+[(home,0.)]
        for j,pen in jaws:
            along=np.array([-j[1],j[0]]);along*=1 if along@radial>=0 else -1
            if level==0:
                dirs=[-UP,bas[:,0],np.r_[along*math.sin(.24),-math.cos(.24)],np.r_[radial*math.sin(.36),-math.cos(.36)]]
                if near:dirs.append(np.r_[radial*math.sin(.61),-math.cos(.61)])
            else:dirs=[np.r_[radial*math.sin(v),-math.cos(v)] for v in (.58,.76,.26)]+[np.r_[along*math.sin(.49),-math.cos(.49)],-UP]
            for di,d in enumerate(dirs):
                r=frame(d,np.r_[j,0.]);q=quat(r)
                for k,dh in enumerate(hs):
                    tcp=np.r_[xy,z+dh];w=tcp-L*r[:,0];key=tuple(np.round(np.r_[w,q],4))
                    if key in seen:continue
                    seen.add(key);ck=ik(bot,a,w,q)
                    if not ck['ok']:continue
                    high=w+UP*max(.074,min(.107,1.023-w[2]))-.019*np.r_[d[:2],0.]
                    if not ik(bot,a,high,q)['ok']:
                        high=w-.063*r[:,0]
                        if not ik(bot,a,high,q)['ok']:continue
                    v=loss+pen+.0025*k+.00075*di+.00105*min(11,ck['joint_cost'])+(.018 if small else .006)*abs(r[2,1])
                    if near:v+=.007*abs(j[1])
                    for old,oq in t['hist'][-5:]:
                        if distance(old,tcp)<.009 and abs(np.dot(q,oq))>.972:v+=.034
                    out.append((v,w,q,high,r,tcp));break
        if len(out)>=8 and (ix>=1 or not n):break
    return sorted(out,key=lambda v:v[0])

def places(bot,t,a,r,tcp,b,z,ts,stage):
    xy,d,rim=b;s=sign(a);dim=t['d'];long=dim[1]>.101 and dim[1]>1.85*dim[0];loc=r.T@np.r_[np.clip(t['xy']-tcp[:2],-.084,.084),0.];axis=r.T@np.r_[t['e'][:,1],0.];count=sum(v is not t and inside(v['xy'],b) for v in ts)
    if stage:
        sites=[np.array([-s*x,y]) for x in (.026,.002,-.019) for y in (-.184,-.224,-.147)];ctr=max(sites,key=lambda p:min([distance(p,v['xy']) for v in ts if v is not t and not v['done']]+[.20])-.22*abs(p[1]+.184));height=z+max(.049,min(.075,dim[2]*.5+.035))
    else:
        ctr=xy+[(0. if long else (-.030,.032,0.,-.050,.048)[count%5])+(.011*s if abs(xy[0])<.1 else 0),(.003,-.009,.009)[count%3]];height=min(z+.150,max(z+.124,rim+.052))
    j=unit(r[:2,1]);bj=unit(base(a)[:2,1]);jy=np.array([0.,1. if j[1]>=0 else -1.]);jaws=[j,bj,jy,-jy,-j]
    if long and not stage:
        maj=t['e'][:,1];jj=rot(j,-math.atan2(maj[1],maj[0]));jaws=[jj,-jj,jy,-jy,j,bj]
    out=[]
    for ix,(dx,dy) in enumerate(((0,0),(.020*s,-.008),(.039*s,-.015),(.052*s,-.021))):
        if ix and stage:break
        target=ctr+[dx,dy];rad=unit([-s*(.67 if abs(target[0])<.15 else .15),1.])
        for it,v in enumerate((.54,.77,.32,.94,0.,1.04)):
            direct=np.r_[rad*math.sin(v),-math.cos(v)]
            for k,j2 in enumerate(jaws):
                rr=frame(direct,np.r_[j2,0.]);q=quat(rr);w=np.r_[target,height]-rr@loc-L*direct;ck=ik(bot,a,w,q)
                if ck['ok']:
                    cost=.017*ix+.002*it+.0021*k+.0038*(1-rr[:,1]@r[:,1])+.001*min(11,ck['joint_cost'])
                    if long and not stage:
                        end=rr@axis;edge=abs(end[1])*dim[1]*.5+abs(target[1]-xy[1])+dim[0]*.43;cost+=.025*abs(end[1])+.006*abs(end[2])+2.4*max(0.,edge-d[1]/2+.013)
                    out.append((cost,w,q,rr))
        if len(out)>=4:break
    return sorted(out,key=lambda v:v[0])

def park(bot,away):
    if away[0] is not None and bot.remaining_steps()>4:bot.retreat_home(away[0])
    away[0]=None

def localize(bot,a,t,ts,bs,z):
    if any(inside(t['xy'],b) for b in bs):return False
    vs,f=parts(world(bot,a,z),bs,z,t);opts=[]
    for g in vs:
        ds=distance(t['xy'],g['xy']);ratio=(g['d']+.006)/(t['d']+.006)
        if ds>(.084 if t['transfer'] else .061) or not .60<ratio[1]<1.55 or not .38<ratio[0]<2.4:continue
        if any(v is not t and not v['done'] and distance(v['xy'],g['xy'])+.013<ds for v in ts):continue
        opts.append((ds+.016*np.linalg.norm(np.log(ratio)),g))
    if opts:
        g=min(opts,key=lambda o:o[0])[1];t['ghost']=0;changed=distance(t['xy'],g['xy'])>.0045 or (strip(t['ref']) and abs(t['e'][:,1]@g['e'][:,1])<.985)
        if changed:t.update(g);t['vis']=1
        return changed
    if not vs and np.count_nonzero(np.linalg.norm(f[:,:2]-t['xy'],axis=1)<.017)>12:t['ghost']+=1
    return False

def execute(bot,t,b,bs,z,ts,away):
    x=t['xy'][0];bx=b[0][0];src=ARMS[int(x>=0)];side=ARMS[int(bx>=0)];first=side if abs(bx)>.15 else src;chosen=None;cache={};reset=False
    floor=z
    if any(inside(t['xy'],bb) for bb in bs):floor=max(z+.007,min(z+.068,np.percentile(t['p'][:,2],4)-.003))
    for stage in (False,True):
        if stage and (abs(x)<.057 or t['transfer']):continue
        for a in (first,ARMS[1-ARMS.index(first)]):
            if sign(a)*x<-.208 or (not stage and sign(a)*bx<-.175) or (stage and (a!=src or (side==src and abs(bx)>.15))):continue
            for lv in (0,1):
                if (a,lv) not in cache:cache[a,lv]=picks(bot,t,a,floor,bs,lv)
                tried=[]
                for _,w,q,high,r,tcp in cache[a,lv]:
                    if any(distance(h,high)<.013 and abs(np.dot(q,qq))>.984 for h,qq in tried):continue
                    tried.append((high,q));dest=places(bot,t,a,r,tcp,b,z,ts,stage)
                    if dest:
                        if away[0]!=a:park(bot,away)
                        was=away[0];away[0]=a
                        ok=move(bot,'approach',a,high,q)
                        if not ok and was==a and not reset:
                            bot.retreat_home(a);reset=True;ok=move(bot,'approach',a,high,q)
                        if ok:chosen=(a,w,q,high,r,tcp,dest,stage);break
                    if len(tried)>=5:break
                if chosen:break
            if chosen:break
        if chosen:break
    if not chosen:
        park(bot,away);return 'reject'
    a,w,q,high,r,tcp,dest,stage=chosen
    if bot.opening(a)<.89:bot.gripper(a,1)
    if (t['vis']!=2 or t['transfer'] or t['n']) and localize(bot,a,t,ts,bs,z):
        fixed=False
        for lv in (0,1):
            for _,ww,qq,hh,rr,tt in picks(bot,t,a,floor,bs,lv)[:7]:
                dd=places(bot,t,a,rr,tt,b,z,ts,stage)
                if dd and move(bot,'refine_approach',a,hh,qq):w,q,high,r,tcp,dest=ww,qq,hh,rr,tt,dd;fixed=True;break
            if fixed:break
        if not fixed:return 'miss'
    elif t['ghost']>=2 and t['vis']==0:return 'reject'
    t['hist'].append((tcp.copy(),q));closed=False;result='miss'
    if move(bot,'contact',a,w,q,True):
        bot.preclose_servo(a,w.tolist(),q,max_steps=7);bot.steady_close(a);closed=True
        if bot.opening(a)>.002:
            clear=high.copy();clear[2]=max(clear[2],z+.278)
            if (move(bot,'lift',a,clear,q,True) or move(bot,'lift',a,high,q,True)) and bot.opening(a)>.002:
                tried=[]
                for _,p,qd,rr in dest:
                    if any(distance(p,v)<.006 and abs(np.dot(qd,qq))>.994 for v,qq in tried):continue
                    tried.append((p,qd))
                    if move(bot,'transport',a,p,qd,True):
                        low=p-UP*(.033 if stage else .025);settled=move(bot,'settle_over_goal',a,low,qd,True);held=bot.opening(a)>.0015;bot.gripper(a,1);closed=False
                        if held:
                            pc=(t['p']-tcp)@r@rr.T+(low if settled else p)+L*rr[:,0];pc[:,2]+=z+(.001 if stage else .009)-np.percentile(pc[:,2],2);t.update(geom(pc,z));t.update(done=not stage,transfer=stage,vis=0,n=0,bad=0,ghost=0,hist=[]);result='stage' if stage else 'place'
                        move(bot,'clear_rim',a,p+UP*(.035 if stage else .022),qd);break
                    if len(tried)>=10:break
    if closed:
        if bot.opening(a)>.006:move(bot,'recover_above_source',a,high,q,True)
        bot.gripper(a,1);move(bot,'clear_source',a,high,q)
    if result=='stage' or (result=='miss' and t['vis']!=2 and t['n']>0):park(bot,away)
    return result

def policy(robot,memory):
    ob=robot.observe_3d();z=float(ob['z_table']);ts=[];bs=[];head(ob,ts,bs,z);survey(robot,ts,bs,z,ARMS,0);locks={};away=[None];scans=0
    for turn in range(70):
        if robot.remaining_steps()<37:break
        for t in ts:t['vis']=0
        head(robot.observe_3d(reobserve=True),ts,bs,z);classify(ts,locks);goals=assign(ts,bs,locks);opts=[]
        for t in ts:
            c=t['cat']
            if c not in goals:continue
            b=bs[goals[c]]
            if inside(t['xy'],b):continue
            if t['done'] and t['vis']:t['done']=False
            if t['done'] or t['bad']>=3 or t['n']>=7 or (t['ghost']>=2 and not t['vis']):continue
            x=t['xy'][0];bx=b[0][0];arm=ARMS[int((bx if abs(bx)>.15 else x)>=0)];pending=sum(v['cat']==c and not v['done'] and not inside(v['xy'],b) for v in ts)
            cost=.34*t['n']+.40*t['bad']+.50*(abs(bx)>.15 and x*np.sign(bx)<-.125)+.065*(not t['vis'])+.10*(away[0] is not None and away[0]!=arm)+.056*pending+distance(t['xy'],b[0])-.28*t['transfer']+.31*t['ghost']
            opts.append((cost,t,b))
        if not opts:
            if scans>=3 or robot.remaining_steps()<67:break
            park(robot,away);scans+=1;survey(robot,ts,bs,z,ARMS,scans)
            for t in ts:
                if t['vis'] and not t['ghost']:t['bad']=max(0,t['bad']-1);t['n']=min(t['n'],5)
            continue
        _,t,b=min(opts,key=lambda o:o[0]);c=t['cat'];out=execute(robot,t,b,bs,z,ts,away)
        if out=='place':locks[c]=goals[c]
        elif out!='stage':
            t['n']+=1;t['bad']+=int(out=='reject')
            if t['vis']==0 and t['n'] in (2,4) and scans<3 and robot.remaining_steps()>135:
                park(robot,away);scans+=1;survey(robot,ts,bs,z,[ARMS[int(t['xy'][0]>=0)]],scans)
    park(robot,away);return 'program_complete'
