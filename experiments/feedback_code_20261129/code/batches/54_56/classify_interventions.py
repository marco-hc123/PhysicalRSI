"""Public-observation basket allocation, reachability and table handoff."""

from collections import defaultdict
from itertools import permutations
import time

import numpy as np

import grasp_geometry as geom
import teacher_kin as kin
from policy.control import distance, mid, side_assignments
from policy.control_repair import PLAN_BOUND
from step4_native_primitives_v3 import PlanningRejected

from manipulation_geometry import relay_points


ARMS = ("left", "right")


def distribution_assignments(items, visible, assigned, inside):
    preserved = dict(assigned)
    occupied = set()
    for index, basket in visible.items():
        categories = {item["category"] for item in items if inside(item, basket)}
        if categories:
            occupied.add(index)
        if len(categories) == 1:
            category, = categories
            if category not in preserved and index not in preserved.values():
                preserved[category] = index
    groups = defaultdict(list)
    for item in items:
        if item["category"] not in preserved:
            groups[item["category"]].append(item)
    available = {
        index: basket for index, basket in visible.items()
        if index not in occupied and index not in preserved.values()
    }

    def expectation(group, basket):
        xs = [item["p"][0] for item in group]
        span = min(xs) < -.10 and max(xs) > .10
        midpoint = mid(basket)
        wrong_side = all(x * basket["p"][0] < 0 for x in xs)
        penalty = .35 * (span and not midpoint) + .18 * (not span and (midpoint or wrong_side))
        return penalty + np.mean([distance(item, basket) for item in group])

    categories = sorted(groups, key=lambda c: (-len(groups[c]), c))[:len(available)]
    if categories:
        indices = min(permutations(sorted(available), len(categories)), key=lambda candidate: sum(
            expectation(groups[category], available[index])
            for category, index in zip(categories, candidate, strict=True)
        ))
        preserved.update(zip(categories, indices, strict=True))
    return {key: value for key, value in preserved.items() if key not in assigned}


def planned(session, arm, position, quat, start=None):
    """Ask the same guarded collision-aware planner used for executed motions."""
    deadline = time.monotonic() + min(12, session.robot.timeout_s)
    key = arm + "_arm_joint_state"
    state = dict(session.robot._state(deadline))
    initial = state[key] if start is None else list(start)
    state[key] = initial
    try:
        path = session.robot.plan(
            arm=arm, start=initial, position_m=list(map(float, position)),
            quaternion_wxyz=list(map(float, quat)), state=state, deadline=deadline,
        )
    except PlanningRejected:
        return None
    except ValueError as exc:
        if str(exc) != PLAN_BOUND:
            raise
        return None
    if not isinstance(path, (list, tuple)) or not 1 <= len(path) <= session.robot.max_waypoints:
        return None
    route = [session.robot._joints(arm, joints) for joints in path]
    if np.max(np.abs(np.diff(np.vstack((initial, route)), axis=0))) > session.robot.max_joint_step:
        return None
    return route


def direct_plan(session, arm, pose, destinations):
    above, wrist, quat = pose
    approach = planned(session, arm, above, quat)
    if approach is None:
        return None
    pickup = planned(session, arm, wrist, quat, approach[-1])
    if pickup is None:
        return None
    for destination, drop_quat in destinations:
        drop = planned(session, arm, destination, drop_quat, approach[-1])
        if drop is not None:
            return {"arm": arm, "approach": approach, "pickup": pickup, "drop": drop}
    return None


def relay_pose_for(arm, point, seed):
    coarse, _, _ = geom.poses(arm, point, np.array([1., 0.]), 3., "Y1", seed)
    # Make the projected gripper closure axis parallel to X so the object lies along Y.
    projected = coarse[:2, 1]
    angle = -float(np.arctan2(projected[1], projected[0]))
    rotation = geom.rotate(coarse, angle)
    wrist, _ = geom.goals(point, rotation)
    return [*wrist[:2], max(.99, wrist[2] + .08)], wrist, kin.quat_wxyz(rotation)


def path_length(start, path):
    return float(np.abs(np.diff(np.vstack((start, path)), axis=0)).sum())


def build_relay(session, source_arm, contact, target_arm, obstacles, destinations):
    """Select the clear, dual-reachable cell with the least total joint travel."""
    candidates = []
    first_above, first_wrist, first_quat = contact
    source_approach = planned(session, source_arm, first_above, first_quat)
    if source_approach is None or planned(session, source_arm, first_wrist, first_quat, source_approach[-1]) is None:
        return None
    target_joints = session.joints(target_arm)
    for point in relay_points(obstacles):
        src = relay_pose_for(source_arm, point, source_approach[-1])
        dst = relay_pose_for(target_arm, point, target_joints)
        out = planned(session, source_arm, src[0], src[2], source_approach[-1])
        if out is None:
            continue
        land = planned(session, source_arm, src[1], src[2], out[-1])
        if land is None:
            continue
        near = planned(session, target_arm, dst[0], dst[2])
        if near is None:
            continue
        pick = planned(session, target_arm, dst[1], dst[2], near[-1])
        if pick is None:
            continue
        drop = next(
            (path for position, quat in destinations
             if (path := planned(session, target_arm, position, quat, near[-1])) is not None),
            None,
        )
        if drop is None:
            continue
        travel = (path_length(source_approach[-1], out) + path_length(out[-1], land)
                  + path_length(target_joints, near) + path_length(near[-1], pick)
                  + path_length(near[-1], drop))
        candidates.append((travel, point.tolist(), src, dst))
    if not candidates:
        return None
    travel, point, src, dst = min(candidates, key=lambda row: (row[0], row[1]))
    return {"source": source_arm, "target": target_arm, "point": point,
            "source_pose": src, "target_pose": dst, "joint_travel_rad": travel}
