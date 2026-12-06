import math
import numpy as np


def _unit(v):
    v = np.asarray(v, dtype=float)
    length = float(np.linalg.norm(v))
    if not np.isfinite(length) or length < 1e-12:
        raise ValueError('expected a finite, nonzero direction')
    return v / length


def _perpendicular(n):
    axis = np.eye(3)[int(np.argmin(np.abs(n)))]
    return _unit(np.cross(n, axis))


def finite_points(cloud, voxel_size=None):
    '''Return finite XYZ rows, optionally keeping one measured point per voxel.'''
    p = np.asarray(cloud, dtype=float)
    if p.size == 0:
        return np.empty((0, 3))
    if p.ndim != 2 or p.shape[1] < 3:
        raise ValueError('expected an N by 3 point array')
    p = p[:, :3]
    p = p[np.isfinite(p).all(axis=1)]
    if voxel_size is not None:
        if voxel_size <= 0:
            raise ValueError('voxel_size must be positive')
        cells = np.floor(p / voxel_size).astype(np.int64)
        _, indices = np.unique(cells, axis=0, return_index=True)
        p = p[np.sort(indices)]
    return p


def axis_alignment(source, target, max_angle=math.pi):
    '''Shortest rotation from source toward target, limited to max_angle radians.'''
    a, b = _unit(source), _unit(target)
    cross = np.cross(a, b)
    sine = float(np.linalg.norm(cross))
    angle = min(math.atan2(sine, float(a @ b)), max(0.0, max_angle))
    if angle < 1e-12:
        return np.eye(3)
    x, y, z = cross / sine if sine > 1e-12 else _perpendicular(a)
    k = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
    return np.eye(3) + math.sin(angle) * k + (1. - math.cos(angle)) * (k @ k)


def frame_quaternion(frame):
    '''Convert a right-handed tool-to-world rotation matrix to a wxyz quaternion.'''
    a, b, c, d, e, f, g, h, i = np.asarray(frame, dtype=float).reshape(9)
    t = [1+a+e+i, 1+a-e-i, 1-a+e-i, 1-a-e+i]
    rows = [[t[0], h-f, c-g, d-b], [h-f, t[1], b+d, c+g],
            [c-g, b+d, t[2], f+h], [d-b, c+g, f+h, t[3]]]
    q = _unit(rows[int(np.argmax(t))])
    return q if q[0] >= 0 else -q


