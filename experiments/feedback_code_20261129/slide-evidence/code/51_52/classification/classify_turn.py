"""C7 grasp with observed recovery landmarks and C11/C12 transport hooks."""
import numpy as np
from closed_loop import depth_c7, neighbor

def grasp(session, variant, item, basket, quats):
    import teacher_kin as kin
    import grasp_geometry as geom
    from pickup_modules import preclose
    from visual_scene import cloud_for
    s=session
    bx,by=basket['p'][:2]
    cat=item['category']
    xy=item['p'][:2]
    src=s.target_instance(cat,xy)
    cloud,counts=cloud_for(src,s.views) if src else (None,{})
    if cloud is None:
        s.record.update(stop='selected_instance_cloud_missing',cloud_points_by_camera=counts)
        return False
    point,minor,ratio,fb=geom.target(cloud,'T3')
    z,zfb=geom.depth(cloud,point,'Z2')
    z=depth_c7(cloud,point,z)
    # Retry the same public target with the requested depth change only.
    for attempt in range(2):
        if attempt:
            s.begin(cat,xy,basket['p'][:2],retry=True)
            z=max(.776,z-.004)
        tcp=np.r_[point[:2],z]
        s.record.update(rule='T3',cloud_points_by_camera=counts,axis_ratio=float(ratio),
                        target_fallback=bool(fb),depth_fallback=bool(zfb),tcp_goal=tcp.tolist())
        preferred='left' if xy[0]+bx<0 else 'right'
        for arm in (preferred,'right' if preferred=='left' else 'left'):
            rot,choice,_=geom.poses(arm,tcp,minor,ratio,'Y1',s.joints(arm))
            quat=list(map(float,kin.quat_wxyz(rot)))
            wrist,_=geom.goals(tcp,rot)
            clearance=max(1.02,float(wrist[2])+.08)
            if s.move('approach', arm, [*wrist[:2], clearance], quat):
                s.remember_source(arm, [*wrist[:2], clearance], quat, tcp, cloud)
                break
        else:
            s.record['stop']='approach_plans_rejected'
            return True
        s.record.update(arm=arm,yaw=choice)
        if variant == 'C12':
            revised = s.refine_classification(arm, item, tcp)
            if revised is not None and revised != cat:
                s.record.update(reclassified_from=cat, category=revised)
                cat = revised
                basket = s.assignments[revised]
                bx, by = basket['p'][:2]
        s.grip('open',arm,1)
        if not s.move('contact',arm,wrist,quat):
            s.record['stop']='contact_plan_rejected'
            return False
        s.phase='preclose'
        preclose(arm,wrist,quat,s.joints,s.correct,lambda row:s.record.update(preclose=row))
        s.steady_close(arm)
        s.record['ee_before_lift']=s.opening(arm)
        if not (s.move('lift',arm,[*wrist[:2],wrist[2]+.03],quat,slow=True)
                and s.move('lift',arm,[*wrist[:2],clearance],quat)):
            s.record['stop']='lift_plan_rejected'
            return False
        s.after_lift(arm)
        if s.opening(arm)<.012:
            s.record.update(vetoed=True,stop='vetoed_empty_transport')
            s.release_for_next(arm)
            if sum(neighbor(r,cat,xy) for r in s.records)==1:
                continue
            s.retreat(arm)
            return True
        off=-.065 if arm=='left' else .065
        dests=([[bx+off,by-.035,.99],[bx+off,by-.055,.99]] if abs(bx)<.1
               else [[bx-.015,by-.015,1.00],[bx-.0175,by-.035,1.01]])
        fallback = [(dest, quats[arm]) for dest in dests]
        options = s.drop_options(arm, basket, tcp, cloud, rot) + fallback if variant in ('C11', 'C12') else fallback
        for i, (dest, drop_quat) in enumerate(options):
            if s.move('transport', arm, dest, drop_quat):
                s.record.update(ee_at_basket=s.opening(arm),destination=i+1)
                s.grip('deposit',arm,1)
                s.record.update(deposited=True,stop='deposited')
                s.retreat(arm)
                return True
        s.record['stop']='drop_plans_rejected'
        return False
