"""Closed-loop, public RGB-D corrections over the published insert stages."""

import numpy as np

import teacher_kin as kin
from manipulation_geometry import insertion_probe_targets, tube_tip_vector
from policy_models import sam3_masks
from teacher_functions import sampled_joints, voxel_downsample_3d, world_points


def sequential_planner(runtime, env_idx, arm, poses):
    from rdj_insert_policy.planning import _joint_target_seeded
    seed = runtime.observations[env_idx]["state"][arm + "_arm_joint_state"]
    targets = {}
    for phase, pose in poses.items():
        solved = _joint_target_seeded(runtime, env_idx, arm, pose, seed)
        if solved is None:
            return None
        targets[phase] = seed = solved
    return targets


def state_hold(session, arm, target):
    for joints in sampled_joints(session.joints(arm), [target], max_step=.06)[1:]:
        session.correct(arm, joints)
    for _ in range(2):
        session.correct(arm, target)


def servo(session, arm, joints, audit):
    target = kin.fk(arm, joints)
    measured = kin.fk(arm, session.joints(arm))
    error = (float(np.linalg.norm(target[:3, 3] - measured[:3, 3])),
             float(kin.rotation_error(target[:3, :3], measured[:3, :3])))
    for _ in range(4):
        if error[0] < .0015 and error[1] < .8:
            break
        state_hold(session, arm, joints)
        measured = kin.fk(arm, session.joints(arm))
        error = (float(np.linalg.norm(target[:3, 3] - measured[:3, 3])),
                 float(kin.rotation_error(target[:3, :3], measured[:3, :3])))
    audit["fk_servo_count"] += 1
    audit["fk_residuals"].append({"phase": session.phase, "arm": arm, "m": error[0], "degrees": error[1]})
    return error[0] < .0015 and error[1] < .8


def held_points(session, detector, origin):
    clouds = []
    views = session.views()
    for camera in views.values():
        with detector._lock, detector._autocast():
            state = detector._state_for(camera["color"])
            result = detector._processor.set_text_prompt(prompt="test tube", state=state)
        for mask, score in sam3_masks(result):
            if score < .2:
                continue
            rows, cols = np.nonzero(mask)
            xyz, _ = world_points(camera, rows, cols)
            eligible = (np.linalg.norm(xyz[:, :2] - origin[:2], axis=1) < .08
                        ) & (xyz[:, 2] < origin[2] - .025) & (xyz[:, 2] > origin[2] - .25)
            if np.count_nonzero(eligible) >= 10:
                clouds.append(xyz[eligible])
    return (voxel_downsample_3d(np.concatenate(clouds), voxel_m=.0015)
            if clouds else np.empty((0, 3)))


def near_slot(session, hint):
    """Lift the observed rack-hole column into world coordinates."""
    ring = []
    for camera in session.views().values():
        rows, cols = np.mgrid[:camera["depth"].shape[0]:2, :camera["depth"].shape[1]:2]
        xyz, _ = world_points(camera, rows.ravel(), cols.ravel())
        close = (np.linalg.norm(xyz[:, :2] - hint[:2], axis=1) < .018)
        lower = (xyz[:, 2] < hint[2] + .012) & (xyz[:, 2] > hint[2] - .055)
        if np.count_nonzero(close & lower) >= 8:
            ring.append(xyz[close & lower])
    if not ring:
        return hint
    xyz = np.concatenate(ring)
    below_top = xyz[:, 2] <= np.percentile(xyz[:, 2], 35)
    center = np.median(xyz[below_top], axis=0)
    if np.linalg.norm(center[:2] - hint[:2]) > .01:
        return hint
    return np.r_[center[:2], np.percentile(xyz[:, 2], 90)]


def recalibrate(session, model, detector, label, context, audit):
    arm = context["arm"]
    measured = kin.fk(arm, session.joints(arm))
    origin = kin.tcp(measured)
    axis = np.array([0., 0., -1.])
    cloud = held_points(session, detector, origin)
    vector = tube_tip_vector(cloud, origin, axis)
    if vector is None:
        audit["tube_tip_calibrations"].append({"label": label, "points": len(cloud), "accepted": False})
        return
    known = np.asarray(context["slot_pose"][:3], dtype=float)
    refined = near_slot(session, known)
    offset = refined + (0., 0., .105) - (origin + vector)
    if np.linalg.norm(offset) > .065:
        return
    plan = model.plans[0]["stages"]
    updates = []
    seed = session.joints(arm)
    key = arm + "_arm_joint_state"
    for entry in plan:
        if entry["name"] not in {f"{label}:{name}" for name in
                                 ("preinsert", "align", "realign", "settle_align", "guide", "release", "retreat")}:
            continue
        link = kin.fk(arm, entry["target"][key])
        link[:3, 3] += offset
        solution = kin.solve(arm, link, seed, offset=0., pos_tol=.0015, rot_tol_deg=.8)
        if not solution.ok or solution.collides:
            return
        seed = solution.q
        updates.append((entry, list(seed)))
    if not updates:
        return
    for entry, q in updates:
        entry["target"][key] = q
    context["realigned"] = context["guided"] = True
    audit["tip_calibration_count"] += 1
    audit["tube_tip_calibrations"].append({"label": label, "points": len(cloud), "tip_vector_m": vector.tolist(),
                                           "slot_m": refined.tolist(), "correction_m": offset.tolist(), "accepted": True})


