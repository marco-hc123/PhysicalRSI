import math
import itertools
import numpy as np


def norm(v):
    return float(np.linalg.norm(v))


def unit(v):
    v=np.asarray(v,float)
    return v/max(norm(v),1.e-9)


def mat(q):
    w,x,y,z=unit(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)],[2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)],[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def quat(R):
    a,b,c=R.diagonal()
    k=int(np.argmax([1+a+b+c,1+a-b-c,1-a+b-c,1-a-b+c]))
    if k==0:q=[1+a+b+c,R[2,1]-R[1,2],R[0,2]-R[2,0],R[1,0]-R[0,1]]
    elif k==1:q=[R[2,1]-R[1,2],1+a-b-c,R[0,1]+R[1,0],R[0,2]+R[2,0]]
    elif k==2:q=[R[0,2]-R[2,0],R[0,1]+R[1,0],1-a+b-c,R[1,2]+R[2,1]]
    else:q=[R[1,0]-R[0,1],R[0,2]+R[2,0],R[1,2]+R[2,1],1-a-b+c]
    q=unit(q)
    return (q if q[0]>=0 else -q).tolist()


def base(a):
    return mat([.613,-.3593,.6163,.3392] if a=='left' else [.3814,-.6197,.3785,.572])


def yaw(R,t):
    c,s=math.cos(t),math.sin(t)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]])@R


def aim(R,d):
    return yaw(R,math.atan2(d[1],d[0])-math.atan2(R[1,1],R[0,1]))


def tilt(R,v,deg):
    if not deg:return R
    x,y=unit(v);a=np.array([y,-x,0.]);ang=math.radians(deg);c=math.cos(ang);s=math.sin(ang)
    K=np.array([[0,0,-x],[0,0,-y],[x,y,0]])
    return (c*np.eye(3)+(1-c)*np.outer(a,a)+s*K)@R


def pts(o):
    P=np.asarray(o.get('cloud',[]),float).reshape(-1,3)
    return P[np.isfinite(P).all(axis=1)]


def xy(o):
    return np.asarray(o['p'][:2],float)


def basket(o,t):
    p=xy(o);P=pts(o);d=np.asarray(o.get('d',[])).ravel();size=np.array([.19,.135]);rim=t+.062
    if len(d)>=2:size=np.clip(d[:2],.095,.30)
    axis=np.array([1.,0.])
    if len(P)>15:
        lo,hi=np.percentile(P,[1,99],axis=0);rim=float(np.clip(hi[2],t+.032,t+.115))
        if np.min(hi[:2]-lo[:2])>.064:
            p=p+np.clip(.5*(lo[:2]+hi[:2])-p,-.034,.034)
            size=np.clip(hi[:2]-lo[:2],.085,.30)
    if size[1]>size[0]:axis=np.array([0.,1.])
    return {'p':p,'size':size,'rim':rim,'axis':axis}


def inside(o,b):
    return bool(np.all(np.abs(xy(o)-b['p'])<b['size']*.5-.004))


def routecost(p,b):
    return min(norm(p-b)+3.7*max(0.,-s*p[0]-.035)+4.8*max(0.,-s*b[0]-.038) for s in (-1,1))


def assign(items,B,A,fixed):
    cats=sorted(set(o['category'] for o in items)-set(fixed),key=lambda c:(-sum(o['category']==c for o in items),c))
    avail=[i for i in range(len(B)) if i not in fixed.values()];cats=cats[:len(avail)]
    def cost(c,i):
        b=B[i];ds=[routecost(xy(o),b['p'])-2.*inside(o,b) for o in items if o['category']==c]
        return sum(ds)+.6*max(ds)-.045*(A.get(c)==i)
    best=min(itertools.permutations(avail,len(cats)),key=lambda perm:sum(cost(c,i) for c,i in zip(cats,perm)))
    A.clear();A.update(fixed);A.update(zip(cats,best))