def quaternion_frame(q):
    '''Convert a wxyz quaternion to a tool-to-world rotation matrix.'''
    w, x, y, z = _unit(q)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)],
                     [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)],
                     [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def section_contacts(cloud, *, surface_z, preferred_width, max_width,
                     half_band, insertion_depth, surface_clearance, fractions,
                     voxel_size=None, min_samples=4):
    '''Rank pinch contacts on a Z-up cloud. Return (loss, TCP, jaw_axis, width) tuples.

    Lengths use cloud units. Fractions locate sections along the long planar PCA axis.
    Width and its local variation are measured across that axis, not across a box.
    '''
    if not (0 < preferred_width <= max_width and half_band > 0):
        raise ValueError('invalid jaw width or section band')
    p = finite_points(cloud, voxel_size)
    p = p[p[:, 2] >= surface_z]
    if len(p) < max(3, min_samples):
        return []
    origin = p[:, :2].mean(axis=0)
    xy = p[:, :2] - origin
    _, axes = np.linalg.eigh(xy.T @ xy)
    along, across = axes[:, 1], axes[:, 0]
    a, b = xy @ along, xy @ across
    lo, hi = np.percentile(a, [1.5, 98.5])

    def measure(at):
        keep = np.abs(a - at) <= half_band
        if np.count_nonzero(keep) < min_samples:
            return None
        low, high = np.percentile(b[keep], [4, 96])
        return 0.5 * (low + high), high - low, keep

    contacts = []
    for fraction in fractions:
        at = lo + fraction * (hi - lo)
        mid, left, right = (measure(at + shift) for shift in (0., -half_band, half_band))
        if mid is None or left is None or right is None:
            continue
        center, width, keep = mid
        if not 0 < width <= max_width:
            continue
        slope = (right[0] - left[0]) / (2 * half_band)
        jaw = _unit(across - slope * along)
        position = origin + at * along + center * across
        top = float(np.percentile(p[keep, 2], 89))
        z = max(surface_z + surface_clearance, top - insertion_depth)
        loss = (abs(width - preferred_width) + abs(width - left[1])
                + abs(width - right[1]) + half_band * abs(slope)
                + 0.1 * (hi - lo) * abs(fraction - 0.5))
        contacts.append((float(loss), np.r_[position, z], np.r_[jaw, 0.], float(width)))
    return sorted(contacts, key=lambda item: item[0])


def fit_ring(cloud, center_hint, normal_hint, radius_hint, *, radius_tol,
             center_xy_tol, center_axial_tol, normal_angle_tol, plane_tol,
             edge_tol, voxel_size, exclusion_band=None, trials=4200,
             candidate_limit=440, bins=24, min_bins=15, min_points=30,
             max_excluded_bins=8, seed=147):
    '''Fit an exposed circular edge; return (center, radius, normal) or None.

    Center tolerances are transverse and parallel to normal_hint respectively.
    Normal tolerance is in radians, from 0 to pi/2. Optional exclusion_band is
    (axial_low, axial_high, radial_tol): occupied sectors there count against a fit.
    '''
    if min(radius_hint, radius_tol, plane_tol, edge_tol) <= 0:
        raise ValueError('radius and edge tolerances must be positive')
    if not (0 <= normal_angle_tol <= math.pi/2 and 1 <= min_bins <= bins):
        raise ValueError('invalid normal or coverage bound')
    origin = np.asarray(center_hint, dtype=float)
    axis = _unit(normal_hint)
    p = finite_points(cloud, voxel_size) - origin
    h = p @ axis
    outer = radius_hint + radius_tol + edge_tol
    margin = 0. if exclusion_band is None else max(abs(v) for v in exclusion_band)
    p = p[(np.linalg.norm(p - h[:, None]*axis, axis=1) <= center_xy_tol + outer + 2*margin)
          & (np.abs(h) <= center_axial_tol + outer*math.sin(normal_angle_tol) + plane_tol + 2*margin)]
    if len(p) < max(3, min_points):
        return None
    rng = np.random.default_rng(seed)
    i, j, k = rng.integers(len(p), size=(3, trials))
    a, u, v = p[i], p[j]-p[i], p[k]-p[i]
    n = np.cross(u, v)
    n2 = np.sum(n*n, axis=1)
    u2, v2 = np.sum(u*u, axis=1), np.sum(v*v, axis=1)
    keep = n2 > 1e-8*u2*v2
    a, u, v, n = a[keep], u[keep], v[keep], n[keep]
    n2, u2, v2 = n2[keep], u2[keep], v2[keep]
    offset = (u2[:, None]*np.cross(v, n) + v2[:, None]*np.cross(n, u)) / (2*n2[:, None])
    centers, radii = a + offset, np.linalg.norm(offset, axis=1)
    n = n / np.sqrt(n2[:, None])
    n[(n @ axis) < 0] *= -1
    axial = centers @ axis
    valid = ((np.abs(radii-radius_hint) <= radius_tol)
             & (np.abs(axial) <= center_axial_tol)
             & (np.linalg.norm(centers-axial[:, None]*axis, axis=1) <= center_xy_tol)
             & ((n @ axis) >= math.cos(normal_angle_tol)))
    ids = np.flatnonzero(valid)
    if len(ids) > candidate_limit:
        ids = rng.choice(ids, candidate_limit, replace=False)
    candidates = [(np.zeros(3), radius_hint, axis)]
    candidates.extend((centers[i], radii[i], n[i]) for i in ids)

    def coverage(d, mask, normal, tangent):
        patch = d[mask]
        angle = np.arctan2(patch @ np.cross(normal, tangent), patch @ tangent)
        sectors = np.floor((angle + math.pi)*bins/(2*math.pi)).astype(int) % bins
        return len(np.unique(sectors))

    best, best_score = None, -math.inf
    for c, r, normal in candidates:
        d = p - c
        h = d @ normal
        dr = np.sqrt(np.maximum(0., np.sum(d*d, axis=1) - h*h)) - r
        edge = (np.abs(h) <= plane_tol) & (np.abs(dr) <= edge_tol)
        if np.count_nonzero(edge) < min_points:
            continue
        tangent = _perpendicular(normal)
        support = coverage(d, edge, normal, tangent)
        if support < min_bins:
            continue
        excluded = 0
        if exclusion_band is not None:
            low, high, radial_tol = exclusion_band
            excluded = coverage(d, (h > low) & (h < high) & (np.abs(dr) < radial_tol), normal, tangent)
            if excluded > max_excluded_bins:
                continue
        residual = np.mean(np.abs(h[edge]))/plane_tol + np.mean(np.abs(dr[edge]))/edge_tol
        score = support - 0.85*excluded - residual - abs(r-radius_hint)/radius_tol
        if score > best_score:
            best, best_score = (origin+c, float(r), normal.copy()), score
    return best


def pinch_wrist_pose(tcp, finger_direction, jaw_direction, wrist_to_tcp):
    '''World wrist pose for a TCP offset along local +X; local +Y closes the jaws.'''
    x = _unit(finger_direction)
    jaw = np.asarray(jaw_direction, dtype=float)
    y = _unit(jaw - x * (x @ jaw))
    frame = np.column_stack((x, y, np.cross(x, y)))
    return np.asarray(tcp, dtype=float) - wrist_to_tcp*x, frame_quaternion(frame)


def ring_wrist_pose(center, radius, normal, outward_hint, *, radial_inset,
                    axial_depth, tilt, flip_jaws, wrist_to_tcp):
    '''Place a pinch relative to a ring; positive tilt leans the fingers inward.'''
    n = _unit(normal)
    hint = np.asarray(outward_hint, dtype=float)
    u = _unit(hint - n*(hint @ n))
    tcp = np.asarray(center, dtype=float) + (radius-radial_inset)*u - axial_depth*n
    x = -math.sin(tilt)*u - math.cos(tilt)*n
    y = math.cos(tilt)*u - math.sin(tilt)*n
    return pinch_wrist_pose(tcp, x, -y if flip_jaws else y, wrist_to_tcp)


def offset_waypoints(pose, world_offsets):
    '''Construct constant-orientation wrist goals, with offsets relative to pose.'''
    p, q = pose
    p, q = np.asarray(p, dtype=float), _unit(q)
    return [(p + np.asarray(offset, dtype=float), q.copy()) for offset in world_offsets]


def ik_chain(check_ik, arm, waypoints, start=None):
    '''Check a path using a supplied non-actuating public IK evaluator.

    Return joint endpoints in waypoint order, or None on the first rejection.
    Later segments start at the preceding solution, not at the original posture.
    '''
    ends = []
    for p, q in waypoints:
        args = (arm, np.asarray(p, dtype=float).tolist(), _unit(q).tolist())
        result = (check_ik(*args, details=True) if start is None else
                  check_ik(*args, start=start, details=True))
        if not result['ok']:
            return None
        start = result['end']
        ends.append(start)
    return ends


def feature_servo_step(wrist_pose, measured_center, measured_axis, goal_center,
                       goal_axis, *, lateral_deadband, axial_deadband,
                       angle_deadband, max_lateral_step, max_axial_step,
                       max_angle_step):
    '''Propose one feedback correction for a feature rigidly held by the wrist.

    Translation limits apply to the feature center. Rotation pivots about that
    center, so the wrist may travel farther. Check IK before using the new pose.
    '''
    limits = (lateral_deadband, axial_deadband, angle_deadband, max_lateral_step,
              max_axial_step, max_angle_step)
    if min(limits) < 0:
        raise ValueError('deadbands and step limits must be nonnegative')
    wrist, q = wrist_pose
    center = np.asarray(measured_center, dtype=float)
    n, goal = _unit(measured_axis), _unit(goal_axis)
    err = np.asarray(goal_center, dtype=float) - center
    axial = float(err @ goal)
    lateral = err - axial*goal
    distance = float(np.linalg.norm(lateral))
    shift = np.zeros(3)
    if distance > lateral_deadband:
        shift += lateral * min(1., max_lateral_step/distance)
    if abs(axial) > axial_deadband:
        shift += goal * np.clip(axial, -max_axial_step, max_axial_step)
    angle = math.atan2(float(np.linalg.norm(np.cross(n, goal))), float(n @ goal))
    turn = axis_alignment(n, goal, max_angle_step) if angle > angle_deadband else np.eye(3)
    position = center + shift + turn @ (np.asarray(wrist, dtype=float) - center)
    return position, frame_quaternion(turn @ quaternion_frame(q))
