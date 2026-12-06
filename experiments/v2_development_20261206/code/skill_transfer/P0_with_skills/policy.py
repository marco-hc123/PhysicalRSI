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


import numpy as np
import math
from typing import Sequence
from collections import defaultdict, Counter

def quat_wxyz(rot: np.ndarray) -> tuple[float, float, float, float]:
    """A rotation matrix as a unit quaternion [w, x, y, z] (w >= 0)."""

    m = rot
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = (0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s)
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = ((m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s)
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = ((m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s)
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = ((m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s)
    n = math.sqrt(sum(v * v for v in q))
    q = tuple(v / n for v in q)
    return q if q[0] >= 0 else tuple(-v for v in q)

def rot_from_quat(q: Sequence[float]) -> np.ndarray:
    """[w, x, y, z] to a rotation matrix."""

    w, x, y, z = (float(v) for v in q)
    n = math.sqrt(w * w + x * x + y * y + z * z)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )
def target(cloud, rule):
    xy = cloud[:, :2]
    mean = xy.mean(0)
    val, vec = np.linalg.eigh(np.cov((xy-mean).T))
    major, minor = vec[:, 1], vec[:, 0]
    uv = (xy - mean) @ vec
    mid = np.percentile(uv[:, 1], [2, 98]).mean()
    near = abs(uv[:, 1] - mid) <= .015
    span = np.percentile(xy, [2, 98], axis=0).mean(0)
    if rule == 'T0':
        center = np.median(xy, axis=0)
    elif rule == 'T1':
        center = span
    elif rule == 'T3':
        center = mean + mid * major + np.median(uv[near, 0]) * minor if near.sum() >= 30 else span
    else:
        raise ValueError(rule)
    return np.r_[center,np.median(cloud[:,2])], minor, val[1]/max(val[0],1e-9), bool(rule=='T3' and near.sum()<30)

def depth(cloud, point, rule):
    base = float(np.clip(point[2]-.025,.785,.835))
    if rule == 'Z1':
        return base, False
    dist = np.linalg.norm(cloud[:,:2]-point[:2],axis=1)
    local = cloud[dist<=.015]
    if len(local)<15:
        local=cloud[dist<=.025]
    if len(local)<15:
        return base, True
    top=np.percentile(local[:,2],90)
    return float(np.clip(.765+.55*max(0,top-.765),.783,max(.783,top-.008))), False

def rotate(rot, angle):
    c,s=np.cos(angle),np.sin(angle)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]]) @ rot

def goals(tcp,rot):
    link=tcp-rot[:,0]*.145
    lifts=[round(float(x),4) for x in (max(1.06,link[2]+.14),max(1.06,link[2]+.12),1.06) if x>link[2]+.105]
    return link,list(dict.fromkeys(lifts))

def grasp_pose(robot, arm, tcp, minor, ratio, align):
    q=np.array([.613,-.3593,.6163,.3392] if arm=='left' else [.3814,-.6197,.3785,.572])
    base=rot_from_quat(q/np.linalg.norm(q))
    if align and ratio>=1.4:
        delta=np.arctan2(minor[1],minor[0])-np.arctan2(base[1,1],base[0,1])
        options=[]
        for angle in (delta,delta+np.pi):
            rot=rotate(base,angle); wrist,_=goals(tcp,rot); quat=list(quat_wxyz(rot))
            check=robot.check_ik(arm,wrist,quat,details=True,kinematic=True)
            if check['ok']:options.append((check['joint_cost'],rot))
        if options:base=min(options,key=lambda x:x[0])[1]
    wrist,lifts=goals(tcp,base)
    return np.asarray(wrist),list(quat_wxyz(base)),lifts
def normalized(values):
    vector = np.asarray(values, dtype=float)
    return (vector / np.linalg.norm(vector)).tolist()

def planar_inside(item, basket):
    w, x, y, z = normalized(basket['p'][3:])
    dx, dy = np.asarray(item['p'][:2])-basket['p'][:2]
    lx = (1-2*(y*y+z*z))*dx + 2*(x*y+w*z)*dy
    ly = 2*(x*y-w*z)*dx + (1-2*(x*x+z*z))*dy
    return abs(lx) < basket['d'][0]/2-.012 and abs(ly) < basket['d'][1]/2-.012

def distance(a, b):
    return sum((a['p'][i]-b['p'][i])**2 for i in (0,1))

def initial_assignments(items, baskets, inside):
    by_category = defaultdict(list)
    for item in items:
        by_category[item['category']].append(item)
    anchors = defaultdict(list)
    for index, basket in enumerate(baskets):
        occupants = {item['category'] for item in items if inside(item, basket)}
        if len(occupants) == 1:
            anchors[next(iter(occupants))].append(index)
    order = sorted(by_category, key=lambda cat: (not anchors[cat], -len(by_category[cat]),
                    -np.mean([item.get('confidence', 0.) for item in by_category[cat]]), cat))
    assigned = {}
    for cat in order[:len(baskets)]:
        available = set(range(len(baskets))) - set(assigned.values())
        options = sorted(available.intersection(anchors[cat])) or sorted(available)
        assigned[cat] = min(options, key=lambda i: np.mean([distance(item, baskets[i]) for item in by_category[cat]]))
    return assigned
def neighbor(record, cat, xy):
    return record['category'] == cat and sum((a-b)**2 for a,b in zip(record['xy'],xy)) < .0016

