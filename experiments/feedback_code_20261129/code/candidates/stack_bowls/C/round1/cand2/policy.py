import math
import numpy as np


def _quat(M):
    # Unit quaternion from an orthonormal frame (choose the largest component).
    a,b,c=M[0]; d,e,f=M[1]; g,h,i=M[2]
    v=np.array([1+a+e+i,1+a-e-i,1-a+e-i,1-a-e+i]); k=int(np.argmax(v))
    rows=([v[0],h-f,c-g,d-b],[h-f,v[1],b+d,c+g],[c-g,b+d,v[2],f+h],[d-b,c+g,f+h,v[3]])
    q=np.asarray(rows[k],float); q/=np.linalg.norm(q)
    return (q if q[0]>=0 else -q).tolist()


def _body(b):
    p=np.array(b['p'],dtype=float); cloud=np.asarray(b['cloud'],dtype=float)
    r=b.get('radius')
    if r is None or not np.isfinite(r) or r<.04:
        if cloud.ndim==2 and len(cloud)>20:
            ring=cloud[np.abs(cloud[:,2]-p[2])<.012,:2]
            r=np.percentile(np.linalg.norm(ring-p[:2],axis=1),75) if len(ring)>16 else .073
        else:r=.073
    return p,float(np.clip(r,.059,.083))


def _pose(center,r,ang,beta,pol):
    # ang is measured from the near edge of the table. x is the finger axis,
    # y the closing axis. The inner and outer pad straddle the sloping wall.
    rad=np.array([math.sin(ang),-math.cos(ang),0.]); up=np.array([0.,0.,1.])
    co,si=math.cos(beta),math.sin(beta)
    x=-co*up-si*rad; y=pol*(co*rad-si*up)
    frame=np.column_stack((x,y,np.cross(x,y)))
    tcp=center+rad*(r-.009)-up*.017
    return tcp-.145*x,_quat(frame),rad


def _route(robot,arm,p,q,start=None):
    if start is None: res=robot.check_ik(arm,p,q,details=True)
    else: res=robot.check_ik(arm,p,q,start=start,details=True)
    return res['end'] if res['ok'] else None


def _reach(p,side):
    return math.hypot(p[0]-.36*side,1.12*(p[1]+.53))


def _pair_cost(p,t):
    return min(max(_reach(p,s),_reach(t,s))+.23*(_reach(p,s)+_reach(t,s)) for s in (-1,1))


def _plan(robot,body,top,gap,broad=False):
    c,r=body; u=np.array([0.,0.,1.]); place=top+u*gap
    sides=sorted((-1,1),key=lambda s:max(_reach(c,s),_reach(top,s))+.25*(_reach(c,s)+_reach(top,s)))
    for side in sides:
        if min(side*c[0],side*top[0])<-.25:continue
        arm='right' if side==1 else 'left'
        # Prefer one rigid orientation all the way across. If necessary, use
        # different rim azimuths at pickup and delivery (yaw only during carry).
        degs=(52,82,18,-22,110) if broad else (52,82,18,-22)
        angles=[math.radians(side*x) for x in degs]
        styles=[(30,1),(43,1),(24,-1),(9,1),(38,-1)]
        if broad:styles += [(4,-1),(52,1)]
        for tilt,flip in styles:
            beta=math.radians(tilt); pol=-side*flip
            dst=[]
            for j,ang in enumerate(angles):
                rel,dq,dr=_pose(place,r,ang,beta,pol)
                hov=rel+u*.037
                if not robot.check_ik(arm,hov,dq,kinematic=True,details=True)['ok']:continue
                if not robot.check_ik(arm,rel,dq,kinematic=True,details=True)['ok']:continue
                dst.append((j,ang,hov,rel,dq))
            if not dst:continue
            for k,ang in enumerate(angles):
                w,q,rad=_pose(c,r,ang,beta,pol)
                shift=u*.080+.014*rad
                high=w+shift
                eh=_route(robot,arm,high,q)
                if eh is None:continue
                ew=_route(robot,arm,w,q,eh)
                if ew is None:continue
                el=_route(robot,arm,high,q,ew)
                if el is None:continue
                for j,da,hov,rel,dq in sorted(dst,key=lambda item:abs(item[1]-ang)):
                    mid=None; es=el
                    if np.linalg.norm(c[:2]-top[:2])>.22 or abs(da-ang)>.5:
                        mc=.5*(c+shift+place+.037*u)
                        mw,mq,_=_pose(mc,r,.5*(ang+da),beta,pol)
                        em=_route(robot,arm,mw,mq,el)
                        if em is not None: mid=(mw,mq); es=em
                    ed=_route(robot,arm,hov,dq,es)
                    if ed is None and mid is not None:
                        ed=_route(robot,arm,hov,dq,el); mid=None
                    if ed is None or _route(robot,arm,rel,dq,ed) is None:continue
                    return (arm,high,w,q,mid,hov,rel,dq)
    return None


def _home(robot,arm):
    if robot.opening(arm)<.9:robot.gripper(arm,1)
    return robot.retreat_home(arm)


def _run(robot,plan):
    arm,high,w,q,mid,hov,rel,dq=plan
    if robot.remaining_steps()<110:return False
    if robot.opening(arm)<.9:robot.gripper(arm,1)
    if not robot.move('approach',arm,high,q):return False
    if not robot.move('contact',arm,w,q,slow=True):
        _home(robot,arm);return False
    robot.preclose_servo(arm,w,q,max_steps=4)
    robot.steady_close(arm)
    def put_back():
        if robot.move('recover_source',arm,high,q):
            robot.move('recover_lower',arm,w,q,slow=True)
            robot.gripper(arm,1);robot.move('recover_clear',arm,high,q)
        _home(robot,arm)
        return False
    if not robot.move('lift',arm,high,q,slow=True):return put_back()
    if mid is not None and not robot.move('carry',arm,mid[0],mid[1],slow=True):return put_back()
    if not robot.move('stack_hover',arm,hov,dq,slow=True):return put_back()
    if not robot.move('stack_release_position',arm,rel,dq,slow=True):return put_back()
    robot.step_joint_delta(arm,[0.]*6)
    robot.gripper(arm,1)
    robot.step_joint_delta(arm,[0.]*6)
    if not robot.move('stack_clear',arm,hov,dq,slow=True):return _home(robot,arm)
    return _home(robot,arm)


