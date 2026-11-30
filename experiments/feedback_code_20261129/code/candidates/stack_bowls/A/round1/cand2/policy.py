import math
import numpy as np


def rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])


def arm_rot(arm):
    q = np.array([.613,-.3593,.6163,.3392] if arm == 'left' else [.3814,-.6197,.3785,.572])
    w,x,y,z = q / np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-w*z),2*(x*z+w*y)], [2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)], [2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]])


def quat(R):
    # Largest eigenvector of the symmetric rotation-to-quaternion matrix, xyzw.
    a,b,c = R[0]; d,e,f = R[1]; g,h,i = R[2]
    K = np.array([[a-e-i,b+d,c+g,h-f],[b+d,e-a-i,f+h,c-g],[c+g,f+h,i-a-e,d-b],[h-f,c-g,d-b,a+e+i]])
    q = np.linalg.eigh(K)[1][:,-1][[3,0,1,2]]
    return (q if q[0]>=0 else -q).tolist()


def describe(o,table):
    p = np.asarray(o['p'],dtype=float).reshape(-1)[:3].copy()
    if len(p)!=3 or not np.all(np.isfinite(p)):
        return None
    r0 = o.get('radius')
    r = float(r0) if r0 is not None and .022<float(r0)<.145 else .063
    v = np.asarray(o.get('cloud',[]),dtype=float).reshape(-1,3)
    if len(v):
        v = v[np.isfinite(v).all(1) & (np.linalg.norm(v[:,:2]-p[:2],axis=1)<max(.11,r*1.55)) & (v[:,2]>table+.003) & (v[:,2]<table+.19)]
    if len(v)>=20:
        z = float(np.percentile(v[:,2],97.5))
        top = v[(v[:,2]>=z-.006) & (v[:,2]<=z+.007),:2]
        if z>table+.018:
            p[2] = z
        if len(top)>=10:
            # Use a circle fit only with angular support; otherwise retain the detector center.
            u = top-p[:2]
            if len(u)>600:
                u=u[::int(math.ceil(len(u)/600.))]
            sel=u
            for _ in range(2):
                if len(sel)<8: break
                A=np.column_stack((2*sel,np.ones(len(sel))))
                sol=np.linalg.lstsq(A,(sel*sel).sum(1),rcond=None)[0]
                off=sol[:2]; rad=np.linalg.norm(u-off,axis=1); rr=float(np.median(rad))
                err=np.abs(rad-rr)
                cv=np.linalg.eigvalsh(np.cov(sel.T))
                if cv[0]>.042*rr*rr and .025<rr<.14 and np.linalg.norm(off)<min(.036,.58*r) and np.median(err)<.006:
                    p[:2]+=.88*off
                    r=rr
                    break
                sel=u[err<=np.percentile(err,78)]
    return {'p':p,'r':r,'h':float(np.clip(p[2]-table,.029,.095))}


def sight(robot,new=False):
    obs=robot.observe_3d(reobserve=new)
    entries=list(obs['instances'])
    labels=[v for v in entries if 'bowl' in (str(v.get('category',''))+' '+str(v.get('name',''))).lower()]
    if labels: entries=labels
    result=[]
    for e in entries:
        item=describe(e,float(obs['z_table']))
        if item is not None: result.append(item)
    return result


def distance(a,b):
    return float(np.linalg.norm(a['p'][:2]-b['p'][:2]))


def route(robot,arm,pos,q,start):
    if start is None: v=robot.check_ik(arm,pos,q,details=True)
    else: v=robot.check_ik(arm,pos,q,start=start,details=True)
    return v


def delivery(robot,s,b,P,start,deep):
    # Rigidly transform the measured grasp offset with the wrist yaw, keeping the bowl upright.
    arm,R,w,angle=P['arm'],P['R'],P['w'],P['angle']
    gap=max(.032,P['depth']+.014)
    offset=w-s['p']
    angles=[0.,-angle,40.,-40.]
    if deep: angles += [80.,-80.,135.,-135.,180.]
    seen=set()
    for deg in angles:
        if round(deg,1) in seen: continue
        seen.add(round(deg,1))
        Y=rz(math.radians(deg)); q=quat(Y@R)
        anchor=b['p']+Y@offset
        variants=[(gap,max(.027,s['h']+.009-gap)),(gap,.017)]
        if deep: variants += [(max(.047,gap),.023),(.029,.014)]
        for dz,over in variants:
            put=anchor+np.array([0.,0.,dz]); hover=put+[0.,0.,over]
            h=route(robot,arm,hover,q,start)
            if not h['ok']: continue
            u=route(robot,arm,put,q,h['end'])
            if u['ok']:
                return (hover,put,q)
    return None