def assignments_now(current, baskets, assigned, inside):
    items = [o for o in current if o['category'] != 'basket']
    visible = sorted((o for o in current if o['category']=='basket'),key=lambda o:tuple(o['p'][:2]))
    def dist(a,b):
        return sum((a['p'][i]-b['p'][i])**2 for i in (0,1))
    available = {}
    for b in visible:
        indices = [i for i, ref in enumerate(baskets) if dist(ref,b)<.0025]
        if not indices:
            indices = [len(baskets)]
            baskets.append(b)
        if len(indices)==1 and indices[0] not in assigned.values():
            available[indices[0]] = b
    pending = {o['category'] for o in items} - set(assigned)
    added = {}
    empty = {}
    for i,b in sorted(available.items()):
        occupants = {o['category'] for o in items if inside(o,b)}
        if not occupants:
            empty[i] = b
        elif len(occupants)==1 and occupants <= pending:
            cat = occupants.pop()
            added[cat] = assigned[cat] = i
            pending.remove(cat)
    while empty and pending:
        options=[]
        for cat in pending:
            group = [o for o in items if o['category']==cat]
            for i,b in empty.items():
                options.append((sum(dist(o,b) for o in group)/len(group),cat,i))
        _,cat,i = min(options)
        added[cat] = assigned[cat] = i
        pending.remove(cat)
        del empty[i]
    return added

def depth_c7(cloud, point, base):
    distance=np.linalg.norm(cloud[:,:2]-point[:2],axis=1)
    local=cloud[distance<=.015]
    if len(local)<15:
        local=cloud[distance<=.025]
    if len(local)<15:
        return base
    top=float(np.percentile(local[:,2],90))
    h=max(0.,top-.765)
    if h>=.025:
        return base
    return float(np.clip(.765+.50*h,.777,max(.777,top-.006)))

def policy(robot,memory):
    visible=robot.observe_3d()['instances']
    baskets=sorted([x for x in visible if x['category']=='basket'],key=lambda x:tuple(x['p'][:2]))
    assigned=initial_assignments([x for x in visible if x['category']!='basket'],baskets,planar_inside)
    records=[]
    directions={a:normalized(q) for a,q in [('left',[.613,-.3593,.6163,.3392]),('right',[.3814,-.6197,.3785,.572])]}
    for turn in range(8):
        if robot.remaining_steps()<=30:break
        scene=robot.observe_3d()['instances'];assignments_now(scene,baskets,assigned,planar_inside)
        choices=[]
        for item in scene:
            cat=item['category'];xy=item['p'][:2]
            if cat not in assigned:continue
            past=[r for r in records if neighbor(r,cat,xy)]
            if len(past)>=2 or any((r['deposited'] and r['opening']>=.020) or r['cooldown']>turn for r in past):continue
            hits=[b for b in scene if b['category']=='basket' and distance(b,baskets[assigned[cat]])<.0025]
            if len(hits)==1 and not planar_inside(item,hits[0]):choices.append((distance(item,hits[0]),item,hits[0]))
        if not choices:break
        _,item,basket=min(choices,key=lambda t:t[0])
        cat=item['category'];xy=item['p'][:2];bx,by=basket['p'][:2]
        cloud=np.asarray(item['cloud'])
        for attempt in range(2):
            rec={'category':cat,'xy':xy,'deposited':False,'opening':0.,'cooldown':0};records.append(rec)
            if not len(cloud):rec['cooldown']=turn+2;break
            point,minor,ratio,_=target(cloud,'T3');z=depth_c7(cloud,point,depth(cloud,point,'Z2')[0])
            if attempt:z=max(.776,z-.004)
            tcp=np.r_[point[:2],z];preferred='left' if xy[0]+bx<0 else 'right'
            for arm in (preferred,'left' if preferred=='right' else 'right'):
                wrist,quat,_=grasp_pose(robot,arm,tcp,minor,ratio,True);high=[*wrist[:2],max(1.02,wrist[2]+.08)]
                if robot.move('approach',arm,high,quat):break
            else:rec['cooldown']=turn+2;break
            robot.gripper(arm,1)
            if robot.move('contact',arm,wrist,quat):
                robot.preclose_servo(arm,wrist,quat,max_steps=8);robot.steady_close(arm)
                if robot.move('lift',arm,wrist+[0,0,.03],quat,slow=True) and robot.move('lift',arm,high,quat):
                    if robot.opening(arm)<.012:
                        robot.gripper(arm,1)
                        if sum(neighbor(r,cat,xy) for r in records)==1:continue
                        robot.retreat_home(arm);break
                    off=-.065 if arm=='left' else .065
                    dests=([[bx+off,by-.035,.99],[bx+off,by-.055,.99]] if abs(bx)<.1 else [[bx-.015,by-.015,1.00],[bx-.0175,by-.035,1.01]])
                    for dest in dests:
                        if robot.move('transport',arm,dest,directions[arm]):
                            rec['opening']=robot.opening(arm);robot.gripper(arm,1)
                            rec['deposited']=True;break
                    if rec['deposited']:robot.retreat_home(arm);break
            rec['cooldown']=turn+2
            if robot.opening(arm)<.82:
                if not robot.move('recover_above_source',arm,high,quat):raise RuntimeError('safe source recovery rejected')
                robot.gripper(arm,1)
            robot.retreat_home(arm);break
    for arm in ('left','right'):
        if robot.opening(arm)<.82:robot.gripper(arm,1)
        state=robot.observe_3d()['state']
        if max(abs(np.asarray(state[arm+'_arm_joint_state'])-state['initial'][arm]))>.08:robot.retreat_home(arm)
    return 'program_complete'
