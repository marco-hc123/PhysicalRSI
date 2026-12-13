import numpy as np
import math
from typing import Sequence
from collections import defaultdict, Counter

def quat_wxyz(rot: np.ndarray) -> tuple[float, float, float, float]:
    """A rotation matrix as a unit quaternion [w, x, y, z] (w >= 0)."""

    m = rot
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = (0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s)
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = ((m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s)
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = ((m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s)
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = ((m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s)
    n = math.sqrt(sum(v * v for v in q))
    q = tuple(v / n for v in q)
    return q if q[0] >= 0 else tuple(-v for v in q)

def rot_from_quat(q: Sequence[float]) -> np.ndarray:
    """[w, x, y, z] to a rotation matrix."""

    w, x, y, z = (float(v) for v in q)
    n = math.sqrt(w * w + x * x + y * y + z * z)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )
def target(cloud, rule):
    xy = cloud[:, :2]
    mean = xy.mean(0)
    val, vec = np.linalg.eigh(np.cov((xy-mean).T))
    major, minor = vec[:, 1], vec[:, 0]
    uv = (xy - mean) @ vec
    mid = np.percentile(uv[:, 1], [2, 98]).mean()
    near = abs(uv[:, 1] - mid) <= .015
    span = np.percentile(xy, [2, 98], axis=0).mean(0)
    if rule == 'T0':
        center = np.median(xy, axis=0)
    elif rule == 'T1':
        center = span
    elif rule == 'T3':
        center = mean + mid * major + np.median(uv[near, 0]) * minor if near.sum() >= 30 else span
    else:
        raise ValueError(rule)
    return np.r_[center,np.median(cloud[:,2])], minor, val[1]/max(val[0],1e-9), bool(rule=='T3' and near.sum()<30)

def depth(cloud, point, rule):
    base = float(np.clip(point[2]-.025,.785,.835))
    if rule == 'Z1':
        return base, False
    dist = np.linalg.norm(cloud[:,:2]-point[:2],axis=1)
    local = cloud[dist<=.015]
    if len(local)<15:
        local=cloud[dist<=.025]
    if len(local)<15:
        return base, True
    top=np.percentile(local[:,2],90)
    return float(np.clip(.765+.55*max(0,top-.765),.783,max(.783,top-.008))), False

def rotate(rot, angle):
    c,s=np.cos(angle),np.sin(angle)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]]) @ rot

def goals(tcp,rot):
    link=tcp-rot[:,0]*.145
    lifts=[round(float(x),4) for x in (max(1.06,link[2]+.14),max(1.06,link[2]+.12),1.06) if x>link[2]+.105]
    return link,list(dict.fromkeys(lifts))

def grasp_pose(robot, arm, tcp, minor, ratio, align):
    q=np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    base=rot_from_quat(q/np.linalg.norm(q))
    if align and ratio>=1.4:
        delta=np.arctan2(minor[1],minor[0])-np.arctan2(base[1,1],base[0,1])
        options=[]
        for angle in (delta,delta+np.pi):
            rot=rotate(base,angle); wrist,_=goals(tcp,rot); quat=list(quat_wxyz(rot))
            check=robot.check_ik(arm,wrist,quat,details=True,kinematic=True)
            if check['ok']:options.append((check['joint_cost'],rot))
        if options:base=min(options,key=lambda x:x[0])[1]
    wrist,lifts=goals(tcp,base)
    return np.asarray(wrist),list(quat_wxyz(base)),lifts
def normalized(values):
    vector = np.asarray(values, dtype=float)
    return (vector / np.linalg.norm(vector)).tolist()

def planar_inside(item, basket):
    w, x, y, z = normalized(basket['p'][3:])
    dx, dy = np.asarray(item['p'][:2])-basket['p'][:2]
    lx = (1-2*(y*y+z*z))*dx + 2*(x*y+w*z)*dy
    ly = 2*(x*y-w*z)*dx + (1-2*(x*x+z*z))*dy
    return abs(lx) < basket['d'][0]/2-.012 and abs(ly) < basket['d'][1]/2-.012

def distance(a, b):
    return sum((a['p'][i]-b['p'][i])**2 for i in (0,1))

