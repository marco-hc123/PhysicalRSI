import math
import numpy as np


def matrix(q):
    w,x,y,z = np.asarray(q, dtype=float) / np.linalg.norm(q)
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)], [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)], [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])


def spin(q, angle):
    w,x,y,z = q
    c,s = math.cos(angle/2),math.sin(angle/2)
    r = np.array([c*w-s*z,c*x-s*y,c*y+s*x,c*z+s*w])
    return (r * (1 if r[0]>=0 else -1) / np.linalg.norm(r)).tolist()


def rz(v,a):
    c,s = math.cos(a), math.sin(a)
    return np.array([c*v[0]-s*v[1], s*v[0]+c*v[1], v[2]])


def up(pos,h):
    return pos + np.array([0.,0.,h])


def rim(instance):
    p = np.array(instance['p'],dtype=float).reshape(-1)[:3].copy()
    if p.size!=3 or not np.all(np.isfinite(p)):
        return None
    rad = float(instance.get('radius') or 0.)
    valid_r = .022 < rad < .18
    a = np.asarray(instance.get('cloud',[]),dtype=float)
    if a.ndim == 2 and a.shape[1]>=3:
        a = a[:,:3]
        a = a[np.isfinite(a).all(axis=1)]
        a = a[(np.linalg.norm(a[:,:2]-p[:2],axis=1) < (rad+.035 if valid_r else .17)) & (abs(a[:,2]-p[2])<.085)]
    else:
        a = np.empty((0,3))
    if len(a)>=24:
        top = np.percentile(a[:,2],97.5)
        band = a[(a[:,2]>=top-.0045) & (a[:,2]<=top+.005),:2] - p[:2]
        if not valid_r:
            rad = np.percentile(np.linalg.norm(a[:,:2]-p[:2],axis=1),96)
        if len(band)>=16:
            # Accept a circle correction only for a well sampled, ring-like band.
            coef = np.linalg.lstsq(np.column_stack((2*band,np.ones(len(band)))),(band*band).sum(axis=1),rcond=None)[0]
            shift = coef[:2]
            rel = band-shift
            rr = np.linalg.norm(rel,axis=1)
            est = np.median(rr)
            bins = np.floor((np.arctan2(rel[:,1],rel[:,0])+math.pi)*6/math.pi).astype(int)%12
            if len(np.unique(bins))>=8 and np.linalg.norm(shift)<.027 and .022<est<.17 and np.percentile(abs(rr-est),80)<.005 and (not valid_r or abs(est-rad)<.018):
                p[:2] += shift * (.65 if valid_r else 1.)
                rad = .25*rad+.75*est
        if p[2]-.008 <= top <= p[2]+.067:
            p[2] = max(p[2],top)
    if not np.isfinite(rad) or not .022<rad<.18:
        rad=.062
    return p,float(rad)


def read(robot,fresh=False):
    items = robot.observe_3d(reobserve=fresh).get('instances',[])
    named = [i for i in items if 'bowl' in (str(i.get('category',''))+' '+str(i.get('name',''))).lower()]
    if named and (len(named)>=3 or len(items)!=3):
        items=named
    out=[]
    for item in items:
        if 'p' in item:
            b=rim(item)
            if b is not None: out.append(b)
    return out


def path(robot,arm,pos,q,start=None):
    if start is None:
        return robot.check_ik(arm,pos.tolist(),q,details=True)
    return robot.check_ik(arm,pos.tolist(),q,start=start,details=True)


def delivery(robot,arm,w,q,src,dst,start=None):
    for degrees in (0,-35,35,-70,70,-105,105,180):
        a=math.radians(degrees)
        dq=spin(q,a)
        release=dst+rz(w-src,a)
        if not robot.check_ik(arm,release.tolist(),dq,details=True,kinematic=True)['ok']:
            continue
        for rise in (.072,.045,.025):
            hover=up(release,rise)
            h=path(robot,arm,hover,dq,start)
            if h['ok'] and path(robot,arm,release,dq,h['end'])['ok']:
                return hover,release,dq
    return None


