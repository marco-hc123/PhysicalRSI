def policy(robot, memory):
    quats = {'left':[0.613,-0.3593,0.6163,0.3392], 'right':[0.3814,-0.6197,0.3785,0.572]}
    for arm in quats:
        norm = sum(v*v for v in quats[arm])**0.5
        quats[arm] = [v/norm for v in quats[arm]]
    try:
        objects = robot.scene()['objects']
        if 'target_1' not in objects:
            return {'stop':'target_not_detected'}
        x,y,z = objects['target_1']['pose'][:3]
        preferred = 'left' if x<=0 else 'right'
        for arm in [preferred, 'right' if preferred=='left' else 'left']:
            value = robot.approach(arm=arm,position_m=[x,y,1.02],quaternion_wxyz=quats[arm])
            error = value.get('primitive_error')
            if error == 'no_collision_free_path':
                continue
            if error:
                return {'stop':'approach_uncertain'}
            value = robot.gripper(arm=arm,command=1)
            if value.get('primitive_error'):
                return {'stop':'open_not_completed'}
            value = robot.approach(arm=arm,position_m=[x,y,0.92],quaternion_wxyz=quats[arm])
            if value.get('primitive_error'):
                return {'stop':'contact_not_completed'}
            value = robot.gripper(arm=arm,command=0)
            if value.get('primitive_error'):
                return {'stop':'close_not_completed'}
            for height in [0.98,1.04,1.08]:
                value = robot.approach(arm=arm,position_m=[x,y,height],quaternion_wxyz=quats[arm])
                if value.get('primitive_error'):
                    return {'stop':'lift_not_completed','physical_success':'unknown'}
            return {'stop':'program_complete','physical_success':'unknown'}
        return {'stop':'approach_plans_rejected'}
    except Exception:
        return {'stop':'execution_uncertain','physical_success':'unknown'}