def initial_assignments(items, baskets, inside):
    by_category = defaultdict(list)
    for item in items:
        by_category[item['category']].append(item)
    anchors = defaultdict(list)
    for index, basket in enumerate(baskets):
        occupants = {item['category'] for item in items if inside(item, basket)}
        if len(occupants) == 1:
            anchors[next(iter(occupants))].append(index)
    order = sorted(by_category, key=lambda cat: (not anchors[cat], -len(by_category[cat]),
                    -np.mean([item.get('confidence', 0.) for item in by_category[cat]]), cat))
    assigned = {}
    for cat in order[:len(baskets)]:
        available = set(range(len(baskets))) - set(assigned.values())
        options = sorted(available.intersection(anchors[cat])) or sorted(available)
        assigned[cat] = min(options, key=lambda i: np.mean([distance(item, baskets[i]) for item in by_category[cat]]))
    return assigned
def neighbor(record, cat, xy):
    return record['category'] == cat and sum((a-b)**2 for a,b in zip(record['xy'],xy)) < .0016

def assignments_now(current, baskets, assigned, inside):
    items = [o for o in current if o['category'] != 'basket']
    visible = sorted((o for o in current if o['category']=='basket'),key=lambda o:tuple(o['p'][:2]))
    def dist(a,b):
        return sum((a['p'][i]-b['p'][i])**2 for i in (0,1))
    available = {}
    for b in visible:
        indices = [i for i, ref in enumerate(baskets) if dist(ref,b)<.0025]
        if not indices:
            indices = [len(baskets)]
            baskets.append(b)
        if len(indices)==1 and indices[0] not in assigned.values():
            available[indices[0]] = b
    pending = {o['category'] for o in items} - set(assigned)
    added = {}
    empty = {}
    for i,b in sorted(available.items()):
        occupants = {o['category'] for o in items if inside(o,b)}
        if not occupants:
            empty[i] = b
        elif len(occupants)==1 and occupants <= pending:
            cat = occupants.pop()
            added[cat] = assigned[cat] = i
            pending.remove(cat)
    while empty and pending:
        options=[]
        for cat in pending:
            group = [o for o in items if o['category']==cat]
            for i,b in empty.items():
                options.append((sum(dist(o,b) for o in group)/len(group),cat,i))
        _,cat,i = min(options)
        added[cat] = assigned[cat] = i
        pending.remove(cat)
        del empty[i]
    return added

def depth_c7(cloud, point, base):
    distance=np.linalg.norm(cloud[:,:2]-point[:2],axis=1)
    local=cloud[distance<=.015]
    if len(local)<15:
        local=cloud[distance<=.025]
    if len(local)<15:
        return base
    top=float(np.percentile(local[:,2],90))
    h=max(0.,top-.765)
    if h>=.025:
        return base
    return float(np.clip(.765+.50*h,.777,max(.777,top-.006)))


cloud_target = target


def m_perceive(robot, mem):
    if 'baskets' not in mem:
        visible=robot.observe_3d()['instances']
        if not visible and robot.remaining_steps()>60:
            robot.observe_wrist('right')
            visible=robot.observe_3d(reobserve=True)['instances']
        baskets=sorted([x for x in visible if x['category']=='basket'],key=lambda x:tuple(x['p'][:2]))
        mem['baskets']=baskets
        mem['assigned']=initial_assignments([x for x in visible if x['category']!='basket'],baskets,planar_inside)
    baskets,assigned=mem['baskets'],mem['assigned']
    scene=robot.observe_3d()['instances']
    assignments_now(scene,baskets,assigned,planar_inside)
    choices=[]
    for item in scene:
        cat=item['category']
        xy=item['p'][:2]
        if cat not in assigned:continue
        past=[r for r in mem['records'] if neighbor(r,cat,xy)]
        if len(past)>=2 or any((r['deposited'] and r['opening']>=.020) or r['cooldown']>mem['turn'] for r in past):continue
        hits=[b for b in scene if b['category']=='basket' and distance(b,baskets[assigned[cat]])<.0025]
        if len(hits)==1 and not planar_inside(item,hits[0]):
            choices.append((distance(item,hits[0]),item,hits[0]))
    return min(choices,key=lambda t:t[0])[1:] if choices else None


