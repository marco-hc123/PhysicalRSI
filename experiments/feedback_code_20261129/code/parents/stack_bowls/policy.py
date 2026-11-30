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

def policy(robot,memory):
    bowls=robot.observe_3d()['instances']
    if len(bowls)!=3:return 'three_rims_not_resolved'
    base=min(bowls,key=lambda b:abs(b['p'][0]))
    for bowl in sorted([b for b in bowls if b is not base],key=lambda b:np.linalg.norm(np.array(b['p'][:2])-base['p'][:2])):
        if robot.remaining_steps()<120:return 'terminal_action_reserve'
        center=np.array(bowl['p']); destination=np.array(base['p'])+[0,0,.065]; choices=[]
        for arm in ('left','right'):
            radial=np.array([1.,0.] if arm=='right' else [-1.,0.])
            tcp=center+np.r_[radial*bowl['radius'],-.009]
            wrist,quat,_=grasp_pose(robot,arm,tcp,radial,3.,True);high=[*wrist[:2],max(1.02,wrist[2]+.08)]
            route=robot.check_ik(arm,high,quat,details=True)
            if route['ok'] and robot.check_ik(arm,wrist,quat,start=route['end']):choices.append((route['length'],arm,wrist,quat,high))
        if not choices:return 'approach_plans_rejected'
        _,arm,wrist,quat,high=min(choices,key=lambda c:c[:2])
        if not robot.move('approach',arm,high,quat):return 'approach_plans_rejected'
        robot.gripper(arm,1)
        if not robot.move('contact',arm,wrist,quat):robot.retreat_home(arm);return 'contact_rejected'
        robot.gripper(arm,0)
        def recover():
            if robot.move('recover_source',arm,wrist+[0,0,.08],quat):
                robot.gripper(arm,1);robot.retreat_home(arm)
            else:raise RuntimeError('no safe source path')
        if not robot.move('lift',arm,high,quat):recover();return 'lift_rejected'
        rot=rot_from_quat(quat);found=False
        for angle in (0,30,-30,60,-60,90,-90,180):
            dstrot=rotate(rot,np.deg2rad(angle));release=destination+dstrot@rot.T@(wrist-center);dq=list(quat_wxyz(dstrot))
            for clearance in (.08,.06,.04,.02):
                hover=release+[0,0,clearance];path=robot.check_ik(arm,hover,dq,details=True)
                if path['ok'] and robot.check_ik(arm,release,dq,start=path['end']):found=True;break
            if found:break
        if not found or not robot.move('stack_hover',arm,hover,dq) or not robot.move('stack_release_position',arm,release,dq):
            recover();return 'delivery_rejected'
        robot.step_joint_delta(arm,[0]*6);robot.gripper(arm,1)
        if not robot.move('stack_clear',arm,hover,dq):raise RuntimeError('open gripper clearance failed')
        if not robot.retreat_home(arm):return 'retreat_rejected'
    return 'stack_sequence_complete'
