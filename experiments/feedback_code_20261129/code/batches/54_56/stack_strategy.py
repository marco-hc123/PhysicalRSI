"""RGB-D ring-wall pickup and concentric stacking variants."""

from dataclasses import dataclass

import numpy as np

import grasp_geometry as geom
import teacher_kin as kin
from classify_interventions import planned
from manipulation_geometry import fit_bowl_rim, relay_points
from pickup_modules import preclose
from policy_models import sam3_masks
from teacher_functions import voxel_downsample_3d, world_points


ARMS = ("left", "right")


@dataclass
class Bowl:
    center: np.ndarray
    radius: float
    points: int
    cloud: np.ndarray


def visible_bowls(model, views):
    clusters = []
    for view in views.values():
        pixels = np.ascontiguousarray(view["color"])
        with model._lock, model._autocast():
            state = model._state_for(pixels)
            detections = model._processor.set_text_prompt(prompt="bowl", state=state)
        for mask, score in sam3_masks(detections):
            if score < .20:
                continue
            rows, cols = np.nonzero(mask)
            xyz, _ = world_points(view, rows, cols)
            xyz = xyz[(xyz[:, 2] > .769) & (xyz[:, 2] < 1.2)
                      & (np.abs(xyz[:, 0]) < .56) & (xyz[:, 1] > -.47) & (xyz[:, 1] < .27)]
            if len(xyz) < 50:
                continue
            fit = fit_bowl_rim(xyz)
            if fit is None:
                continue
            for cloud_set in clusters:
                if np.linalg.norm(fit["center"] - cloud_set[0]) < .028:
                    cloud_set[1].append(xyz)
                    break
            else:
                clusters.append((fit["center"], [xyz]))
    result = []
    for _, cloud_set in clusters:
        cloud = voxel_downsample_3d(np.concatenate(cloud_set), voxel_m=.0018)
        fit = fit_bowl_rim(cloud)
        if fit is not None:
            result.append(Bowl(fit["center"], fit["radius"], fit["points"], cloud))
    return sorted(result, key=lambda bowl: (bowl.center[0], bowl.center[1]))


def wall_contact(session, bowl, arm):
    radial = np.asarray((1., 0.)) if arm == "right" else np.asarray((-1., 0.))
    offset = radial * bowl.radius
    tcp = bowl.center + np.r_[offset, -.009]
    rotation, _, _ = geom.poses(arm, tcp, radial, 3., "Y1", session.joints(arm))
    wrist, _ = geom.goals(tcp, rotation)
    return offset, wrist, kin.quat_wxyz(rotation)


def above(wrist):
    return [*wrist[:2], max(1.02, wrist[2] + .08)]


def pickup_route(session, bowl, arm):
    _, wrist, quat = wall_contact(session, bowl, arm)
    route = planned(session, arm, above(wrist), quat)
    if route is None or planned(session, arm, wrist, quat, route[-1]) is None:
        return None
    return route, wrist, quat


def delivery_route(session, bowl, destination, arm, wrist, quat, start=None):
    source_rotation = kin.rot_from_quat(quat)
    for degrees in (0, 30, -30, 60, -60, 90, -90, 180):
        yaw = np.deg2rad(degrees)
        rotation = geom.rotate(source_rotation, yaw)
        release = destination + rotation @ source_rotation.T @ (wrist - bowl.center)
        delivery_quat = kin.quat_wxyz(rotation)
        for clearance in (.080, .060, .040, .020):
            hover = release + (0., 0., clearance)
            path = planned(session, arm, hover, delivery_quat, start)
            if path is None:
                continue
            descent = planned(session, arm, release, delivery_quat, path[-1])
            if descent is not None:
                return len(path) + len(descent), release, hover, delivery_quat
    return None


def verify_route(session, bowl, destination, arm):
    pickup = pickup_route(session, bowl, arm)
    if pickup is None:
        return None
    route, wrist, quat = pickup
    delivery = delivery_route(session, bowl, destination, arm, wrist, quat, route[-1])
    return (len(route) + delivery[0], arm) if delivery is not None else None


def choose_base(session, bowls, optimize):
    if not optimize:
        return min(bowls, key=lambda bowl: abs(bowl.center[0]))
    scored = []
    for base in bowls:
        destination = base.center + (0., 0., .02)
        reach = sum(
            verify_route(session, bowl, destination, arm) is not None
            for bowl in bowls if bowl is not base for arm in ARMS
        )
        scored.append((reach, -abs(base.center[0]), base))
    return max(scored, key=lambda candidate: candidate[:2])[2]


