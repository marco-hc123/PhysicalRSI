import math
import itertools
from collections import defaultdict
import numpy as np

PI=math.pi
ARMS=('left','right')
BASE={'left':[.613,-.3593,.6163,.3392],'right':[.3814,-.6197,.3785,.572]}
def sg(a):return -1 if a=='left' else 1
def unit(x):
 x=np.asarray(x,float);return x/max(1e-10,np.linalg.norm(x))
def mul(a,b):
 w,x,y,z=a;t,i,j,k=b
 return unit([w*t-x*i-y*j-z*k,w*i+x*t+y*k-z*j,w*j-x*k+y*t+z*i,w*k+x*j-y*i+z*t])
def rot(q):
 w,x,y,z=unit(q);return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])
def short(x):return (x+PI/2)%PI-PI/2
def wrap(x):return (x+PI)%(2*PI)-PI
def quat(a,y,t,lat=0.,jaw=False):
 q=mul([math.cos(y/2),0,0,math.sin(y/2)],BASE[a]);ax=unit([1.,-lat])
 if jaw:
  ax=unit(rot(q)[:2,1]);ax=ax if ax[0]>=0 else -ax
 u,v=ax*math.sin(t/2);q=mul([math.cos(t/2),u,v,0],q);return (q if q[0]>=0 else -q).tolist()
def link(t,q):return np.asarray(t)-.145*rot(q)[:,0]
def ik(r,a,p,q):return r.check_ik(a,p.tolist(),q,kinematic=True,details=True)
def mv(r,s,a,p,q,slow=False):return bool(r.move(s,a,np.asarray(p).tolist(),q,slow=slow))
def xy(o):return np.asarray(o['p'][:2],float)
def pts(o):
 p=np.asarray(o.get('cloud',[]),float)
 if p.ndim!=2 or p.shape[-1]<3:return np.empty((0,3))
 p=p[:,:3];return p[np.isfinite(p).all(axis=1)]
def bins_update(scene,bins):
 for o in sorted([o for o in scene if o['category']=='basket'],key=lambda o:o['p'][0]):
  p=pts(o)
  if len(p)>25:
   l,h=np.percentile(p,[1,99],axis=0);c=(l[:2]+h[:2])/2;d=h[:2]-l[:2];z=h[2]
  else:c=xy(o);d=np.asarray(o.get('d',[.25,.16,.075]))[:2];z=o['p'][2]+.036
  b=(c,np.clip(d/2,.062,.155),float(np.clip(z,.815,.89)));ds=[np.linalg.norm(c-v[0]) for v in bins]
  if not ds or min(ds)>.15:bins.append(b)
  elif .010<min(ds)<.09:
   j=int(np.argmin(ds))
   if max(abs(bins[j][1]-b[1]))<.018:bins[j]=b

def inside(x,b):return np.all(abs(x-b[0])<b[1]-.007)
def gap(x,bins):return min([np.linalg.norm(np.maximum(abs(x-b[0])-b[1],0)) for b in bins]+[1.])
def geom(o):
 p=pts(o);v=p[:,:2];mu=v.mean(0);e,E=np.linalg.eigh((v-mu).T@(v-mu)/len(v));uv=(v-mu)@E;l,h=np.percentile(uv,[1.5,98.5],axis=0);return p,mu,e,E,uv,l,h
def feature(o,table):
 p,mu,e,E,uv,l,h=geom(o);d=h-l;z=np.percentile(p[:,2],[55,96])-table;q=np.percentile(uv,[12,88],axis=0);inner=(q[1]-q[0])/np.maximum(d,.003)
 return np.r_[np.log(np.maximum([d[1],d[0],z[1]],[.013,.006,.006])),np.clip(inner,0,1),np.clip(z[0]/max(.006,z[1]),0,1)]
def fd(f,g):return np.linalg.norm((f-g)*[1.42,1.19,.82,.67,.80,.42])
def remember(lib,c,f):
 if c is None:return
 ls=lib.setdefault(c,[])
 if len(ls)<60 and all(fd(f,g)>.075 for g in ls):ls.append(f)
