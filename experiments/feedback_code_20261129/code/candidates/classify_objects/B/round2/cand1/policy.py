import math
import numpy as np
from itertools import permutations


def norm(v):
    a=np.asarray(v,dtype=float)
    return a/max(float(np.linalg.norm(a)),1e-10)


def wrap(v):
    return (v+math.pi)%(2*math.pi)-math.pi


def short(v):
    return (v+math.pi/2)%math.pi-math.pi/2


def mul(a,b):
    w,x,y,z=a; v,i,j,k=b
    return np.array([w*v-x*i-y*j-z*k,w*i+x*v+y*k-z*j,w*j-x*k+y*v+z*i,w*k+x*j-y*i+z*v])


def rot(i,angle):
    a=np.zeros(4);a[0]=math.cos(angle*.5);a[i]=math.sin(angle*.5);return a


def ori(arm,yaw=0.,pitch=0.,lean=0.):
    a=norm([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    q=mul(rot(2,lean),mul(rot(1,pitch),mul(rot(3,yaw),a)))
    return norm(q if q[0]>=0 else -q).tolist()


def axes(q):
    w,x,y,z=q
    return np.array([1-2*(y*y+z*z),2*(x*y+w*z),2*(x*z-w*y)]),np.array([2*(x*y-w*z),1-2*(x*x+z*z),2*(y*z+w*x)])


def wrist(t,q):
    return np.asarray(t)-.145*axes(q)[0]


def words(s):
    r='';old=' '
    for c in str(s):
        if c.isalnum():
            if (c.isdigit()!=old.isdigit() and old.isalnum()) or (c.isupper() and old.islower()):r+=' '
            r+=c.lower()
        else:r+=' '
        old=c
    return [w[:-1] if len(w)>3 and w.endswith('s') and not w.endswith('ss') else w for w in r.split()]


def points(o):
    a=np.asarray(o.get('cloud',[]),dtype=float)
    if a.ndim!=2 or a.shape[1]<3:return np.zeros((0,3))
    a=a[:,:3];return a[np.isfinite(a).all(axis=1)]


def make_bin(o,table):
    p=np.asarray(o['p'],dtype=float);c=points(o);xy=p[:2].copy();e=np.array([1.,0.]);half=np.array([.125,.08]);rim=table+.075
    if len(c)>30:
        u=c[:,:2];v=u-u.mean(0);_,M=np.linalg.eigh(v.T@v);e=M[:,-1];e=e if e[0]>=0 else -e
        f=np.array([-e[1],e[0]]);A=np.array([e,f]);lo,hi=np.percentile(u@A.T,[.7,99.3],axis=0);h=(hi-lo)*.5
        if h[0]>.085 and h[1]>.045:
            half=np.clip(h,[.09,.055],[.16,.105]);g=(hi+lo)*.5@A
            if np.linalg.norm(g-xy)<.055:xy=g
        rim=float(np.clip(np.percentile(c[:,2],97),table+.048,table+.105))
    f=np.array([-e[1],e[0]])
    return {'xy':xy,'A':np.array([e,f]),'half':half,'rim':rim,'label':set(words(o.get('name','')))}


def contains(x,b,margin=.009):
    return np.all(np.abs(b['A']@(x-b['xy']))<b['half']-margin)


def category(o):
    raw=str(o.get('category','')).lower();ws=set(words(raw))
    if ws and not ws<=set(['obj','object','item','unknown','misc','other','thing','']):return raw
    ns=[w for w in words(o.get('name','')) if not w.isdigit() and w not in ('obj','object','item','model','mesh')]
    return ' '.join(ns) if ns else raw


def shape(c):
    xy=c[:,:2];m=xy.mean(0);s=xy-m;_,M=np.linalg.eigh(s.T@s);U=s@M;lo,hi=np.percentile(U,[2,98],axis=0)
    return m,M,U,(lo+hi)*.5,np.maximum(.004,hi-lo)


def scan_scene(robot,tracks,bins,k,refresh):
    obs=robot.observe_3d(reobserve=refresh);tab=float(obs.get('z_table',.765));tab=tab if .72<tab<.805 else .765
    used=set()
    for o in obs['instances']:
        if 'basket' in words(o.get('category','')) or 'basket' in words(o.get('name','')) and 'basket' in str(o.get('category','')).lower():
            b=make_bin(o,tab);x=b['xy'][0];j=0 if x<-.14 else 2 if x>.14 else 1
            bins[j]=b;continue
        c=points(o)
        if len(c)<5:continue
        cat=category(o);m,M,U,mid,span=shape(c);xy=m+M@mid
        opts=[(np.linalg.norm(t['xy']-xy),i) for i,t in enumerate(tracks) if t['cat']==cat and i not in used]
        if opts and min(opts)[0]<.054:i=min(opts)[1];t=tracks[i]
        else:
            i=len(tracks);t={'cat':cat,'tries':0,'rest':0};tracks.append(t)
        used.add(i);t.update(c=c,seen=k,xy=xy,name=set(words(o.get('name',''))),L=float(span[1]),W=float(span[0]),H=float(np.percentile(c[:,2],98)-np.percentile(c[:,2],2)))
    return tab


def hints(cat,group,bins,instr):
    base=set(words(cat));names=set().union(*(t['name'] for t in group));ws=base|names
    ignore={'obj','object','category','item','basket','bin','sort','group','model','mesh','the','a','in','of','to','and','small','large','big','left','right','center','middle'}
    key={w for w in ws-ignore if not w.isdigit()};cost=np.zeros(3)
    for j,b in bins.items():
        if key & b['label']:cost[j]-=22.
    places=[{'left','leftmost'},{'middle','center','central'},{'right','rightmost'}]
    for j,tok in enumerate(places):
        if base & tok:cost[j]-=25.
    # Read explicit clauses like 'utensils in the left basket'. Do not infer a label from the generic task instruction.
    for ii,w in enumerate(instr):
        if w not in key:continue
        for ix in range(ii+1,min(len(instr),ii+9)):
            tok=instr[ix]
            if tok in ('and','then'):break
            for j,p in enumerate(places):
                if tok in p:cost[j]-=16./(1+.10*(ix-ii))
            if any(tok in p for p in places):break
    if ('class' in base or 'category' in base or 'group' in base) and len(base & {'a','b','c'})==1:
        cost[['a','b','c'].index(next(iter(base&{'a','b','c'})))]-=8.
    # A fixed shape prior for layouts without explicit basket labels. It is evaluated per category, not per individual grasp.
    L=float(np.median([t['L'] for t in group]));W=float(np.median([t['W'] for t in group]));H=float(np.median([t['H'] for t in group]))
    flat=np.clip((L-.092)/.048,0.,1.)*np.clip((.036-H)/.014,0.,1.)
    compact=np.clip((.116-L)/.048,0.,1.)
    wideelong=max(0.,1.-max(flat,compact))
    cost+=2.2*(1.-np.array([flat,compact,wideelong]))
    if base&{'utensil','cutlery','flatware','silverware'}:cost[0]-=1.5
    return cost


def assign(tracks,bins,lock,instr):
    cats=sorted(set(t['cat'] for t in tracks)-set(lock));free=[j for j in bins if j not in lock.values()];n=min(len(cats),len(free));ans=dict(lock);best=None;values={}
    for cat in cats:
        group=[t for t in tracks if t['cat']==cat];prior=hints(cat,group,bins,instr)
        for j in free:
            b=bins[j];val=prior[j]-.6*min(4,len(group))
            for t in group:
                if contains(t['xy'],b):val-=3.
                else:
                    val+=.4*np.linalg.norm(t['xy']-b['xy'])/len(group)
                    if j!=1:val+=.55*max(0.,-np.sign(b['xy'][0])*t['xy'][0]-.04)/len(group)
            values[cat,j]=val
    for cs in permutations(cats,n):
        for js in permutations(free,n):
            val=sum(values[c,j] for c,j in zip(cs,js))
            if best is None or val<best:best=val;ans=dict(lock);ans.update(zip(cs,js))
    return ans


def grasp(t,tab):
    c=t['c'];retry=t['tries'];m,M,U,mid,d=shape(c);W,L=d;a=M[:,1]
    if a[1]>.0:a=-a;M=M.copy();M[:,1]=a;U=U.copy();U[:,1]*=-1;mid=mid.copy();mid[1]*=-1
    h=float(np.percentile(c[:,2],90)-tab);thin=t['H']<.026 and L>.095
    front=bool(t['xy'][1]>-.12);bias=[.04,.23,-.20,.32,-.30][retry%5] if thin or L>W*1.6 else [0.,.12,-.12,.2,-.2][retry%5]
    if front and thin:bias+=.09
    candidates=[]
    for adj in ([0.,-.065,.065] if L>.07 else [0.]):
        along=mid[1]+np.clip(bias+adj,-.36,.36)*L
        dist=np.abs(U[:,1]-along);sel=dist<=max(min(.021,max(.009,.095*L)),np.partition(dist,min(7,len(c)-1))[min(7,len(c)-1)])
        v=U[sel,0];lo,hi=np.percentile(v,[6,94]);width=hi-lo;center=m+M@np.array([.5*(lo+hi),along]);z=float(np.percentile(c[sel,2],87))
        # Prefer a supported section near the balanced part, avoiding both broad ends and near-empty extremities.
        score=abs(adj)*.085+max(0.,width-.048)*1.8+max(0.,.009-width)*.8+.15*max(0.,tab+.010-z)
        candidates.append((score,center,z))
    _,xy,top=min(candidates,key=lambda x:x[0]);bottom=max(tab,float(np.percentile(c[:,2],4))-.004) if float(np.percentile(c[:,2],4))>tab+.028 else tab
    zh=bottom+max(.012 if thin else .010,(.49 if not thin else .54)*max(0.,top-bottom));zh-=([0.,.002,.004,0.][retry%4]);zh=max(bottom+.007,min(top+.003,zh))
    return np.r_[xy,zh],math.atan2(a[1],a[0]),L,W


def kin(robot,arm,w,q):
    return robot.check_ik(arm,w.tolist(),q,kinematic=True,details=True)


def pick_paths(robot,arm,t,tcp,ang,L,W,tab):
    sign=-1 if arm=='left' else 1;_,jaw=axes(ori(arm));align=short(ang+math.pi*.5-math.atan2(jaw[1],jaw[0]));ratio=L/W
    ys=[align,0.] if ratio>1.42 else [0.,align];ys+=[wrap(align+math.pi)] if ratio>1.65 else []
    retry=t['tries'];out=[];fwd=max(0.,tcp[1]+.155);p0=min(.44,4.6*fwd)
    tilts=[p0,0.,.33,.58] if p0>.06 else [0.,.28,.53]
    done=set()
    for p in tilts:
        for i,y in enumerate(ys):
            key=(round(y,2),round(p,2))
            if key in done:continue
            done.add(key);q=ori(arm,y,p,sign*p*.21);w=wrist(tcp,q);hi=w.copy();hi[2]+=max(.058,tab+.094-tcp[2]);chk=kin(robot,arm,w,q);ch=kin(robot,arm,hi,q)
            if not ch['ok']:
                hi[2]-=.023;ch=kin(robot,arm,hi,q)
            proxy=False
            if not chk['ok'] and w[2]<.924:
                raised=w.copy();raised[2]=.925;proxy=bool(kin(robot,arm,raised,q)['ok'])
            cost=.8*abs(p-p0)+.07*abs(y)+(1.55 if ratio>1.42 else .40)*abs(math.sin(y-align)) if ratio>1.42 else .7*abs(p-p0)+.35*abs(y)
            cost+=.08*float(chk['joint_cost']) if chk['ok'] else (.36 if proxy else 2.1)
            cost+=.065*float(ch['joint_cost']) if ch['ok'] else 3.7
            if retry>=2 and abs(y)<.05 and ratio>1.6:cost+=.42
            out.append((cost,w,hi,q,y,p))
    return sorted(out,key=lambda x:x[0])


def put_paths(robot,arm,t,b,tcp,ang,L,W,yaw,pitch,others,tab):
    sign=-1 if arm=='left' else 1;A=b['A'];heading=math.atan2(A[0,1],A[0,0]);da=short(heading-ang);central=abs(b['xy'][0])<.14
    ys=[yaw,wrap(yaw+da)] if L>W*1.45 else [yaw,0.];ys+=[0.];out=[];visited=set();off=t['xy']-tcp[:2]
    for y in ys:
        dif=wrap(y-yaw);ca,sa=math.cos(dif),math.sin(dif);delta=np.array([ca*off[0]-sa*off[1],sa*off[0]+ca*off[1]])
        angle=ang+dif-heading;u,v=abs(math.cos(angle)),abs(math.sin(angle));ext=.5*np.array([u*L+v*W,v*L+u*W]);room=b['half']-.013-ext;bad=float(np.maximum(-room,0.).sum());room=np.maximum(0.,room)
        side=sign if central else -sign
        for i,f in enumerate(([.40,.0,.68,-.35] if central else [.02,.40,-.38])):
            loc=b['xy']+np.array([room[0]*f*side,-.24*room[1]])@A
            sep=min([np.linalg.norm(loc-a) for a in others]+[1.]);crowd=max(0.,min(.069,.45*W+.037)-sep)
            for tilt in ([.40,.59,.23,.76,0.] if central else [.18,.34,0.,.52]):
                q=ori(arm,y,tilt,sign*(tilt*(.35 if central else .16)));depth=np.clip(tcp[2]-tab,.010,.044);z=b['rim']+depth+.009
                w=wrist(np.r_[loc-delta,z],q);key=tuple(np.round(w,3))+tuple(np.round(q,3))
                if key in visited:continue
                visited.add(key);pre=w.copy();pre[2]+=.029
                cost=85.*bad+1.8*crowd*10.+.52*abs(dif)+.42*abs(tilt-pitch)+.06*i
                # Favor the long axis for a utensil that barely fits across the opening.
                if L>.132:cost+=max(0.,.016-room[1])*21.
                out.append((cost,w,pre,q,loc))
    out.sort(key=lambda x:x[0]);best=[];back=[]
    for cost,w,pre,q,loc in out:
        kk=kin(robot,arm,w,q)
        if kk['ok']:
            pk=kin(robot,arm,pre,q);score=cost+.055*float(kk['joint_cost'])+(.0 if pk['ok'] else .52)
            best.append((score,w,pre if pk['ok'] else None,q,loc))
            if len(best)>=5:break
        elif len(back)<4:back.append((cost+4.,w,None,q,loc))
    return sorted(best,key=lambda r:r[0])+back


def transfer(robot,t,b,others,tab,obstacles):
    tcp,ang,L,W=grasp(t,tab);x=tcp[0];bx=b['xy'][0];pref=('left' if bx<0. else 'right') if abs(bx)>.14 else ('left' if x<0. else 'right');arms=[pref,'right' if pref=='left' else 'left'];paths=[]
    for j,arm in enumerate(arms):
        side=-1 if arm=='left' else 1
        for pc,w,hi,q,y,p in pick_paths(robot,arm,t,tcp,ang,L,W,tab)[:4]:
            cost=pc+j*(1.25 if abs(bx)>.14 else .23)+6.5*max(0.,-side*x-.030)
            if abs(bx)<.14 and abs(x)<.095 and t['tries']%3==2 and j==0:cost+=2.
            paths.append((cost,arm,w,hi,q,y,p))
    paths.sort(key=lambda v:v[0]);sel=None;cache={}
    for cost,arm,w,hi,q,y,p in paths:
        if robot.remaining_steps()<48:break
        key=(arm,round(y,4),round(p,4));ds=put_paths(robot,arm,t,b,tcp,ang,L,W,y,p,others,tab);cache[key]=ds
        if not ds:continue
        if ds[0][0]>=4 and abs(bx)>.14 and arm!=pref:continue
        if robot.move('approach',arm,hi.tolist(),q):sel=arm,w,hi,q,ds;break
    if sel is None:
        for _,arm,w,hi,q,y,p in paths[:3]:
            ds=cache.get((arm,round(y,4),round(p,4)),[])
            if ds and robot.remaining_steps()>48 and robot.move('approach',arm,hi.tolist(),q):sel=arm,w,hi,q,ds;break
    if sel is None:return None,False
    arm,w,hi,q,ds=sel;dest=None;held=False;staged=False
    if robot.opening(arm)<.90:robot.gripper(arm,1)
    if robot.move('contact',arm,w.tolist(),q):
        robot.preclose_servo(arm,w.tolist(),q,max_steps=9);robot.steady_close(arm)
        if robot.opening(arm)>.006:
            up=hi.copy();up[2]=max(hi[2],w[2]+b['rim']+.046-tcp[2]);lifted=robot.move('lift',arm,up.tolist(),q)
            if not lifted:lifted=robot.move('lift',arm,hi.tolist(),q)
            held=lifted and robot.opening(arm)>.006
        if held:
            for _,dw,pre,dq,loc in ds[:7]:
                over=False
                if pre is not None:over=robot.move('transport',arm,pre.tolist(),dq)
                if over:
                    if robot.opening(arm)>.006:robot.move('place',arm,dw.tolist(),dq,slow=True)
                elif not robot.move('transport',arm,dw.tolist(),dq):continue
                had=robot.opening(arm)>.006;robot.gripper(arm,1);held=False
                if had:dest=loc.copy()
                break
        if held and abs(bx)>.14 and abs(x-bx)>.22 and t.get('stages',0)<2:
            for sy in [-.198,-.237,-.165]:
                loc=np.array([np.sign(bx)*.027,sy]);dq=ori(arm);dw=wrist(np.r_[loc,tab+max(.035,tcp[2]-tab+.013)],dq)
                if any(np.linalg.norm(loc-v)<max(.061,.5*L+.022) for v in obstacles):continue
                if robot.move('transport',arm,dw.tolist(),dq):
                    if robot.opening(arm)>.006:dest=loc;staged=True
                    robot.gripper(arm,1);held=False;break
    if held:robot.move('recover_above_source',arm,hi.tolist(),q)
    if robot.opening(arm)<.83:robot.gripper(arm,1)
    robot.retreat_home(arm);return dest,staged


def policy(robot,memory):
    tracks=[];bins={};locked={};idle=0;hist=[];instr=words(robot.instruction());plan={}
    for k in range(40):
        if robot.remaining_steps()<48:break
        table=scan_scene(robot,tracks,bins,k,k==0 or idle>0 or k%3==0)
        if not bins:idle+=1;continue
        plan=assign(tracks,bins,locked,instr);opts=[]
        for t in tracks:
            if t['cat'] not in plan or t['c'] is None or t['rest']>k or k-t['seen']>1:continue
            b=bins[plan[t['cat']]];xy=t['xy']
            if contains(xy,b):continue
            count=sum(c==t['cat'] and np.linalg.norm(p-xy)<.028 for c,p in hist)
            if count>=5:continue
            cross=max(0.,-np.sign(b['xy'][0])*xy[0]-.045) if abs(b['xy'][0])>.14 else 0.
            score=.28*count+.08*t['tries']+.3*(k-t['seen'])+.35*np.linalg.norm(xy-b['xy'])+.80*cross+.65*max(0.,xy[1]+.16)
            opts.append((score,t,b))
        if not opts:
            idle+=1
            if idle>=3:break
            continue
        idle=0;_,t,b=min(opts,key=lambda opt:opt[0]);cat=t['cat'];hist.append((cat,t['xy'].copy()));others=[a['xy'] for a in tracks if a is not t and contains(a['xy'],b)];obstacles=[a['xy'] for a in tracks if a is not t and k-a['seen']<=2]
        dest,staged=transfer(robot,t,b,others,table,obstacles)
        if dest is not None:
            t.update(xy=dest,c=None,tries=0,rest=0)
            if not staged:locked[cat]=plan[cat]
            else:t['stages']=t.get('stages',0)+1
        else:t['tries']+=1;t['rest']=k+2
    return 'program_complete'
