"""Geometric primitives for public RGB-D observations in the three-task study."""

from itertools import product

import numpy as np


RELAY_HEIGHT = 0.80
RELAY_CLEARANCE = 0.065


def relay_points(obstacles):
    """Yield clear table waypoints in the approved middle grid."""
    xy = np.asarray(obstacles, dtype=float).reshape(-1, 2)
    if not np.isfinite(xy).all():
        raise ValueError("Nonfinite public workspace points")
    for x, y in product((-.03, 0., .03), (-.26, -.22, -.18)):
        if len(xy) and np.any(np.linalg.norm(xy - (x, y), axis=1) < RELAY_CLEARANCE):
            continue
        yield np.array([x, y, RELAY_HEIGHT])


def fit_bowl_rim(points):
    """Fit a horizontal rim to observed upper-ring points and report confidence."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    points = points[np.isfinite(points).all(axis=1)]
    if len(points) < 50:
        return None
    top = np.percentile(points[:, 2], 90)
    ring = points[np.abs(points[:, 2] - top) <= .009]
    if len(ring) < 50:
        return None
    origin = np.mean(ring[:, :2], axis=0)
    xy = ring[:, :2] - origin
    square = np.sum(xy * xy, axis=1)
    design = np.column_stack((2 * xy, np.ones(len(xy))))
    for _ in range(2):
        params, _, rank, _ = np.linalg.lstsq(design, square, rcond=None)
        if rank < 3:
            return None
        radius2 = params[2] + np.sum(params[:2] ** 2)
        if not .025**2 <= radius2 <= .12**2:
            return None
        radius = float(np.sqrt(radius2))
        residual = np.abs(np.linalg.norm(xy - params[:2], axis=1) - radius)
        good = residual < max(.004, 2 * np.median(residual))
        xy, square, ring, design = xy[good], square[good], ring[good], design[good]
        if len(xy) < 50:
            return None
    center = origin + params[:2]
    angles = np.sort(np.arctan2(xy[:, 1] - params[1], xy[:, 0] - params[0]))
    coverage = 2 * np.pi - np.max(np.diff(np.r_[angles, angles[0] + 2 * np.pi]))
    if coverage < np.pi / 2:
        return None
    return {
        "center": np.r_[center, np.median(ring[:, 2])],
        "radius": radius,
        "points": len(ring),
        "coverage_rad": float(coverage),
    }


def tube_tip_vector(points, gripper_origin, insertion_direction):
    """Measure the visible distal end of a held tube, without a fixed tool offset."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    points = points[np.isfinite(points).all(axis=1)]
    if len(points) < 30:
        return None
    center = np.median(points, axis=0)
    _, axes = np.linalg.eigh(np.cov((points - center).T))
    axis = axes[:, -1]
    direction = np.asarray(insertion_direction, dtype=float)
    if axis @ direction < 0:
        axis = -axis
    if axis @ direction < .8:
        return None
    along = (points - center) @ axis
    length = np.percentile(along, 97) - np.percentile(along, 3)
    if not .035 <= length <= .22:
        return None
    radial = points - center - along[:, None] * axis
    if np.percentile(np.linalg.norm(radial, axis=1), 90) > .025:
        return None
    tip = center + np.percentile(along, 97) * axis
    return tip - gripper_origin


def insertion_probe_targets(center):
    """Return the approved cross probes after an upward retreat."""
    center = np.asarray(center, dtype=float)
    raised = center + (0., 0., .006)
    for offset in ((.0025, 0., 0.), (-.0025, 0., 0.), (0., .0025, 0.), (0., -.0025, 0.)):
        yield raised + offset, center + offset