def md(f,ls):return min((fd(f,g) for g in ls),default=9.)
def shape(o,table,n,bins):
 p,mu,e,E,uv,l,h=geom(o);m=(l+h)*.5;d=h-l;center=mu+E@m;ratio=e[1]/max(1.e-9,e[0]);thin=ratio>3 and d[1]>.074 and d[0]<.033
 f=([0.,-.17,.21,-.31,.32,.08] if thin else [0.,-.13,.17,-.24,.25,.06])[n%6];pref=m[1]+f*d[1];slices=[]
 for frac in (0.,-.09,.09,-.19,.19):
  u=float(np.clip(pref+frac*d[1],l[1]+.12*d[1],h[1]-.12*d[1]));band=uv[abs(uv[:,1]-u)<max(.008,min(.022,.15*d[1]))]
  if len(band)<4:continue
  lo,hi=np.percentile(band[:,0],[5,95]);at=mu+E@[(lo+hi)/2,u];w=hi-lo
  cost=.64*abs(u-pref)+.65*max(0,w-.057)+(1.22 if thin else .52)*max(0,.057-gap(at,bins));slices.append((cost,at))
 at=min(slices,key=lambda k:k[0])[1] if slices else center;near=p[np.linalg.norm(p[:,:2]-at,axis=1)<.022];near=near if len(near)>=4 else p
 top=float(np.percentile(near[:,2],90));bot=float(np.clip(np.percentile(p[:,2],4),table,table+.016));z=bot+.46*max(.004,top-bot)
 if thin:z=float(np.clip(z+[.001,-.002,.002,-.002,0.,.003][n%6],table+.005,table+.023))
 else:z=float(np.clip(z-.002*(n%2),table+.007,max(table+.008,top-.001)))
 return np.r_[at,z],math.atan2(E[1,1],E[0,1]),ratio,d,np.r_[center-at,0.],thin