def recover_jam(session, arm, target, audit):
    actual = kin.fk(arm, session.joints(arm))
    goal = kin.fk(arm, target)
    if actual[2, 3] <= goal[2, 3] + .0025:
        return
    quat = kin.quat_wxyz(goal[:3, :3])
    for raised, probe in insertion_probe_targets(goal[:3, 3]):
        if session.remaining < 45:
            return
        if session.move("jam_lift_6mm", arm, actual[:3, 3] + (0., 0., .006), quat, slow=True) and +                session.move("jam_probe_hover", arm, raised, quat, slow=True) and +                session.move("jam_probe_insert", arm, probe, quat, slow=True):
            end = kin.fk(arm, session.joints(arm))
            if end[2, 3] <= goal[2, 3] + .0025:
                audit["jam_recovered_count"] += 1
                return


def recover_grasp(session, arm, contact, lift):
    session.grip("insert_retry_open", arm, 1)
    state_hold(session, arm, contact)
    session.steady_close(arm)
    state_hold(session, arm, lift)


def fresh_rgb(model):
    count = int(model.action_counts.get(0, 0))
    if count == 0:
        return True
    elapsed = 0
    for stage in model.plans.get(0, {}).get("stages", []):
        elapsed += int(stage["steps"])
        if elapsed >= count:
            return elapsed == count and stage["name"].endswith((":lift", ":align", ":settle_align"))
    return False


def relay_unassigned_tube(session, model, detector, audit):
    from classify_interventions import build_relay
    from rdj_insert_policy import planning, refresh
    from rdj_insert_policy.geometry import semantic_pose_to_ee
    contexts = model.contexts.get(0, {})
    completed_slots = {row["slot_index"] for row in contexts.values()}
    if len(contexts) >= 3 or session.remaining < 150 or audit["relay_attempts"]:
        return False
    observation = session.observation(need_endpose=True)
    model.perception.reset()
    model.perception.observe(0, observation)
    estimate = model.perception.initial_estimate(0)
    tube_poses, slot_poses = refresh._initial(estimate, 0)
    options = []
    for i, pose in enumerate(tube_poses):
        point = np.asarray(pose[:3])
        if abs(point[0]) < .10 or min(np.linalg.norm(point[:2] - np.asarray(slot[:2])) for slot in slot_poses) < .035:
            continue
        source, target = ("left", "right") if point[0] < 0 else ("right", "left")
        if not any(index not in completed_slots and point[0] * slot[0] < 0
                   for index, slot in enumerate(slot_poses)):
            continue
        poses = planning._pickup_contacts(pose)
        for contact_pose in poses:
            contact = semantic_pose_to_ee(model.robot_geometry, contact_pose)
            above = [*contact[:2], max(1.02, contact[2] + .12)]
            distances = [x[:2] for j, x in enumerate(tube_poses) if j != i]
            distances.extend(x[:2] for x in slot_poses)
            targets = []
            for index, slot in enumerate(slot_poses):
                if index in completed_slots or point[0] * slot[0] >= 0:
                    continue
                goal = planning._delivery_poses(pose, contact_pose, slot)["above_slot"]
                goal = semantic_pose_to_ee(model.robot_geometry, goal)
                targets.append((goal[:3], goal[3:]))
            relay = build_relay(session, source, (above, contact[:3], contact[3:]), target, distances, targets)
            if relay is not None:
                options.append((relay["joint_travel_rad"], relay, contact, above))
    if not options:
        return False
    _, relay, contact, above = min(options, key=lambda row: row[0])
    log = {"center": relay["point"], "source": relay["source"], "target": relay["target"], "received": False}
    audit["relay_attempts"].append(log)
    source, target = relay["source"], relay["target"]
    if not session.move("tube_relay_approach", source, above, contact[3:]):
        return False
    session.grip("tube_relay_open", source, 1)
    if not session.move("tube_relay_contact", source, contact[:3], contact[3:]):
        session.retreat(source)
        return False
    session.steady_close(source)
    if not session.move("tube_relay_lift", source, above, contact[3:]) or session.opening(source) < .012:
        session.recover(source, np.asarray(contact[:3]), contact[3:])
        return False
    hover, drop, quat = relay["source_pose"]
    if not session.move("tube_relay_hover", source, hover, quat) or not session.move("tube_relay_drop", source, drop, quat, slow=True):
        session.recover(source, np.asarray(contact[:3]), contact[3:])
        return False
    session.grip("tube_relay_release", source, 1)
    if not session.move("tube_relay_clear", source, hover, quat) or not session.retreat(source):
        return False

    point = np.asarray(relay["point"])
    observation = session.observation(need_endpose=True)
    model.reset()
    model.update_obs_batch([observation])
    refined = model.perception.initial_estimate(0)
    actual_tubes, actual_slots = refresh._initial(refined, 0)
    nearby = [pose for pose in actual_tubes if np.linalg.norm(np.asarray(pose[:2]) - point[:2]) < .035]
    if not nearby:
        return False
    selected = min(nearby, key=lambda pose: np.linalg.norm(np.asarray(pose[:2]) - point[:2]))
    possible = planning._tube_candidates(model, 0, "tube0", selected, actual_slots)
    ordered = [row for row in possible if row.arm == target and row.slot_index not in completed_slots]
    if not ordered:
        return False
    selected_route = min(ordered, key=lambda route: route.cost)
    original = refresh._tube_candidates
    refresh._tube_candidates = lambda *args, **kwargs: (selected_route,)
    try:
        data = {"env_idx": 0, "provenance": "rgb", "tube_poses": [selected], "slot_poses": actual_slots}
        model.plans[0] = refresh._resolve_plan(model, 0, session.state(deadline=None), data)
    finally:
        refresh._tube_candidates = original
    log["receiver_plan_ready"] = bool(model.plans[0]["stages"])
    return log["receiver_plan_ready"]