def plan(robot,bowl,dst,others,attempt):
    src,r=bowl
    qs={'left':[.613,-.3593,.6163,.3392],'right':[.3814,-.6197,.3785,.572]}
    groups=((0,),(-40,40),(-85,85,180)) if attempt==0 else ((-32,32),(0,),(-75,75,180))
    for group in groups:
        choices=[]
        for arm,q0 in qs.items():
            m=matrix(q0)
            for degrees in group:
                a=math.radians(degrees)+(math.pi if arm=='left' else 0.)
                n=np.array([math.cos(a),math.sin(a),0.])
                pinch=up(src+n*r,-.009 if attempt==0 else -.012)
                bias=0.
                for c,rr in others:
                    gap=np.linalg.norm(pinch[:2]-c[:2])-rr
                    bias+=10.*max(0.,.035-gap)
                for flip in (0.,math.pi):
                    dq=spin(q0,a-math.atan2(m[1,1],m[0,1])+flip)
                    w=pinch-.145*matrix(dq)[:,0]
                    ik=robot.check_ik(arm,w.tolist(),dq,details=True,kinematic=True)
                    if ik['ok']:
                        cost=float(ik['joint_cost'])+bias
                        choices.append((cost,arm,w,dq))
        for _,arm,w,q in sorted(choices,key=lambda v:v[0]):
            for h in (max(.08,1.02-w[2]),.057):
                high=up(w,h)
                approach=path(robot,arm,high,q)
                if not approach['ok'] or not path(robot,arm,w,q,approach['end'])['ok']:
                    continue
                d=delivery(robot,arm,w,q,src,dst,approach['end'])
                if d is not None:
                    return arm,w,q,high,d
    return None


def carry(robot,p,src,dst):
    arm,w,q,high,d=p
    def move(phase,pos,quat,slow=False):
        return robot.move(phase,arm,pos.tolist(),quat,slow=slow)
    robot.gripper(arm,1)
    if not move('approach',high,q) or not move('contact',w,q):
        return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
    robot.gripper(arm,0)
    def replace():
        if move('return_above_source',high,q) and move('replace_source',w,q,True):
            robot.gripper(arm,1)
            move('clear_source',high,q)
            return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
        return 'source_return_rejected'
    if not move('lift',high,q):
        # At or near the original support; lower back to the pinch pose.
        if move('restore_contact',w,q):
            robot.gripper(arm,1)
            move('clear_source',high,q)
            return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
        return replace()
    for k in range(2):
        hover,release,dq=d
        if move('stack_hover',hover,dq) and move('stack_release_position',release,dq,True):
            robot.step_joint_delta(arm,[0.]*6)
            robot.gripper(arm,1)
            if not move('stack_clear',hover,dq):
                move('short_clear',up(release,.032),dq)
            return 'placed' if robot.retreat_home(arm) else 'retreat_rejected'
        if k==0:
            d=delivery(robot,arm,w,q,src,dst)
            if d is None: break
    return replace()


def policy(robot,memory):
    bowls=read(robot)
    if len(bowls)!=3: bowls=read(robot,True)
    if len(bowls)!=3: return 'three_rims_not_resolved'
    base=min(range(3),key=lambda i:abs(bowls[i][0][0]))
    bottom=bowls[base][0].copy()
    top=bottom.copy()
    pending=sorted([i for i in range(3) if i!=base],key=lambda i:np.linalg.norm(bowls[i][0][:2]-bottom[:2]))
    tries=[0]*3
    used=set()
    missed=False
    while pending:
        if robot.remaining_steps()<120: return 'terminal_action_reserve'
        dst=up(top,.063)
        p=None
        for i in pending:
            others=[bowls[j] for j in [base]+pending if j!=i]
            p=plan(robot,bowls[i],dst,others,tries[i])
            if p is not None: break
        if p is None: return 'route_unavailable'
        pending.remove(i)
        tries[i]+=1
        used.add(p[0])
        src=bowls[i][0].copy()
        result=carry(robot,p,src,dst)
        if result=='retry':
            if tries[i]<2: pending.append(i)
            else: missed=True
            continue
        if result!='placed': return result
        seen=read(robot,True)
        near=[c for c,r in seen if np.linalg.norm(c[:2]-bottom[:2])<.048 and bottom[2]-.015<c[2]<bottom[2]+.16]
        at_source=[b for b in seen if np.linalg.norm(b[0][:2]-src[:2])<.037 and np.linalg.norm(b[0][:2]-bottom[:2])>max(.08,bowls[base][1]*1.3) and abs(b[0][2]-src[2])<.031]
        if at_source:
            bowls[i]=min(at_source,key=lambda b:np.linalg.norm(b[0]-src))
            if tries[i]<2: pending.append(i)
            else: missed=True
        if near:
            c=max(near,key=lambda x:x[2])
            top[:2]=.25*bottom[:2]+.75*c[:2]
            top[2]=max(c[2],top[2]+(.0 if at_source else .014))
        elif not at_source:
            top[2]+=.025
        for j in pending:
            close=[b for b in seen if np.linalg.norm(b[0][:2]-bowls[j][0][:2])<.04 and np.linalg.norm(b[0][:2]-bottom[:2])>.078]
            if close: bowls[j]=min(close,key=lambda b:np.linalg.norm(b[0]-bowls[j][0]))
    for arm in ('left','right'):
        if arm not in used: robot.gripper(arm,1)
    return 'source_still_visible' if missed else 'stack_sequence_complete'