def world(w,table,ctr):
 if not isinstance(w,dict) or w.get('cloud') is None:return None
 p=np.asarray(w['cloud'],float)
 if p.ndim<2 or p.shape[-1]<3:return None
 p=p.reshape(-1,p.shape[-1])[:,:3];p=p[::max(1,len(p)//115000)];p=p[np.isfinite(p).all(axis=1)]
 if len(p)<25:return None
 cand=[p];T=np.asarray(w.get('extrinsic_matrix',[]),float)
 if T.shape==(4,4):cand.extend([p@T[:3,:3].T+T[:3,3],(p-T[:3,3])@T[:3,:3]])
 def support(v):return np.count_nonzero((abs(v[:,2]-table)<.007)&(abs(v[:,0]-ctr[0])<.26)&(abs(v[:,1]-ctr[1])<.24))
 best=max(cand,key=support);return best if support(best)>=30 else None

def parts(w,ctr,table,bins,local=False,ztop=None):
 p=world(w,table,ctr)
 if p is None:return []
 span=.139 if local else .246
 # Exclude the base/parked gripper strip from unlabelled components. Head-labelled targets can still be reached there.
 ymin=min(-.351,ctr[1]-.09) if local else -.351
 ok=(abs(p[:,0]-ctr[0])<span)&(abs(p[:,0])<.51)&(p[:,1]>ymin)&(p[:,1]<.01)&(abs(p[:,1]-ctr[1])<(.139 if local else .255))
 for b in bins:ok&=np.any(abs(p[:,:2]-b[0])>b[1]+[.003,.002],axis=1)
 p=p[ok];g=p[abs(p[:,2]-table)<.008,2];floor=np.median(g) if len(g)>30 else table
 p=p[(p[:,2]>floor+.0029)&(p[:,2]<(ztop if ztop is not None else floor+.102))]
 if len(p)<12:return []
 cells=defaultdict(list)
 for i,(x,y) in enumerate(np.floor(p[:,:2]/.0056).astype(int)):cells[(x,y)].append(i)
 left=set(cells);out=[]
 while left:
  stack=[left.pop()];idx=[]
  while stack:
   x,y=stack.pop();idx.extend(cells[x,y])
   for u in (-1,0,1):
    for v in (-1,0,1):
     k=x+u,y+v
     if k in left:left.remove(k);stack.append(k)
  if len(idx)<14:continue
  cc=p[idx];lo,hi=np.percentile(cc,[1,99],axis=0);ext=hi-lo;c=(lo+hi)/2
  if max(ext[:2])<.023 or np.linalg.norm(ext[:2])>.217 or hi[2]-floor<.006 or min(ext[:2])<.0045:continue
  if abs(c[0])>.475 or abs(c[0]-ctr[0])>span-.015:continue
  if not local and (lo[1]<ymin+.006 or max(abs(lo[0]-ctr[0]),abs(hi[0]-ctr[0]))>span-.005):continue
  if any(abs(c[0]-b[0][0])<b[1][0]+.003 and c[1]>b[0][1]-b[1][1]-.004 for b in bins):continue
  out.append({'p':c.tolist(),'category':None,'cloud':cc,'wrist':True})
 return out

def nearest(o,objs):
 if not objs:return None,9.
 d=[np.linalg.norm(xy(o)-xy(v)) for v in objs];i=int(np.argmin(d));return i,d[i]
def add(cache,o):
 i,d=nearest(o,cache)
 if d>.036:cache.append(o);return
 old=cache[i]
 if o['category'] is not None or old['category'] is None:cache[i]=o

def head(obs,bins,H,table):
 scene=obs.get('instances',[]);bins_update(scene,bins);live=[dict(o) for o in scene if o['category'] not in ('basket',None,'') and len(pts(o))>=6]
 for o in live:
  if not any(inside(xy(o),b) for b in bins):remember(H,o['category'],feature(o,table))
 return live

def survey(r,sx,sy,bins,H,W,table,cache):
 a='left' if sx<0 else 'right';ctr=np.array([sx,sy]);q=quat(a,0,0);ok=False
 for z in (.218,.185,.153):
  p=link(np.r_[ctr,table+z],q)
  if ik(r,a,p,q)['ok'] and mv(r,'survey',a,p,q):ok=True;break
 if not ok:return
 live=head(r.observe_3d(reobserve=True),bins,H,table)
 for o in live:
  if not any(inside(xy(o),b) for b in bins):add(cache,o)
 known=[o for o in cache if o['category'] is not None]
 for v in parts(r.observe_wrist(a),ctr,table,bins):
  i,d=nearest(v,known)
  if d<.042:
   h=known[i];f=feature(v,table);g=feature(h,table)
   if d<.03 and max(abs(f[:2]-g[:2]))<.76 and all(np.linalg.norm(xy(o)-xy(v))>.048 for j,o in enumerate(known) if j!=i):remember(W,h['category'],f)
   continue
  add(cache,v)
 r.retreat_home(a)

def classify(items,H,W,S,mapping,nb,table):
 for c in H:
  if c in mapping:continue
  syn=[s for s in mapping if s in S]
  if not syn:continue
  score=lambda s:min(md(f,S[s]) for f in H[c]+W.get(c,[]));s=min(syn,key=score)
  if score(s)<.90 or len(mapping)>=nb:mapping[c]=mapping.pop(s);S.pop(s,None)
 fs=[(o,feature(o,table)) for o in items if o['category'] is None]
 def scores(f):
  d={c:min(md(f,H[c])+.085,md(f,W.get(c,[]))) for c in H};d.update({s:md(f,ls) for s,ls in S.items()});return d
 while fs and len(set(H)|set(S)|set(mapping))<nb:
  o,f=max(fs,key=lambda v:min(scores(v[1]).values(),default=9.));dist=min(scores(f).values(),default=9.)
  if dist<.93:break
  i=0
  while 'view_'+str(i) in S:i+=1
  S['view_'+str(i)]=[f]
 for o,f in fs:
  d=scores(f)
  if d:
   cs=sorted(d,key=d.get);o['category']=cs[0];o['uncertain']=bool(d[cs[0]]>.77 or (len(cs)>1 and d[cs[1]]-d[cs[0]]<.19))

def assign(items,bins,mapping):
 gr=defaultdict(list)
 for o in items:
  if o['category'] is not None:gr[o['category']].append(xy(o))
 free=[i for i in range(len(bins)) if i not in mapping.values()];cs=sorted(set(gr)-set(mapping),key=lambda c:(-len(gr[c]),c))[:len(free)]
 def cost(c,b):
  v=[]
  for x in gr[c]:
   d=x-b[0];cross=abs(b[0][0])>.14 and x[0]*b[0][0]<-.006;v.append(d@d+(.16+1.35*abs(x[0]) if cross else 0.)-2*inside(x,b))
  return sum(v)+.46*max(v)
 if cs:mapping.update(zip(cs,min(itertools.permutations(free,len(cs)),key=lambda perm:sum(cost(c,bins[j]) for c,j in zip(cs,perm)))))

def options(r,a,sh,n,bins):
 tip,theta,ratio,d,off,thin=sh;g=rot(BASE[a])[:,1];delta=short(theta+PI/2-math.atan2(g[1],g[0]));lat=float(np.clip((tip[0]-.3*sg(a))*2,-.80,.80));edge=gap(tip[:2],bins);near=edge<.065
 if ratio>1.38:
  ya=[delta,wrap(delta+PI),wrap(delta+.27),wrap(delta-.27),0.,.82,-.82]
  if n%3==1:ya[0],ya[1]=ya[1],ya[0]
  if near:ya.extend([wrap(delta+.57),wrap(delta-.57),wrap(delta+.94),wrap(delta-.94)])
 else:ya=[0.,delta,-.65,.65,wrap(delta+PI)]
 if thin:ts=[(0.,False),(.20,True),(-.21,True),(.38,True),(.29,False),(.52,False)]
 else:ts=[(.28,False),(0.,False),(.54,False),(.28,True)] if near or n%3==1 else [(0.,False),(.26,False),(.50,False),(.28,True)]
 tests=[];seen=set()
 for i,y in enumerate(ya):
  for j,(tilt,jaw) in enumerate(ts):
   q=quat(a,y,tilt,lat,jaw);R=rot(q);actual=link(tip,q);align=abs(short(y-delta)) if ratio>1.38 else .15*abs(y)
   col=0.
   if edge<.07:
    for b in bins:
     if np.linalg.norm(np.maximum(abs(tip[:2]-b[0])-b[1],0))>.085:continue
     for side in (-1,1):
      for back in (0.,.036,.066):
       pt=tip+side*.043*R[:,1]-back*R[:,0]
       if pt[2]>b[2]+.01:continue
       signed=max(abs(pt[:2]-b[0])-b[1]);col=max(col,np.clip((.013-signed)/.032,0.,1.5))
   for dz in (0.,.004,.009,.015,.023,.034,.041):
    key=tuple(np.round(q,3))+(dz,)
    if key in seen:continue
    seen.add(key);p=actual+[0,0,dz];score=(1.39 if thin else .95)*align+.009*i+.079*j+(60 if thin else 29)*dz+col*(1.05 if n else .67)
    if thin:score+=(1.73 if near else 2.25)*abs(R[2,1])+.15*abs(tilt)
    tests.append((score,p,actual,q,y))
 vals=[]
 for score,p,actual,q,y in sorted(tests,key=lambda v:v[0]):
  if len(vals)>=5 or (vals and score>vals[0][0]+.46):break
  k=ik(r,a,p,q)
  if not k['ok']:continue
  for h in (.095,.076):
   hi=p+[0,0,h]
   if ik(r,a,hi,q)['ok']:
    vals.append((score+.108*min(6,k['joint_cost']),p,hi,actual,q,y));break
 return sorted(vals,key=lambda v:v[0])

def lands(a,b,sh,y0,q0,occupied):
 tip,theta,ratio,d,off,thin=sh;bc,half,rim=b;long=d[1]>.096;sy=y0+short(-theta);lat=float(np.clip((bc[0]-.30*sg(a))*2.4,-.92,.92));inv=rot(q0).T
 ys=[wrap(sy),wrap(sy+PI),y0,0.] if long else [y0,0.,short(y0),-.68,.68];seen=set()
 for fallback in (0,1):
  for tilt in (.52,.73,.32,.94,1.14,.13):
   for y in ys:
    q=quat(a,y,tilt,lat);R=rot(q)@inv;along=R@np.array([math.cos(theta),math.sin(theta),0]);across=R@np.array([-math.sin(theta),math.cos(theta),0]);rad=.5*(abs(along[:2])*d[1]+abs(across[:2])*d[0]);space=np.maximum(.002,np.minimum([.060,.029],half-[.017,.017]-rad))
    if long and not fallback and any(rad>half-.009):continue
    if fallback:c=bc+np.array([sg(a)*min(.04,space[0]),-min(.012,space[1])])
    elif occupied:
     spots=[bc+space*[i,j] for i in (-1,0,1) for j in (-.85,0,.85)];c=max(spots,key=lambda s:min(np.linalg.norm(s-o) for o in occupied)-.20*np.linalg.norm(s-bc))
    else:c=bc+np.array([sg(a)*min(.014,space[0]) if abs(bc[0])<.10 else 0.,.002])
    z=rim+(.046 if long else .040)+min(.021,.5*d[1]*abs(along[2]));p=link(np.r_[c,z]-R@off,q);key=tuple(np.round(p,4))+tuple(np.round(q,3))
    if key not in seen:seen.add(key);yield p,q,c

def transfer(r,a,q,sh,b,items,table):
 sgn=1 if b[0][0]>0 else -1;spots=[np.array([x,y]) for x in (.043*sgn,.0,-.031*sgn) for y in (-.17,-.22,-.26)];spots.sort(key=lambda s:min([np.linalg.norm(xy(o)-s) for o in items]+[.3]),reverse=True)
 for s in spots[:6]:
  p=link(np.r_[s,max(table+.035,sh[0][2]+.014)],q);h=p+[0,0,.077]
  if ik(r,a,p,q)['ok'] and mv(r,'transfer_above',a,h,q) and mv(r,'transfer_spot',a,p,q,True):
   r.gripper(a,1);mv(r,'clear_transfer',a,h,q);return True
 return False

def pick(r,o,j,n,items,table,bins,occ,W):
 sh=shape(o,table,n,bins);tip=sh[0];b=bins[j];x=tip[0];bx=b[0][0];order=sorted(ARMS,key=lambda a:1.6*max(0,-sg(a)*x-.03)+.95*max(0,-sg(a)*bx-.05)-.18*sg(a)*x)
 if n%4==2 and abs(x)<.13:order.reverse()
 plan=None;alt=None
 for a in order:
  for _,p,hi,actual,q,y in options(r,a,sh,n,bins)[:3]:
   ds=[]
   if alt is None:alt=(a,p,hi,actual,q,y,[])
   for dp,dq,c in lands(a,b,sh,y,q,occ):
    if ik(r,a,dp,dq)['ok']:ds.append((dp,dq,c))
    if len(ds)>=2:break
   if ds and mv(r,'approach',a,hi,q):plan=(a,p,hi,actual,q,y,ds);break
  if plan:break
 if plan is None and alt and abs(x-bx)>.20 and mv(r,'approach',alt[0],alt[2],alt[4]):plan=alt
 if not plan:return 'blocked',None
 a,p,hi,actual,q,y,ds=plan
 if r.opening(a)<.86:r.gripper(a,1)
 ztop=float(np.clip(np.percentile(pts(o)[:,2],97)+.018,table+.022,table+.104));near=parts(r.observe_wrist(a),tip[:2],table,bins,True,ztop);i,dist=nearest(o,near)
 if i is not None and dist<(.046 if o.get('wrist') else .034):
  v=near[i];ns=shape(v,table,n,bins);axis=np.array([math.cos(sh[1]),math.sin(sh[1])]);perp=np.array([-axis[1],axis[0]]);dv=ns[0][:2]-tip[:2];similar=max(abs(np.log(np.maximum(ns[3],.007)/np.maximum(sh[3],.007))))<.59
  if dist<.026 and similar and not o.get('wrist'):remember(W,o['category'],feature(v,table))
  if sh[5] and ns[2]>2.6 and abs(short(ns[1]-sh[1]))<.37:shift=perp*np.clip(dv@perp,-.021,.021)+axis*np.clip(dv@axis,-.014,.014)
  elif similar and max(abs(dv))<.026:shift=dv*(.80 if o.get('wrist') or n else .48)
  else:shift=np.zeros(2)
  actual=actual+np.r_[shift,0.];hi=hi+np.r_[shift,0.]
 dz=max(0.,p[2]-actual[2]);target=actual+[0,0,dz]
 for h in (0.,.003,.006,.010,.015,.021):
  if h>=dz-.0001:break
  pp=actual+[0,0,h]
  if ik(r,a,pp,q)['ok']:target=pp;break
 if not mv(r,'contact',a,target,q,True):
  # Retry from just above the surface rather than immediately paying for another home/approach pair.
  pp=target+[0,0,.007]
  if target[2]-actual[2]>.008 or not ik(r,a,pp,q)['ok'] or not mv(r,'contact_retry',a,pp,q,True):r.retreat_home(a);return 'miss',None
  target=pp
 servo=target.copy();servo[2]=max(actual[2],target[2]-.010);r.preclose_servo(a,servo.tolist(),q,max_steps=10);r.steady_close(a)
 held=r.opening(a)>.002
 if held and sh[5] and n:held=mv(r,'lift_short',a,target+[0,0,.033],q,True) and r.opening(a)>.002
 if held:held=mv(r,'lift',a,hi,q,True) and r.opening(a)>.0025
 if not held:
  r.gripper(a,1);r.retreat_home(a);return 'miss',None
 seen=set();tried=0;status='miss';at=None;released=False
 for dp,dq,c in itertools.chain(ds,lands(a,b,sh,y,q,occ)):
  key=tuple(np.round(dp,4))+tuple(np.round(dq,4))
  if key in seen:continue
  seen.add(key)
  if not ik(r,a,dp,dq)['ok']:continue
  tried+=1
  if tried==1 and (abs(x-bx)>.33 or (sh[3][1]>.105 and abs(short(sh[1]))>.68)):
   via=dp+[0,-.082,.030];mv(r,'orient_above_table',a,via,dq,True)
   if r.opening(a)<.002:break
  if mv(r,'transport',a,dp,dq,True):
   if r.opening(a)>.002:at=c.copy();status='placed'
   r.gripper(a,1);released=True
   clear=dp+[0,0,.030]
   if ik(r,a,clear,dq)['ok']:mv(r,'clear_basket',a,clear,dq)
   break
  if tried>=7:break
 if not released and abs(x-bx)>.18 and r.opening(a)>.003:
  released=transfer(r,a,q,sh,b,items,table)
  if released:status='transfer'
 if not released:r.gripper(a,1)
 r.retreat_home(a);return status,at

def policy(robot,memory):
 bins=[];cache=[];H={};W={};S={};mapping={};hist=[];drops=defaultdict(list);scans=0;initial=robot.observe_3d();table=float(initial.get('z_table',.765));table=table if .735<table<.795 else .765
 for o in head(initial,bins,H,table):add(cache,o)
 if bins:
  for sx in (-.292,.292):survey(robot,sx,-.175,bins,H,W,table,cache)
 for t in range(64):
  if robot.remaining_steps()<34:break
  live=head(robot.observe_3d(reobserve=True),bins,H,table);cache=[v for v in cache if nearest(v,live)[1]>.040];items=[dict(v) for v in live+cache];classify(items,H,W,S,mapping,len(bins),table);assign(items,bins,mapping);choices=[]
  for o in items:
   c=o['category'];x=xy(o)
   if c not in mapping:continue
   j=mapping[c];b=bins[j]
   if inside(x,b):continue
   past=[k for k,cat,v in hist if c==cat and np.linalg.norm(x-v)<.043];n=len(past)
   if n>=6:continue
   d=x-b[0];cost=float(d@d)+.18*(x[0]*b[0][0]<-.011)+.22*n+.085*bool(past and past[-1]==t-1)+.025*bool(o.get('wrist'))+.19*bool(o.get('uncertain'))
   choices.append((cost,o,j,n))
  for v in live:
   if not any(inside(xy(v),b) for b in bins):add(cache,v)
  if not choices:
   if scans>=8 or not bins or robot.remaining_steps()<47:break
   sx,sy=[(-.33,-.158),(.33,-.158),(0.,-.177),(-.345,-.241),(.345,-.241),(-.17,-.128),(.17,-.128),(0.,-.251)][scans];scans+=1;survey(robot,sx,sy,bins,H,W,table,cache);continue
  _,o,j,n=min(choices,key=lambda u:u[0]);hist.append((t,o['category'],xy(o).copy()));occ=[xy(v) for v in items if inside(xy(v),bins[j])]+drops[j][-4:]
  status,at=pick(robot,o,j,n,items,table,bins,occ,W)
  if at is not None:drops[j].append(at)
  # Do not keep attacking a wrist coordinate after the object could have shifted. Other cached objects, including close neighbours, survive.
  if status!='blocked' or n:cache=[v for v in cache if np.linalg.norm(xy(v)-xy(o))>.034]
  if o.get('wrist') and status=='miss' and scans<7 and robot.remaining_steps()>135:
   survey(robot,float(np.clip(xy(o)[0],-.37,.37)),float(np.clip(xy(o)[1],-.247,-.13)),bins,H,W,table,cache);scans+=1
 for a in ARMS:
  if robot.remaining_steps()<7:break
  if robot.opening(a)<.82:robot.gripper(a,1)
  s=robot.observe_3d()['state']
  if max(abs(np.asarray(s[a+'_arm_joint_state'])-s['initial'][a]))>.08:robot.retreat_home(a)
 return 'program_complete'