def plan(robot,s,b,banned,deep):
    sx,bx=s['p'][0],b['p'][0]
    def arm_cost(a):
        home=-.28 if a=='left' else .28
        return max(abs(sx-home),abs(bx-home))+.3*abs(sx-home)
    arms=sorted(['left','right'],key=arm_cost)
    # Patterns are interleaved across arms: a hard delivery on one side need not imply a hard transfer.
    for k in range(13 if deep else 4):
        for arm in arms:
            if (arm,k) in banned: continue
            side=-1 if arm=='left' else 1
            B=arm_rot(arm); sign=-side
            y=B[:2,1]*sign
            straight=math.degrees(math.atan2(0.,float(side))-math.atan2(y[1],y[0]))
            straight=(straight+180)%360-180
            patterns=[(straight,1,0.),(0.,1,0.),(straight-side*36.,1,0.),(0.,-1,0.),(straight,1,.24),(straight,-1,0.),(straight+side*52.,1,0.),(straight-side*72.,1,.20),(straight-side*37.,-1,0.),(straight+side*75.,-1,0.),(0.,1,.32),(straight+180.,-1,0.),(straight-side*90.,1,0.)]
            angle,face,tilt=patterns[k]
            c,t=math.cos(tilt),math.sin(tilt)
            R=np.array([[1.,0.,0.],[0.,c,-t],[0.,t,c]])@rz(math.radians(angle))@B
            radial=R[:2,1]*sign*face; radial=radial/np.linalg.norm(radial)
            depth=float(np.clip(s['h']*.30,.010,.019))
            if banned or k>=4: depth=min(depth+.004,s['h']-.012)
            tcp=s['p']+np.r_[radial*(s['r']-.34*depth),-depth]
            w=tcp-.145*R[:,0]; q=quat(R)
            if not robot.check_ik(arm,w,q,details=True,kinematic=True)['ok']: continue
            lift=float(np.clip(b['p'][2]-s['p'][2]+s['h']+.015,.060,.105))
            for up in (lift,.048):
                high=w+[0.,0.,up]; a=route(robot,arm,high,q,None)
                if not a['ok']: continue
                g=route(robot,arm,w,q,a['end'])
                if not g['ok']: continue
                P={'arm':arm,'key':(arm,k),'w':w,'q':q,'high':high,'R':R,'angle':angle,'depth':depth}
                # At lift the gripper is back at the approach pose. Verify the loaded moves again at execution.
                D=delivery(robot,s,b,P,a['end'],deep)
                if D is not None:
                    P['delivery']=D
                    return P
                break
    return None


def raised(b,z):
    d=dict(b); d['p']=b['p']+np.array([0.,0.,z]); return d


def select(robot,items):
    indices=list(range(3))
    def base_cost(i):
        return 1.7*abs(items[i]['p'][0])+sum(distance(items[i],items[j]) for j in indices)*.45
    fallback=None
    for deep in (False,True):
        for i in sorted(indices,key=base_cost):
            b=items[i]; others=sorted([j for j in indices if j!=i],key=lambda j:-distance(items[j],b))
            for order in (others,others[::-1]):
                j,k=order
                first=plan(robot,items[j],b,set(),deep)
                if first is None: continue
                if fallback is None: fallback=(i,list(order),first)
                second=plan(robot,items[k],raised(b,.014),set(),deep)
                if second is not None: return i,list(order),first
    return fallback


def execute(robot,s,b,P):
    a,w,q,high=P['arm'],P['w'],P['q'],P['high']
    def recover():
        # Return a possibly held bowl above its source before opening, whenever reachable.
        if robot.move('recover_source',a,high,q):
            robot.move('recover_lower',a,w+[0.,0.,.012],q,slow=True)
            robot.gripper(a,1)
            robot.move('recover_clear',a,high,q)
        else:
            robot.gripper(a,1)
        return robot.retreat_home(a)
    if not robot.move('approach',a,high,q): return False,robot.retreat_home(a)
    if not robot.move('contact',a,w,q,slow=True): return False,robot.retreat_home(a)
    robot.steady_close(a)
    if not robot.move('lift',a,high,q): return False,recover()
    hover,put,dq=P['delivery']
    if not robot.move('stack_hover',a,hover,dq):
        D=delivery(robot,s,b,P,None,True)
        if D is None: return False,recover()
        hover,put,dq=D
        if not robot.move('stack_hover',a,hover,dq): return False,recover()
    if not robot.move('stack_release_position',a,put,dq,slow=True): return False,recover()
    robot.step_joint_delta(a,[0.]*6)
    robot.gripper(a,1)
    if not robot.move('stack_clear',a,hover,dq):
        robot.move('stack_clear',a,put+[0.,0.,.026],dq)
    return True,robot.retreat_home(a)


def policy(robot,memory):
    items=sight(robot)
    if len(items)!=3: items=sight(robot,True)
    if len(items)!=3: return 'three_bowls_not_resolved'
    for a in ('left','right'): robot.gripper(a,1)
    selected=select(robot,items)
    if selected is None: return 'no_reachable_transfer'
    i,pending,first=selected
    bottom=items[i]; b=raised(bottom,0.); count=0
    bans={j:set() for j in pending}; tries={j:0 for j in pending}
    while pending and robot.remaining_steps()>=75:
        j=pending.pop(0); s=items[j]
        P=first; first=None
        if P is None: P=plan(robot,s,b,bans[j],True)
        if P is None: continue
        tries[j]+=1; bans[j].add(P['key'])
        released,home=execute(robot,s,b,P)
        if not home:
            robot.gripper(P['arm'],1)
            if not robot.retreat_home(P['arm']): return 'home_route_rejected'
        if not released:
            if tries[j]<3: pending.append(j)
            continue
        observed=sight(robot,True)
        near=[v for v in observed if distance(v,bottom)<.040]
        leftover=[v for v in observed if distance(v,s)<min(.049,.42*distance(b,s)) and distance(v,b)>.060]
        if leftover:
            items[j]=min(leftover,key=lambda v:distance(v,s))
            if tries[j]<3: pending.append(j)
        else:
            count+=1
        b=raised(bottom,.014*count)
        if near:
            top=max(near,key=lambda v:v['p'][2])
            b['p'][:2]=bottom['p'][:2]+np.clip(top['p'][:2]-bottom['p'][:2],-.020,.020)*.8
            b['p'][2]=float(np.clip(max(top['p'][2],b['p'][2]-.004),bottom['p'][2]-.003,bottom['p'][2]+.060))
        for k in pending:
            if k==j: continue
            matches=[v for v in observed if distance(v,items[k])<.038 and distance(v,b)>.058]
            if matches: items[k]=min(matches,key=lambda v:distance(v,items[k]))
    return 'transfers_finished' if count==2 else 'returned_open'