def _refresh(robot,foot,level,source):
    obs=robot.observe_3d(reobserve=True)['instances']; entries=[(_body(o),o) for o in obs]
    near=[(b,o) for b,o in entries if np.linalg.norm(b[0][:2]-foot[:2])<.047]
    top=foot.copy(); top[2]+=.016*level
    if near:
        b,o=max(near,key=lambda item:item[0][0][2]); off=b[0][:2]-foot[:2]
        top[:2]+=off*min(1.,.026/max(.001,np.linalg.norm(off)))
        cloud=np.asarray(o['cloud'],float)
        if cloud.ndim==2 and len(cloud):
            z=cloud[(np.linalg.norm(cloud[:,:2]-top[:2],axis=1)<.087)&(cloud[:,2]>=foot[2]-.012)&(cloud[:,2]<foot[2]+.055*level+.009),2]
            if len(z)>30:top[2]=float(np.clip(np.percentile(z,97),foot[2]+.008*level,foot[2]+.055*level))
    separate=[b for b,o in entries if np.linalg.norm(b[0][:2]-foot[:2])>.077 and abs(b[0][2]-foot[2])<.04]
    if source is not None and separate:
        i=int(np.argmin([np.linalg.norm(b[0][:2]-source[0][:2]) for b in separate]))
        if np.linalg.norm(separate[i][0][:2]-source[0][:2])<.10:source=separate.pop(i)
    return top,source,separate


def policy(robot,memory):
    obs=robot.observe_3d()['instances']
    if len(obs)!=3:obs=robot.observe_3d(reobserve=True)['instances']
    if len(obs)!=3:return 'three_rims_not_resolved'
    bodies=[_body(o) for o in obs]; up=np.array([0.,0.,1.])
    def order(i):
        p=bodies[i][0]; return sorted([j for j in range(3) if j!=i],key=lambda j:-_pair_cost(bodies[j][0],p))
    def base_cost(i):
        p=bodies[i][0]; a=[_pair_cost(bodies[j][0],p) for j in order(i)]
        return max(a)+.33*sum(a)+.30*p[1]+.12*abs(p[0])
    ranks=sorted(range(3),key=base_cost); choice=None; partial=None
    for i in ranks:
        p=bodies[i][0]; j,k=order(i)
        first=_plan(robot,bodies[j],p,.042)
        if first is None:continue
        partial=(p,j,k,first,None)
        second=_plan(robot,bodies[k],p+.017*up,.042)
        if second is not None:
            choice=(p,j,k,first,second);break
    if choice is None:
        # Make a reachable base if all original supports require cross-body
        # delivery. Keep the new support clear of both unhandled bowls.
        for i in ranks:
            if robot.remaining_steps()<460:break
            j,k=order(i); p=bodies[i][0]
            sites=[np.array([x,y,p[2]]) for y in (-.17,-.24,-.10) for x in (0.,-.055,.055)]
            sites=[s for s in sites if min(np.linalg.norm(s[:2]-bodies[a][0][:2]) for a in (j,k))>.17 and np.linalg.norm(s[:2]-p[:2])>.10]
            if not sites:continue
            s=min(sites,key=lambda s:max(_pair_cost(bodies[a][0],s) for a in (i,j,k))+.15*np.linalg.norm(s-p))
            reloc=_plan(robot,bodies[i],s,.012)
            if reloc is None:continue
            one=_plan(robot,bodies[j],s,.042); two=_plan(robot,bodies[k],s+.017*up,.042) if one else None
            if two is None:continue
            if not _run(robot,reloc):return 'base_relocation_interrupted'
            fresh=robot.observe_3d(reobserve=True)['instances']; close=[_body(b)[0] for b in fresh if np.linalg.norm(np.asarray(b['p'][:2])-s[:2])<.075]
            if not close:return 'relocated_support_not_resolved'
            s=min(close,key=lambda t:np.linalg.norm(t-s));one=_plan(robot,bodies[j],s,.042,True)
            if one is None:return 'relocated_approach_rejected'
            choice=(s,j,k,one,None);break
    if choice is None:choice=partial
    if choice is None:return 'no_transfer_route'
    foot,j,k,first,backup=choice
    if not _run(robot,first):return 'first_transfer_interrupted'
    top,source,miss=_refresh(robot,foot,1,bodies[k])
    if len(miss)==1 and robot.remaining_steps()>365:
        fix=_plan(robot,miss[0],foot,.040,True)
        if fix is not None and _run(robot,fix):top,source,miss=_refresh(robot,foot,1,source)
    second=_plan(robot,source,top,.042,True)
    if second is None and backup is not None and np.linalg.norm(source[0]-bodies[k][0])<.006 and np.linalg.norm(top-(foot+.017*up))<.012:second=backup
    if second is None:return 'top_transfer_unreachable'
    if not _run(robot,second):return 'top_transfer_interrupted'
    if robot.remaining_steps()>225:
        measured,_,miss=_refresh(robot,foot,1,None)
        if len(miss)==1:
            fix=_plan(robot,miss[0],measured,.042,True)
            if fix is not None:_run(robot,fix)
    return 'stack_sequence_complete'
