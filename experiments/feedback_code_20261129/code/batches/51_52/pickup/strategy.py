"""Executable P10–P14 pickup interventions."""
import time

import numpy as np

import grasp_geometry as parent
import teacher_kin as kin
from geometry import rank_candidates
from live import live_views, local_table
from teacher_functions import sampled_joints

def run_candidate(*, variant, cloud, perception, views, prompt, robot, read, move, set_phase, opening,
                  write, sequence, work, preclose, correct):
    number = int(variant[1:])
    if cloud is None or len(cloud)<25:
        return 'target_not_detected'
    initial = {arm: np.array(read(arm)) for arm in ('left','right')}
    table = local_table(views,np.median(cloud,axis=0)) if number==14 else .765
    last_tcp = None
    for attempt in (1, 2):
        if number>=11:
            joints = {arm:np.array(read(arm)) for arm in initial}
            ranked = rank_candidates(cloud,joints,previous=last_tcp,table_height=table)
        else:
            point,minor,ratio,_ = parent.target(cloud,'T3')
            point[2] = parent.depth(cloud,point,'Z2')[0]
            arms = ('left','right') if point[0]<=0 else ('right','left')
            ranked = [dict(id='T3',arm=arm,tcp=point,rotation=parent.poses(arm,point,minor,ratio,'Y1',read(arm))[0],
                           cost=0.) for arm in arms]
        write(f'candidates-{attempt}.json',[{'id':c['id'],'arm':c['arm'],'tcp_m':c['tcp'].tolist(),'cost':c['cost']} for c in ranked])
        if attempt==1:
            write('candidates.json',[{'id':c['id'],'arm':c['arm'],'tcp_m':c['tcp'].tolist(),'cost':c['cost']} for c in ranked])
        chosen = None
        for candidate in ranked:
            arm,tcp,rotation = candidate['arm'],candidate['tcp'].copy(),candidate['rotation']
            rotations = [rotation]
            if number==14:
                tilt = np.deg2rad(18 if arm=='left' else -18)
                sine,cosine=np.sin(tilt),np.cos(tilt)
                rotations.append(np.array([[cosine,0,sine],[0,1,0],[-sine,0,cosine]])@rotation)
            for orientation in rotations:
                link,lifts=parent.goals(tcp,orientation)
                clearance=max(1.02,float(link[2])+.06)
                if not move('approach',arm,link,clearance,orientation):
                    continue
                if number>=12 and sequence()>0 and (number==13 or (variant=='P12' and sequence()<=115)):
                    frame = live_views(work,sequence())
                    write(f'live-{sequence()}.json',dict(sequence=sequence(),cameras=list(frame),purpose='wrist_refinement' if number==13 else 'bridge_check'))
                    if number==13:
                        refined,_=perception({f'cam_{arm}_wrist':frame[f'cam_{arm}_wrist']},prompt,table)
                        if refined is not None and len(refined)>=40:
                            near = refined[np.linalg.norm(refined[:,:2]-tcp[:2],axis=1)<=.06]
                            if len(near)>=40:
                                new,minor,ratio,_=parent.target(near,'T3')
                                delta=new[:2]-tcp[:2]
                                tcp[:2] += delta*min(1.,.035/max(np.linalg.norm(delta),1e-9))
                                tcp[2]=parent.depth(near,tcp,'Z2')[0]
                                orientation=parent.poses(arm,tcp,minor,ratio,'Y1',read(arm))[0]
                                link,lifts=parent.goals(tcp,orientation)
                                write('wrist-refinement.json',dict(points=len(near),tcp=tcp.tolist(),sequence=sequence()))
                set_phase('open')
                robot.gripper(arm=arm,command=1)
                if move('contact',arm,link,float(link[2]),orientation):
                    chosen=(arm,tcp,orientation,link,lifts)
                    break
            if chosen is not None:
                break
        if chosen is None:
            return 'approach_or_contact_rejected'
        arm,tcp,orientation,link,lifts=chosen
        write('grasp_plan.json',dict(arm=arm,tcp=tcp.tolist(),link=link.tolist(),attempt=attempt))
        set_phase('preclose')
        preclose(arm,link,kin.quat_wxyz(orientation),read,correct,lambda record: write('preclose.json',record))
        set_phase('close')
        robot.gripper_commands[arm]=0.
        last=None
        for i in range(10):
            deadline=time.monotonic()+60
            robot.step(robot._state(deadline),deadline=deadline)
            measured=opening(arm)
            if last is not None and abs(measured-last)<.004:
                break
            last=measured
        for _ in range(2):
            deadline=time.monotonic()+60
            robot.step(robot._state(deadline),deadline=deadline)
        before=opening(arm)
        if not move('lift',arm,link,float(link[2])+.03,orientation,slow=True):
            return 'lift_plan_rejected'
        after=opening(arm)
        write(f'holding-{attempt}.json',dict(arm=arm,closed=True,sequence=sequence(),before_lift=before,after_initial_lift=after))
        if number>=12 and attempt==1 and sequence()<=115 and (after<.012 or after<.40*before):
            set_phase('regrasp_open')
            robot.gripper(arm=arm,command=1)
            set_phase('regrasp_retreat')
            for joints in sampled_joints(read(arm),[initial[arm]],max_step=.15)[1:]:
                correct(arm,joints)
            fresh = live_views(work,sequence())
            cloud,details=perception(fresh,prompt,table)
            if cloud is not None:
                np.save(work/'reobserved-cloud.npy',cloud,allow_pickle=False)
            write('live-regrasp.json',dict(sequence=sequence(),arm=arm,first_tcp=tcp.tolist(),perception=details))
            if cloud is None or len(cloud)<25:
                return 'regrasp_target_not_detected'
            last_tcp=tcp
            continue
        if any(move('lift',arm,link,height,orientation) for height in lifts):
            write('holding-final.json',dict(arm=arm,closed=True,opening=opening(arm),sequence=sequence(),attempt=attempt))
            return 'live_regrasp_complete' if attempt==2 else 'program_complete'
        return 'lift_plan_rejected'
    return 'live_regrasp_exhausted'
