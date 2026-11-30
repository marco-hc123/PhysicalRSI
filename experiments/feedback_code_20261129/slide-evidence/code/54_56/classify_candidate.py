"""Classification candidates C17–C20 over the frozen C12 observation interface."""

import numpy as np

import grasp_geometry as geom
import teacher_kin as kin
from closed_loop import depth_c7
from pickup_modules_exp import views_from
from policy import loop as reference_loop
from policy import motion
from shared_io import R as work
from visual_scene import cloud_for

from classify_interventions import build_relay, direct_plan, distribution_assignments


def contact_pose(session, arm, tcp, minor, ratio, retry):
    rotation, yaw, _ = geom.poses(arm, tcp, minor, ratio, "Y1", session.joints(arm))
    if retry == 1:
        rotation = geom.rotate(rotation, np.pi / 2)
        yaw = "orthogonal_retry"
    wrist, _ = geom.goals(tcp, rotation)
    above = [*wrist[:2], max(1.02, float(wrist[2]) + .08)]
    return (above, wrist, kin.quat_wxyz(rotation)), rotation, yaw


def public_workspace(session, source):
    obstacles = []
    for instance in session.visual.instances.values():
        if instance["name"] == source["name"]:
            continue
        cloud, _ = cloud_for(instance, session.views)
        if cloud is not None:
            obstacles.extend(cloud[:, :2])
        else:
            obstacles.append(instance["xyz"][:2])
    return obstacles


def test_routes(session, item, basket, quats, prior=None, *, allow_relay=True):
    instance = session.visual.instances.get(item["name"])
    cloud, counts = cloud_for(instance, session.views) if instance is not None else (None, {})
    if cloud is None:
        return {"stop": "selected_instance_cloud_missing", "counts": counts, "checked": []}
    retry = item["track"].attempts
    point, minor, ratio, fallback = geom.target(cloud, "T3")
    point = motion.perturb(point, cloud, retry)
    depth, z_fallback = geom.depth(cloud, point, "Z2")
    depth = depth_c7(cloud, point, depth)
    tcp = np.r_[point[:2], max(.774, depth - .003) if retry else depth]
    x = item["p"][0]
    preferred = "left" if x + basket["p"][0] < 0 else "right"
    if retry == 2 and abs(x) < .16 and item["track"].last_arm is not None:
        preferred = motion.other(item["track"].last_arm)
    if prior and abs(x) > .08:
        preferred = "left" if x < 0 else "right"
    poses = {arm: contact_pose(session, arm, tcp, minor, ratio, retry)
             for arm in (preferred, motion.other(preferred))}
    destinations = {
        arm: motion.drop_options(session, arm, basket, tcp, cloud, pose[1], quats)
        for arm, pose in poses.items()
    }
    route = {
        "cloud": cloud, "tcp": tcp, "counts": counts, "checked": [],
        "poses": poses, "axis_ratio": float(ratio),
        "target_fallback": bool(fallback), "depth_fallback": bool(z_fallback),
    }
    for arm, (pose, _, _) in poses.items():
        direct = direct_plan(session, arm, pose, destinations[arm])
        route["checked"].append({"arm": arm, "direct": direct is not None})
        if direct:
            return {**route, "arm": arm}
    if allow_relay and session.relay_enabled and abs(x) > .10:
        source = "left" if x < 0 else "right"
        receiver = motion.other(source)
        if x * basket["p"][0] < 0 and abs(basket["p"][0]) > .10:
            relay = build_relay(session, source, poses[source][0], receiver,
                                public_workspace(session, item), destinations[receiver])
            if relay is not None:
                return {**route, "arm": source, "relay": relay}
    return {**route, "stop": "dual_reachability_rejected"}


def approach_contact(session, arm, pose, prior=None):
    above, wrist, quat = pose
    overlapped = prior is not None and motion.overlap_approach(session, prior, arm, above, quat)
    if prior is not None and not overlapped:
        session.retreat_without_capture(prior["arm"], prior)
    return overlapped or session.move("approach", arm, above, quat)


def lift(session, arm, pose, tcp, cloud):
    above, wrist, quat = pose
    session.remember_source(arm, above, quat, tcp, cloud)
    session.grip("open", arm, 1)
    if not session.move("contact", arm, wrist, quat):
        session.record["stop"] = "contact_plan_rejected"
        return False
    session.phase = "preclose"
    motion.choose_preclose(session, arm, wrist, quat)
    session.steady_close(arm)
    session.record["ee_before_lift"] = session.opening(arm)
    if not (session.move("lift", arm, [*wrist[:2], wrist[2] + .03], quat, slow=True)
            and session.move("lift", arm, above, quat)):
        session.record["stop"] = "lift_plan_rejected"
        return False
    session.after_lift(arm)
    if session.opening(arm) < .012:
        session.record.update(vetoed=True, stop="vetoed_empty_transport")
        session.release_for_next(arm)
        session.retreat_without_capture(arm, session.record)
        return False
    return True