def geometry(o,t,n):
    P=pts(o)
    if len(P)<4:return None
    F=P[P[:,2]>=t+.001];P=F if len(F)>=max(5,.2*len(P)) else P
    m=P[:,:2].mean(axis=0);U=P[:,:2]-m;ev,E=np.linalg.eigh(U.T@U);V=U@E
    lo,hi=np.percentile(V,[2,98],axis=0);mid=(lo+hi)*.5;ctr=m+E@mid
    along=mid[1]+(0,.10,-.13,.18)[n%4]*(hi[1]-lo[1]);strip=np.abs(V[:,1]-along)<.014
    across=np.median(V[strip,0]) if np.sum(strip)>=4 else mid[0]
    p=m+E@np.array([across,along]);ds=np.linalg.norm(P[:,:2]-p,axis=1);minor=E[:,0];ratio=ev[1]/max(ev[0],1.e-9)
    if min(ds)>.008:
        close=np.where(ds<=min(ds)+.008)[0];k=close[int(np.argmax(P[close,2]))];near=np.linalg.norm(P[:,:2]-P[k,:2],axis=1)<.012
        p=np.median(P[near,:2],axis=0);ds=np.linalg.norm(P[:,:2]-p,axis=1)
        if near.sum()>7 and ratio<2.5:
            L=P[near,:2]-p;v,M=np.linalg.eigh(L.T@L)
            if v[1]>2*v[0]:minor=M[:,0];ratio=2.
    sel=ds<.016
    if sel.sum()<5:sel=ds<max(.024,np.min(ds)+.003)
    h=float(np.clip(np.percentile(P[sel,2],90)-t,.005,.13));length=float(max(hi-lo));width=float(min(hi-lo))
    floor=.0065 if width<.021 else .010
    z=t+max(floor,min(h*.51,h-.003))+(0.,-.0025,.004,-.003)[n%4]
    return (np.r_[p,z],minor,ratio,length,ctr,h,width)


def kin(rb,a,p,q):
    r=rb.check_ik(a,p.tolist(),q,details=True,kinematic=True)
    return float(r['joint_cost']) if r['ok'] else None


def path(rb,a,p,q,start=None):
    if start is None:r=rb.check_ik(a,p.tolist(),q,details=True)
    else:r=rb.check_ik(a,p.tolist(),q,start=start,details=True)
    return r if r['ok'] else None


def direction(a,p,back):
    return unit(p-np.array([-.31 if a=='left' else .31,-.44*back]))


def sources(rb,a,g,b,n,back):
    tcp,minor,ratio,length,ctr,h,width=g;R=base(a);v=direction(a,tcp[:2],back)
    flats=[]
    if ratio>1.35:flats=[(aim(R,minor),0.),(aim(R,-minor),0.)]
    pen=ratio>2.5 and length>.061
    penbias=3.8 if pen else (.85 if ratio>1.35 else 0.)
    flats.extend([(R,penbias),(yaw(R,math.pi/2),penbias+.3),(yaw(R,-math.pi/2),penbias+.3)])
    if n and pen:flats.extend([(yaw(aim(R,minor),.27),.45),(yaw(aim(R,-minor),-.27),.45)])
    out=[]
    for j,(F,bias) in enumerate(flats):
        for deg in (0,25,44):
            S=tilt(F,v,deg);q=quat(S);pt=tcp.copy()
            pt[2]+=.008*abs(S[2,1])
            w=pt-.145*S[:,0];high=w.copy();high[2]+=max(.062,min(.145,b['rim']+.042-pt[2]))
            c=kin(rb,a,w,q)
            if c is None:continue
            d=kin(rb,a,high,q)
            if d is None:continue
            score=.55*c+.45*d+bias+.029*deg+.006*j
            out.append((score,w,high,S,q,pt))
    return sorted(out,key=lambda e:e[0])


