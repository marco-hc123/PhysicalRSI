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


cloud_target = target


def m_perceive(robot, mem):
    items = robot.observe_3d()['instances']
    if not items and robot.remaining_steps()>60:
        robot.observe_wrist('right')
        items = robot.observe_3d(reobserve=True)['instances']
    return items[0] if items else None


def m_grasp(robot, target, mem):
    cloud=np.asarray(target['cloud'])
    point,minor,ratio,_=cloud_target(cloud,'T0')
    tcp=np.r_[point[:2],depth(cloud,point,'Z1')[0]]
    for arm in (('left','right') if point[0]<=0 else ('right','left')):
        wrist,quat,lifts=grasp_pose(robot,arm,tcp,minor,ratio,False)
        high=[*wrist[:2],max(1.02,wrist[2]+.06)]
        if robot.check_ik(arm,wrist,quat,kinematic=True) and robot.move('approach',arm,high,quat):
            return arm,wrist,quat,lifts
    return None


def m_manipulate(robot, cmd, mem):
    arm, wrist, quat, lifts = cmd
    wrist = np.asarray(wrist, dtype=float)
    mem['held'] = False
    if not np.all(np.isfinite(np.r_[wrist, quat, lifts])):
        return 'contact_plan_rejected'
    nearby = np.linalg.norm(wrist - np.asarray(mem.get('last_wrist', wrist))) <= .025
    retry = nearby and mem.get('reason') in ('empty_grasp', 'lift_plan_rejected')
    probe = retry and mem.get('close_gap', 1.0) <= 1e-4
    mem['last_wrist'] = list(wrist)
    robot.gripper(arm, 1)
    for dz in ((.025, 0.0) if probe else (0.0,)):
        contact = wrist + np.array([0.0, 0.0, dz])
        if dz and not robot.check_ik(arm, contact, quat, kinematic=True):
            continue
        if not robot.move('contact', arm, contact, quat, slow=retry):
            return 'contact_plan_rejected'
        robot.preclose_servo(arm, contact, quat, max_steps=8)
        if retry:
            robot.steady_close(arm)
        else:
            robot.gripper(arm, 0)
        gap = robot.opening(arm)
        if gap > 1e-4 or dz == 0.0:
            break
        robot.gripper(arm, 1)
    mem['close_gap'] = gap
    staged = False
    if retry and gap > 1e-4:
        staged = robot.move('lift', arm, [*contact[:2], contact[2] + .03], quat, slow=True)
        if staged:
            if robot.opening(arm) <= 1e-4:
                return 'empty_grasp'
            robot.steady_close(arm)
    goals = [[*wrist[:2], z + dz] for z in lifts]
    goals.append([wrist[0], wrist[1] - .035, contact[2] + .12])
    for goal in goals:
        if robot.move('lift', arm, goal, quat, slow=retry):
            mem['held'] = robot.opening(arm) > 1e-4
            return 'program_complete' if mem['held'] else 'empty_grasp'
    if staged:
        robot.move('contact', arm, contact, quat, slow=True)
    robot.gripper(arm, 1)
    return 'lift_plan_rejected'


def m_verify_exit(robot, mem):
    scene = robot.observe_3d(reobserve=True)
    items = scene['instances']
    mem['remaining_visible'] = len(items)
    reason = mem['reason']
    if reason == 'program_complete' and mem.get('held', False):
        if not items:
            return False
        z = np.asarray(items[0]['cloud'], dtype=float).reshape(-1, 3)[:, 2]
        z = z[np.isfinite(z)]
        if not len(z) or np.percentile(z, 2) >= scene['z_table'] + .10:
            return False
    if robot.remaining_steps() <= 15:
        return False
    if reason != 'target_not_detected':
        arms = ('left', 'right')
        if reason in ('empty_grasp', 'program_complete'):
            closed = [arm for arm in arms if robot.opening(arm) < 1.0]
            arms = closed if closed else arms
        for arm in arms:
            robot.gripper(arm, 1)
            robot.retreat_home(arm)
        mem['held'] = False
        mem['remaining_visible'] = len(robot.observe_3d(reobserve=True)['instances'])
    return robot.remaining_steps() > 15


def policy(robot,memory):
    mem=dict(memory)
    for turn in range(4):
        mem['turn']=turn
        obj=m_perceive(robot,mem)
        reason='target_not_detected'
        if obj is not None:
            cmd=m_grasp(robot,obj,mem)
            reason=m_manipulate(robot,cmd,mem) if cmd is not None else 'approach_plans_rejected'
        mem['reason']=reason
        if not m_verify_exit(robot,mem) or robot.remaining_steps()<=15:
            return reason
    return 'attempt_limit'