def run_insert(session, model, tier, detector=None, reassign=None):
    from rdj_insert_policy import planning, refresh
    audit = {"tip_calibration_count": 0, "tube_tip_calibrations": [], "fk_servo_count": 0,
             "fk_residuals": [], "jam_recovered_count": 0, "regrasp_attempts": 0, "relay_attempts": []}
    session.audit = audit
    original, refresh_original = planning._solve, refresh._solve
    if tier:
        planning._solve = refresh._solve = sequential_planner
        session.setup_motion()
    try:
        while session.remaining:
            model.update_obs_batch([session.observation(refresh=fresh_rgb(model), need_endpose=True)])
            actions, = model.get_action_batch(env_idx_list=[0])
            slot = model.executor._slots[0]
            if slot.stage_index >= len(slot.stages):
                if tier >= 4 and reassign is not None and reassign(session, model, detector, audit):
                    continue
                return "insert_sequence_complete" if slot.stages else "insert_geometry_infeasible", audit
            stage = slot.stages[slot.stage_index]
            phase = stage["name"].partition(":")[2]
            label = stage["name"].partition(":")[0]
            session.phase = phase or label
            for action in actions:
                session.step(action)
            if not tier or slot.stage_actions != stage["steps"] or session.remaining < 28:
                continue
            context = model.contexts.get(0, {}).get(label)
            if not context:
                continue
            arm = context["arm"]
            key = arm + "_arm_joint_state"
            target = stage["target"][key]
            for side in ("left", "right"):
                session.robot.gripper_commands[side] = stage["target"][side + "_ee_joint_state"][0]
            if phase in ("contact", "align"):
                servo(session, arm, target, audit)
            if tier >= 2 and phase == "above_slot":
                recalibrate(session, model, detector, label, context, audit)
            if tier >= 3 and phase == "lift" and session.opening(arm) < .012:
                contact = next(x["target"][key] for x in slot.stages if x["name"] == f"{label}:contact")
                recover_grasp(session, arm, contact, target)
                audit["regrasp_attempts"] += 1
            if tier >= 4 and phase == "lift" and audit["relay_attempts"]:
                audit["relay_attempts"][-1]["received"] = session.opening(arm) >= .012
            if tier >= 3 and phase == "guide":
                recover_jam(session, arm, target, audit)
        return "native_action_budget", audit
    finally:
        planning._solve, refresh._solve = original, refresh_original