def destinations(rb,a,g,b,S,pt,back,occ,stage):
    tcp,minor,ratio,length,ctr,h,width=g;F=base(a);axis=b['axis'];short=np.array([-axis[1],axis[0]]);v=direction(a,b['p'],back)
    offset=ctr-tcp[:2];offset=offset*min(1.,.037/max(.0001,norm(offset)))
    objvec=S.T@np.r_[offset,0.]
    prefer=ratio>1.65 and length>.065 and not stage
    same=aim(F,S[:2,1]);flats=[same,F,aim(F,short),aim(F,-short)] if not prefer else [aim(F,short),aim(F,-short),same,F]
    x=b['p'].copy()
    if occ and length<.09 and not stage:x+=axis*(.021 if occ%2 else -.021)
    x+=np.array([0.,.004*back]) if not stage else 0.
    z=b['rim']+(.04 if not stage else max(.028,.6*h))
    out=[];seen=set()
    for drift in (0.,.020,.033):
        for j,F0 in enumerate(flats):
            for deg in (26,0,44,59,69):
                H=tilt(F0,v,deg);q=quat(H);off=(H@objvec)[:2];p2=x-drift*v-off
                # Keep the grasp point itself over the opening, too.
                p2=b['p']+np.clip(p2-b['p'],-b['size']*.28,b['size']*.28)
                zz=z+(.011 if length>.085 and deg>=44 else 0.)-(.008 if drift else 0.)
                p=np.r_[p2,zz]-.145*H[:,0];key=tuple(np.round(np.r_[p,q],3))
                if key in seen:continue
                seen.add(key);k=kin(rb,a,p,q)
                if k is not None:
                    angle=1.-float(np.clip((np.trace(S.T@H)-1)*.5,-1.,1.))
                    score=.50*k+2.1*angle+drift*22.+.009*abs(deg-18)
                    if prefer and j>=2:score+=1.25*abs(np.dot(H[:2,1],axis))
                    out.append((score,p,q))
        if len(out)>=5:break
    return sorted(out,key=lambda e:e[0])


def prepare(rb,a,g,b,n,back,occ,stage):
    opts=sources(rb,a,g,b,n,back)
    for _,w,hi,S,q,pt in opts:
        ph=path(rb,a,hi,q)
        if ph is None:continue
        pc=path(rb,a,w,q,ph['end'])
        if pc is None:continue
        dest=destinations(rb,a,g,b,S,pt,back,occ,stage)
        if not dest:continue
        best=None;cnt=0
        for i,(bias,p,dq) in enumerate(dest):
            pr=path(rb,a,p,dq,ph['end'])
            if pr is None:continue
            val=float(pr['length'])+bias
            if best is None or val<best[0]:best=(val,i)
            cnt+=1
            if cnt>=3:break
        if best is not None:
            i=best[1];dest=[dest[i]]+dest[:i]+dest[i+1:]
            return w,hi,q,dest
    return None


def staging(items,B,b,t,back):
    center=np.median(np.array([bb['p'] for bb in B]),axis=0);y=center[1]-back*.21
    cs=[np.array([x,y-back*dy]) for x in (0.,.045,-.045) for dy in (0.,.055,-.032)]
    def free(p):
        d=min([norm(p-xy(o)) for o in items]+[.3]);return min(.11,d)-.22*abs(p[0])
    return {'p':max(cs,key=free),'size':np.array([.11,.10]),'rim':t,'axis':np.array([1.,0.])}


def clear_arm(rb,a,B,t,back):
    if B:
        sign=-1. if a=='left' else 1.;y=np.median([bb['p'][1] for bb in B])-back*.31;S=base(a);q=quat(S)
        for xx in (.39,.34):
            w=np.array([xx*sign,y,t+.115])-.145*S[:,0]
            if rb.check_ik(a,w.tolist(),q) and rb.move('clear_view',a,w.tolist(),q):return True
    return bool(rb.retreat_home(a))