def complete_handoff(session, relay, category):
    log = {"point": relay["point"], "source": relay["source"], "target": relay["target"],
           "joint_travel_rad": relay["joint_travel_rad"], "released": False, "received": False}
    record = session.record
    record["handover_via_center"] = log
    source = relay["source"]
    above, wrist, quat = relay["source_pose"]
    if not session.move("relay_source_hover", source, above, quat):
        return None
    if not session.move("relay_source_lower", source, wrist, quat, slow=True):
        return None
    session.hold("relay_settle")
    session.grip("relay_release", source, 1)
    log["released"] = True
    if not session.move("relay_source_raise", source, above, quat):
        raise RuntimeError("Unable to raise the open source arm after relay release")
    session.retreat_without_capture(source, record)
    if not record["retreat"]["ok"]:
        return None
    session.cached = -1
    items = reference_loop.observations(session)
    point = np.asarray(relay["point"])
    matches = [item for item in items if item["category"] == category
               and np.linalg.norm(point[:2] - item["p"][:2]) <= .045]
    if not matches:
        return None
    item = min(matches, key=lambda x: np.linalg.norm(point[:2] - x["p"][:2]))
    instance = session.visual.instances[item["name"]]
    cloud, counts = cloud_for(instance, session.views)
    log.update(reobserved=item["p"][:3], point_counts=counts)
    if cloud is None:
        return None
    grasp_point, minor, ratio, _ = geom.target(cloud, "T3")
    depth, _ = geom.depth(cloud, grasp_point, "Z2")
    tcp = np.r_[grasp_point[:2], depth_c7(cloud, grasp_point, depth)]
    receiver = relay["target"]
    pose, rotation, _ = contact_pose(session, receiver, tcp, minor, ratio, 0)
    record["arm"] = receiver
    if not approach_contact(session, receiver, pose) or not lift(session, receiver, pose, tcp, cloud):
        return None
    log["received"] = bool(session.record["held"])
    return receiver, tcp, cloud, rotation


def finish_delivery(session, arm, basket, tcp, cloud, rotation, quats, follow):
    for index, (destination, quat) in enumerate(motion.drop_options(session, arm, basket, tcp, cloud, rotation, quats)):
        if not session.move("transport", arm, destination, quat):
            continue
        record = session.record
        record.update(ee_at_basket=session.opening(arm), destination=index + 1)
        lower = session.move("gentle_lower", arm, [*destination[:2], .94], quat)
        if lower:
            session.hold("gentle_settle")
        session.grip("deposit", arm, 1)
        record.update(deposited=True, stop="deposited", low_release=lower)
        if lower and not session.move("gentle_raise", arm, destination, quat):
            raise RuntimeError("Unable to raise the open hand after basket release")
        if follow is not None and follow != arm and session.opening(arm) >= .82:
            return record
        session.retreat_without_capture(arm, record)
        return None
    session.record["stop"] = "drop_plans_rejected"
    return None


def routed_grasp(session, item, basket, quats, prior=None, follow=None):
    key = route_key(session, item, basket)
    route = session.direct_routes.pop(key, None)
    if route is None or ("stop" in route and session.relay_enabled):
        route = test_routes(session, item, basket, quats, prior)
    record = session.record
    record["pregrasp_reachability"] = route["checked"]
    record["cloud_points_by_camera"] = route["counts"]
    if "stop" in route:
        if prior is not None:
            session.retreat_without_capture(prior["arm"], prior)
        record["stop"] = route["stop"]
        return None
    arm = route["arm"]
    pose, rotation, yaw = route["poses"][arm]
    tcp, cloud = route["tcp"], route["cloud"]
    record.update(arm=arm, yaw=yaw, rule="T3", tcp_goal=tcp.tolist(), axis_ratio=route["axis_ratio"],
                  target_fallback=route["target_fallback"], depth_fallback=route["depth_fallback"])
    if not approach_contact(session, arm, pose, prior):
        record["stop"] = "approach_plans_rejected"
        return None
    revised, _ = session.review_destination(arm, item, tcp)
    if revised in session.assignments and revised != item["category"]:
        basket = session.assignments[revised]
        record.update(reclassified_from=item["category"], category=revised, basket_xy=list(basket["p"][:2]))
        new_destinations = motion.drop_options(session, arm, basket, tcp, cloud, rotation, quats)
        if direct_plan(session, arm, pose, new_destinations) is None:
            record["stop"] = "wrist_revised_unreachable"
            session.retreat_without_capture(arm, record)
            return None
        route.pop("relay", None)
    if not lift(session, arm, pose, tcp, cloud):
        return None
    if "relay" in route:
        handed = complete_handoff(session, route["relay"], record["category"])
        if handed is None:
            if record["stop"] == "in_progress":
                record["stop"] = "drop_plans_rejected" if not record["handover_via_center"]["released"] else "relay_reobservation_rejected"
            return None
        arm, tcp, cloud, rotation = handed
    return finish_delivery(session, arm, basket, tcp, cloud, rotation, quats, follow)


def run_candidate(session, use_gate, use_relay, distribute):
    session.relay_enabled = use_relay
    session.direct_routes = {}
    original_grasp, original_assign, original_choose = (
        reference_loop.grasp, reference_loop.side_assignments, reference_loop.choose
    )

    def choose(eligible, placed, locked, switch, side_priority):
        selected, favored = original_choose(eligible, placed, locked, switch, side_priority)
        remaining = [(category, entry) for category, rows in eligible.items()
                     for entry in rows if entry is not favored]
        session.direct_routes.clear()
        for category, entry in [(selected, favored), *sorted(remaining, key=lambda row: row[1][0])]:
            _, item, basket = entry
            route = test_routes(session, item, basket, reference_loop.QUATERNIONS, allow_relay=False)
            session.direct_routes[route_key(session, item, basket)] = route
            if "arm" in route:
                return category, entry
        return selected, favored

    if use_gate:
        reference_loop.grasp = routed_grasp
        reference_loop.choose = choose
    if distribute:
        reference_loop.side_assignments = distribution_assignments
    try:
        return reference_loop.run_loop(session, 16)
    finally:
        reference_loop.grasp, reference_loop.side_assignments, reference_loop.choose = (
            original_grasp, original_assign, original_choose
        )


def route_key(session, item, basket):
    return session.seq, item["name"], basket["name"]