def m_grasp(robot, target, mem):
    item,basket=target
    cat=item['category']
    xy=item['p'][:2]
    bx,by=basket['p'][:2]
    repeat=sum(neighbor(r,cat,xy) for r in mem['records'])
    rec={'category':cat,'xy':xy,'deposited':False,'opening':0.,'cooldown':0}
    mem['records'].append(rec)
    cloud=np.asarray(item['cloud'],dtype=float).reshape(-1,3)
    cloud=cloud[np.isfinite(cloud).all(axis=1)]
    if len(cloud)<3:
        rec['cooldown']=mem['turn']+2
        return None
    point,minor,ratio,_=cloud_target(cloud,'T3')
    if repeat:
        major=np.array([-minor[1],minor[0]])
        span=np.percentile(cloud[:,:2]@major,[5,95])
        probe=point[:2]+major*min(.018,.16*(span[1]-span[0]))
        order=np.argsort(np.linalg.norm(cloud[:,:2]-probe,axis=1))
        point=np.median(cloud[order[:min(70,max(12,len(cloud)//8))]],axis=0)
    z=depth_c7(cloud,point,depth(cloud,point,'Z2')[0])
    tcp=np.r_[point[:2],max(.783,z-.003*bool(repeat))]
    preferred='left' if xy[0]+bx<0 else 'right'
    for arm in (preferred,'left' if preferred=='right' else 'right'):
        _,q,_=grasp_pose(robot,arm,tcp,minor,ratio,True)
        r=rot_from_quat(q)
        nominal=rot_from_quat(mem['directions'][arm])
        flip=rotate(r,np.pi)
        for frame,dz,height in ((r,0.,1.02),(flip,0.,1.014),(r,.004,1.008),(nominal,.002,1.014),(rotate(nominal,np.pi),.004,1.014)):
            wrist=tcp+np.array([0.,0.,dz])-.145*frame[:,0]
            quat=list(quat_wxyz(frame))
            high=[*wrist[:2],max(height,wrist[2]+.08)]
            if robot.check_ik(arm,wrist,quat,kinematic=True) and robot.move('approach',arm,high,quat):
                return arm,wrist,quat,high,bx,by,rec
    rec['cooldown']=mem['turn']+2
    return None

def m_manipulate(robot, cmd, mem):
    arm,wrist,quat,high,bx,by,rec=cmd
    robot.gripper(arm,1)
    if robot.move('contact',arm,wrist,quat,slow=True):
        robot.preclose_servo(arm,wrist,quat,max_steps=8)
        robot.steady_close(arm)
        if robot.move('lift',arm,wrist+[0,0,.03],quat,slow=True) and robot.move('lift',arm,high,quat,slow=True):
            if robot.opening(arm)<=1e-4:
                robot.gripper(arm,1)
                if sum(neighbor(r,rec['category'],rec['xy']) for r in mem['records'])==1:return True
                robot.retreat_home(arm)
                return False
            bs=mem['baskets']
            b=bs[mem['assigned'][rec['category']]]
            zs=np.asarray(b['cloud'],dtype=float).reshape(-1,3)[:,2]
            zs=zs[np.isfinite(zs)]
            rim=float(np.percentile(zs,97)) if len(zs) else high[2]-.18
            r=rot_from_quat(quat)
            nominal=rot_from_quat(mem['directions'][arm])
            side=1. if arm=='right' else -1.
            outer=max(bs,key=lambda t:side*t['p'][0])
            direction=np.array([bx-outer['p'][0]-side*.5*outer['d'][0],.33])
            u,v=direction/np.linalg.norm(direction)
            def lean(angle):
                c,s=np.cos(angle),np.sin(angle)
                return np.array([[1-(1-c)*u*u,-(1-c)*u*v,-s*u],[-(1-c)*u*v,1-(1-c)*v*v,-s*v],[s*u,s*v,c]])
            scene=robot.observe_3d()['instances']
            occupied=[np.asarray(o['p'][:2]) for o in scene if o['category']!='basket']
            def space(p):
                return min([.13]+[float(np.linalg.norm(p-xy)) for xy in occupied])
            center=np.array([bx,by])
            land=max((center+np.array([f*b['d'][0],0.]) for f in (0.,-.15,.15)),key=space)
            near=center+np.array([side*.15*b['d'][0],-.10*b['d'][1]])
            mid=.5*(max(t['p'][0] for t in bs)+min(t['p'][0] for t in bs))
            front=min(t['p'][1]-.5*t['d'][1] for t in bs)
            relay=max((np.array([mid+x,front-y]) for y in (.20,.15) for x in (0.,-.052,.052)),key=space)
            travel=max(high[2]-.145,rim+.058)
            transit=high[2]+.145*r[2,0]
            table_release=wrist[2]+.145*r[2,0]+.012
            routes=((r,land,travel,rim+.031,True),(lean(.43)@r,land,travel,rim+.031,True),(lean(.48)@nominal,near,travel,rim+.031,True),(lean(.79)@nominal,near,travel,rim+.031,True),(lean(1.0)@nominal,near,travel,rim+.031,True),(r,relay,transit,table_release,False),(nominal,relay,transit,table_release,False))
            for frame,xy,z,release,final in routes:
                q=list(quat_wxyz(frame))
                dest=np.r_[xy,z]-.145*frame[:,0]
                if np.isfinite(dest).all() and robot.move('transport',arm,dest,q,slow=True):
                    if robot.opening(arm)>1e-4:
                        robot.move('transport',arm,dest-[0.,0.,max(0.,z-release)],q,slow=True)
                    rec['opening']=robot.opening(arm)
                    rec['deposited']=final and rec['opening']>1e-4
                    robot.gripper(arm,1)
                    robot.move('lift',arm,dest,q,slow=True)
                    robot.retreat_home(arm)
                    return False
    rec['cooldown']=mem['turn']+2
    if robot.opening(arm)<.82:
        robot.move('recover_above_source',arm,high,quat,slow=True)
        robot.gripper(arm,1)
    robot.retreat_home(arm)
    return False

def m_verify_exit(robot, mem):
    def review():
        scene=robot.observe_3d(reobserve=True)['instances']
        baskets=[b for b in scene if b['category']=='basket']
        items=[i for i in scene if i['category']!='basket']
        assigned=mem.get('assigned',{})
        goals={cat:[b for b in baskets if distance(b,mem['baskets'][idx])<.0025] for cat,idx in assigned.items()}
        unresolved=[i for i in items if not any(planar_inside(i,b) for b in goals.get(i['category'],()))]
        covered={i['category'] for i in items if any(planar_inside(i,b) for b in goals.get(i['category'],()))}
        mem['outside']=sum(not any(planar_inside(i,b) for b in baskets) for i in items)
        for r in (r for r in mem['records'] if r['deposited']):
            r['deposited']=not any(neighbor(r,i['category'],i['p'][:2]) for i in unresolved)
        eligible={cat for cat in goals if len(goals[cat])==1} if len(assigned)>=3 else {i['category'] for i in items}
        live=any(sum(neighbor(r,i['category'],i['p'][:2]) for r in mem['records'])<2 for i in unresolved if i['category'] in eligible)
        return live,bool(unresolved) or len(covered)<3
    live,incomplete=review()
    resume=mem['turn']<7 and robot.remaining_steps()>30
    if resume:
        if live:return True
        refs=sorted(mem.get('baskets',[]),key=lambda b:b['p'][0])
        table=robot.observe_3d()['z_table']
        for arm,side,index in (('left',-1.,0),('right',1.,-1)):
            b=refs[index] if refs else {'p':[side*.28,0.],'d':[.24,.16]}
            view=np.array([b['p'][0]+side*.72*b['d'][0],b['p'][1]-(1.8+.30*(mem['turn']%2))*b['d'][1],table+.29])
            if np.isfinite(view).all():robot.move('inspect',arm,view,mem['directions'][arm])
            robot.observe_wrist(arm)
        live,incomplete=review()
        if live:return True
    for arm in ('left','right'):
        if robot.opening(arm)<.82:robot.gripper(arm,1)
        state=robot.observe_3d()['state']
        if max(abs(np.asarray(state[arm+'_arm_joint_state'])-state['initial'][arm]))>.08:robot.retreat_home(arm)
    live,incomplete=review()
    return resume and incomplete

def policy(robot,memory):
    mem=dict(memory)
    mem['records']=[]
    mem['directions']={a:normalized(q) for a,q in [('left',[.613,-.3593,.6163,.3392]),('right',[.3814,-.6197,.3785,.572])]}
    for turn in range(8):
        mem['turn']=turn
        obj=m_perceive(robot,mem) if robot.remaining_steps()>30 else None
        if obj is not None:
            for attempt in range(2):
                mem['attempt']=attempt
                cmd=m_grasp(robot,obj,mem)
                if cmd is None or not m_manipulate(robot,cmd,mem):break
        mem['exiting']=obj is None or turn==7 or robot.remaining_steps()<=30
        if not m_verify_exit(robot,mem):break
    return 'program_complete'