def stack_one(session, bowl, base, tier, observe, audit, *, only_arm=None, relay_drop=False):
    release_height = .02 if tier >= 3 else .065
    destination = base.center if relay_drop else base.center + (0., 0., release_height)
    options = []
    for arm in (only_arm,) if only_arm else ARMS:
        grasp = pickup_route(session, bowl, arm)
        if grasp is not None:
            route, wrist, quat = grasp
            options.append((len(route), arm, wrist, quat))
    if not options:
        return False
    _, arm, wrist, quat = min(options, key=lambda option: option[:2])
    if not session.move("approach", arm, above(wrist), quat):
        return False
    session.grip("open", arm, 1)
    if not session.move("contact", arm, wrist, quat):
        session.retreat(arm)
        return False
    if tier >= 2:
        preclose(arm, wrist, quat, session.joints, session.correct, lambda row: audit["preclose"].append(row))
        session.steady_close(arm)
    else:
        session.grip("close", arm, 0)
    opening = session.opening(arm)
    audit["contact_opening"].append(opening)
    if tier >= 2 and not session.move("slow_lift", arm, wrist + (0., 0., .024), quat, slow=True):
        session.recover(arm, wrist, quat)
        return False
    if not session.move("lift", arm, above(wrist), quat):
        session.recover(arm, wrist, quat)
        return False
    if tier >= 2 and session.opening(arm) < max(.012, .50 * opening):
        session.recover(arm, wrist, quat)
        return False
    audit["held_after_lift_bowls"] += int(session.opening(arm) >= .012)
    delivery = delivery_route(session, bowl, destination, arm, wrist, quat)
    if delivery is None:
        session.recover(arm, wrist, quat)
        return False
    _, release, hover, delivery_quat = delivery
    if not session.move("stack_hover", arm, hover, delivery_quat):
        session.recover(arm, wrist, quat)
        return False
    if tier >= 3 and not relay_drop:
        close_view = observe(cameras=(f"cam_{arm}_wrist",))
        candidates = [item for item in close_view if np.linalg.norm(item.center[:2] - base.center[:2]) <= .045
                      and abs(item.center[2] - base.center[2]) < .03]
        if not candidates:
            audit["wrist_review"].append({"status": "base_not_resolved"})
            session.recover(arm, wrist, quat)
            return False
        corrected = min(candidates, key=lambda item: np.linalg.norm(item.center - base.center))
        correction = corrected.center - base.center
        release += correction
        hover += correction
        audit["wrist_review"].append({"correction_m": correction.tolist(), "points": corrected.points})
        if np.linalg.norm(correction[:2]) >= .005 and not session.move("stack_wrist_align", arm, hover, delivery_quat):
            session.recover(arm, wrist, quat)
            return False
    if not session.move("stack_release_position", arm, release, delivery_quat, slow=tier >= 3):
        session.recover(arm, wrist, quat)
        return False
    session.hold("stack_settle")
    session.grip("deposit", arm, 1)
    if not session.move("stack_clear", arm, hover, delivery_quat):
        raise RuntimeError("The open gripper could not clear the stack")
    return session.retreat(arm)


def handoff_bowl(session, bowl, base, others, observe, audit):
    obstacles = [point for other in others if other is not bowl for point in other.cloud[:, :2]]
    options = []
    for point in relay_points(obstacles):
        temporary = Bowl(point, bowl.radius, bowl.points, bowl.cloud)
        for source, target in (ARMS, ARMS[::-1]):
            first = verify_route(session, bowl, point, source)
            second = verify_route(session, temporary, base.center + (0., 0., .02), target)
            if first is not None and second is not None:
                options.append((first[0] + second[0], point.tolist(), source, target, temporary))
    if not options:
        return False
    _, point, source, target, temporary = min(options, key=lambda row: row[:4])
    record = {"center": point, "source": source, "target": target, "received": False}
    audit["relay_attempts"].append(record)
    if not stack_one(session, bowl, temporary, 4, observe, audit, only_arm=source, relay_drop=True):
        return False
    seen = [item for item in observe() if np.linalg.norm(item.center[:2] - point[:2]) < .04]
    if not seen:
        return False
    moved = min(seen, key=lambda item: np.linalg.norm(item.center - point))
    record["received"] = stack_one(session, moved, base, 4, observe, audit, only_arm=target)
    return record["received"]


def run_stack(session, tier, detector):
    audit = {"held_after_lift_bowls": 0, "retreat_ok": 0, "rim_points": 0,
             "preclose": [], "wrist_review": [], "contact_opening": [], "relay_attempts": []}
    session.audit = audit

    def observe(cameras=None):
        views = session.views()
        bowls = visible_bowls(detector, views if cameras is None else {name: views[name] for name in cameras})
        audit["rim_points"] = max(audit["rim_points"], max((bowl.points for bowl in bowls), default=0))
        return bowls

    bowls = observe()
    if len(bowls) != 3:
        return "three_rims_not_resolved", audit
    base = choose_base(session, bowls, tier >= 4)
    sources = sorted((bowl for bowl in bowls if bowl is not base),
                     key=lambda bowl: np.linalg.norm(bowl.center[:2] - base.center[:2]))
    for item in sources:
        if session.remaining < 120:
            return "terminal_action_reserve", audit
        direct = tier < 4 or any(verify_route(session, item, base.center + (0., 0., .02), arm) for arm in ARMS)
        ok = (handoff_bowl(session, item, base, bowls, observe, audit) if tier >= 4 and not direct
              else stack_one(session, item, base, tier, observe, audit))
        if not ok:
            return "stack_path_or_measurement_rejected", audit
        if tier >= 2:
            refreshed = [bowl for bowl in observe() if np.linalg.norm(bowl.center[:2] - base.center[:2]) <= .04]
            if not refreshed:
                return "stack_rim_not_reobserved", audit
            base = max(refreshed, key=lambda bowl: bowl.center[2])
    return "stack_sequence_complete", audit