def policy(robot,memory):
    ob=robot.observe_3d();t=float(ob.get('z_table',.765));B=[];A={};fixed={};tracks=[];history=[];hand=None;last=None;idle=0;clear={'left':False,'right':False};back=1.;lastcat=None
    for cycle in range(55):
        if robot.remaining_steps()<13:break
        scene=ob.get('instances',[])
        for o in sorted((o for o in scene if o['category']=='basket'),key=lambda o:xy(o)[0]):
            if not any(norm(xy(o)-bb['p'])<.083 for bb in B) and len(B)<3:B.append(basket(o,t))
        for tr in tracks:tr[1]+=1
        for o in scene:
            if o['category']=='basket' or len(pts(o))<4:continue
            near=[tr for tr in tracks if tr[1]>0 and tr[0]['category']==o['category'] and norm(xy(tr[0])-xy(o))<.042]
            if near:
                tr=min(near,key=lambda r:norm(xy(r[0])-xy(o)));tr[:]=[o,0]
            else:tracks.append([o,0])
        tracks=[r for r in tracks if r[1]<=3];items=[tr[0] for tr in tracks]
        assign(items,B,A,fixed)
        outside=[o for o in items if not any(inside(o,bb) for bb in B)]
        if B and outside:back=1. if np.mean([bb['p'][1] for bb in B])>=np.median([xy(o)[1] for o in outside]) else -1.
        cand=[]
        for o,age in tracks:
            cat=o['category'];p=xy(o)
            if cat not in A:continue
            b=B[A[cat]]
            if inside(o,b):
                fixed[cat]=A[cat];continue
            old=[r for r in history if r[0]==cat and norm(r[1]-p)<.031];n=len(old)
            if n>=6:continue
            g=geometry(o,t,n)
            if g is None:continue
            occ=sum(x['category']==cat and inside(x,b) for x in items)
            for a,s in [('left',-1.),('right',1.)]:
                src=max(0.,-s*p[0]-.026);dst=max(0.,-s*b['p'][0]-.028)
                near=.38*norm(hand-p) if last==a and hand is not None else .063
                val=norm(p-b['p'])+3.4*src+3.8*dst+near+.20*n+.067*age-.060*min(occ,2)-.030*(cat==lastcat)+.029*(g[3]>.09)
                if old and old[-1][2]==a:val+=.075
                cand.append((val,o,a,b,g,n,occ,False))
                if abs(p[0])>.085 and (dst>.04 or src>.045) and not any(r[3]=='staged' for r in old):
                    mid=staging(items,B,b,t,back)
                    cand.append((1.65+3.*src+.25*n+near,o,a,mid,g,n,0,True))
        acted=False;prep_misses=[]
        for _,o,a,b,g,n,occ,stage in sorted(cand,key=lambda c:c[0]):
            if robot.remaining_steps()<12:break
            plan=prepare(robot,a,g,b,n,back,occ,stage)
            if plan is None:
                prep_misses.append((o,a));continue
            w,hi,q,dest=plan
            rec=[o['category'],xy(o).copy(),a,'tried'];history.append(rec)
            acted=True;clear[a]=False;last=a;lastcat=o['category'];hand=g[0][:2].copy();idle=0
            if robot.opening(a)<.82:robot.gripper(a,1)
            if not robot.move('approach',a,hi.tolist(),q):break
            if not robot.move('contact',a,w.tolist(),q):break
            robot.preclose_servo(a,w.tolist(),q,max_steps=4)
            robot.steady_close(a)
            lifted=robot.move('lift',a,hi.tolist(),q)
            if not lifted:
                mid=w+[0.,0.,.041]
                lifted=bool(robot.move('lift',a,mid.tolist(),q,slow=True))
            sent=False
            if lifted and (robot.opening(a)>.004 or g[6]<.020):
                failed=0
                for _,p,dq in dest:
                    if robot.remaining_steps()<4 or failed>=2:break
                    if not robot.check_ik(a,p.tolist(),dq):continue
                    if robot.move('transport',a,p.tolist(),dq):
                        robot.gripper(a,1);sent=True;rec[3]='staged' if stage else 'sent';hand=b['p'].copy()
                        if not stage:fixed[o['category']]=A[o['category']]
                        tracks=[r for r in tracks if r[0] is not o]
                        break
                    failed+=1
            if not sent:
                if not lifted or (robot.opening(a)>.01 and robot.remaining_steps()>15):
                    robot.move('recover_above_source',a,hi.tolist(),q)
                robot.gripper(a,1)
            break
        if not acted:
            idle+=1
            if idle>4 or robot.remaining_steps()<22:break
            # Move a potential occluder away from the source region, not just back over the objects at home.
            order=[last] if last is not None else []
            order+=['left','right'];moved=False
            for a in order:
                if not clear[a]:
                    clear[a]=clear_arm(robot,a,B,t,back);moved=True;break
            if not moved and idle>=3:break
            for o,a in prep_misses:
                if a==('left' if xy(o)[0]<0 else 'right'):history.append([o['category'],xy(o).copy(),a,'replan'])
            hand=None
        ob=robot.observe_3d(reobserve=True)
    return 'program_complete'
