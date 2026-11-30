def policy(robot, memory):
    quats = {'left': [0.613, -0.3593, 0.6163, 0.3392], 'right': [0.3814, -0.6197, 0.3785, 0.572]}
    for arm in ['left', 'right']:
        norm = sum(v * v for v in quats[arm]) ** 0.5
        quats[arm] = [v / norm for v in quats[arm]]
    def move(arm, position):
        value = robot.approach(arm=arm, position_m=position, quaternion_wxyz=quats[arm])
        error = value.get('primitive_error')
        if error == 'no_collision_free_path':
            return False
        if error:
            raise RuntimeError('Uncertain motion outcome; stopping without recovery')
        return True
    def grip(arm, command):
        value = robot.gripper(arm=arm, command=command)
        if value.get('primitive_error'):
            raise RuntimeError('Gripper error; stopping without recovery')
    objects = robot.scene()['objects']
    if 'target_1' not in objects:
        return {'stop': 'target_not_detected', 'physical_success': 'unknown'}
    x, y, z = objects['target_1']['pose'][:3]
    preferred = 'left' if x <= 0 else 'right'
    alternate = 'right' if preferred == 'left' else 'left'
    for arm in [preferred, alternate]:
        if not move(arm, [x, y, 1.02]):
            continue
        grip(arm, 1)
        if not move(arm, [x, y, 0.93]):
            return {'stop': 'contact_plan_rejected', 'physical_success': 'unknown'}
        grip(arm, 0)
        for height in [0.98, 1.06]:
            if not move(arm, [x, y, height]):
                return {'stop': 'lift_plan_rejected', 'requested_tool_z': height, 'physical_success': 'unknown'}
        return {'stop': 'program_complete', 'physical_success': 'unknown'}
    return {'stop': 'approach_plans_rejected', 'physical_success': 'unknown'}
