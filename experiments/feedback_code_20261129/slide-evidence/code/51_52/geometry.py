"""Observation-only geometry for the classification and pickup candidates."""
import numpy as np

def basket_interior(cloud):
    points = np.asarray(cloud, dtype=float)
    if len(points) < 20:
        return None
    origin = np.median(points[:, :2], axis=0)
    _, axes = np.linalg.eigh(np.cov(points[:, :2].T))
    low, high = np.percentile((points[:, :2]-origin) @ axes, (3, 97), axis=0)
    if np.any(high-low <= .024):
        return None
    return origin, axes, low+.012, high-.012, float(np.percentile(points[:, 2], 90))

def inside_3d(item_cloud, interior):
    if item_cloud is None or interior is None:
        return False
    center = np.median(item_cloud, axis=0)
    origin, axes, low, high, rim = interior
    projected = (center[:2]-origin) @ axes
    return bool(np.all(projected > low) and np.all(projected < high) and center[2] < rim-.005)

def compensate_drop(center, grasp_tcp, grasp_yaw, basket_center, drop_yaw):
    def world_rotation(yaw):
        c, s = np.cos(yaw), np.sin(yaw)
        return np.array([[c, -s], [s, c]])
    local = world_rotation(grasp_yaw).T @ (np.asarray(center)[:2]-np.asarray(grasp_tcp)[:2])
    return np.asarray(basket_center)[:2] - np.clip(world_rotation(drop_yaw) @ local, -.035, .035)

def select_category(outside, placed, locked):
    if locked in outside and outside[locked]:
        return locked
    eligible = [key for key in sorted(outside) if outside[key]]
    if not eligible:
        return None
    return max(eligible, key=lambda key: (placed.get(key, 0) > 0, -len(outside[key]),
                                         -np.mean([choice[0] for choice in outside[key]])))

def section_candidates(cloud):
    """Derive up to seven distinct candidates from the public target point cloud."""
    from grasp_geometry import target
    points = np.asarray(cloud, dtype=float)
    if len(points) < 25:
        return []
    xy = points[:, :2]
    origin = xy.mean(axis=0)
    values, basis = np.linalg.eigh(np.cov(xy.T))
    projected = (xy-origin) @ basis
    low, high = np.percentile(projected[:, 1], (2, 98))
    mid = (low+high)/2
    candidates = [(kind, target(points, kind)[0]) for kind in ('T1','T3','T2')]
    for candidate_id, longitudinal in [('c4', mid-(high-low)*.25), ('c5', mid+(high-low)*.25)]:
        band = np.abs(projected[:, 1]-longitudinal) <= .012
        if np.count_nonzero(band) >= 5:
            candidates.append((candidate_id, np.median(points[band], axis=0)))
    anchor = np.r_[origin+basis[:, 1]*mid, np.median(points[:, 2])]
    radial = np.linalg.norm(xy-anchor[:2], axis=1)
    if np.min(radial) > .012 and values[1] < 3.5*max(values[0], 1e-9):
        band = (np.abs(projected[:, 1]-mid)<.012) & (projected[:, 0]>0)
        if np.count_nonzero(band)>=5:
            candidates.append(('c6', np.median(points[band], axis=0)))
    candidates.append(('T0', target(points, 'T0')[0]))
    result = []
    for name, center in candidates:
        center = np.asarray(center)
        relative = (xy-center[:2]) @ basis
        patch = np.abs(relative[:, 1]) <= .012
        if np.count_nonzero(patch)<5:
            continue
        limits = np.percentile(relative[patch, 0], (5,95))
        width = float(limits[1]-limits[0])
        if not .006 <= width <= .068:
            continue
        pads = patch & ((relative[:, 0]<limits[0]-.003) | (relative[:, 0]>limits[1]+.003))
        result.append(dict(id=name, center=center, minor=basis[:, 0], ratio=float(values[1]/max(values[0], 1e-9)),
                           width=width, pad_penalty=float(np.count_nonzero(pads))*0.001))
    return result

def geometry_cost(candidate, center, ik_delta):
    return (float(np.linalg.norm(candidate['center'][:2]-center[:2])) + .6*candidate['pad_penalty']
            + .3*max(0., candidate['width']-.045) + .08*float(np.linalg.norm(ik_delta)))

def rank_candidates(cloud, joint_states, previous=None, table_height=.765):
    """Evaluate analytic IK and geometry before asking the native planner for a path."""
    import teacher_kin as kin
    from grasp_geometry import depth, rotate
    center = (np.percentile(cloud, 2, axis=0) + np.percentile(cloud, 98, axis=0)) / 2
    results = []
    orientations = {
        'left': [.613, -.3593, .6163, .3392],
        'right': [.3814, -.6197, .3785, .572],
    }
    for candidate in section_candidates(cloud):
        tcp = candidate['center'].copy()
        tcp[2] = depth(cloud, tcp, 'Z2')[0] + table_height-.765
        if previous is not None:
            tcp[2] = max(table_height+.007, tcp[2]-.003)
        for arm, start in joint_states.items():
            base = np.asarray(orientations[arm])
            base = kin.rot_from_quat(base/np.linalg.norm(base))
            minor = candidate['minor']
            angle = np.arctan2(minor[1], minor[0])-np.arctan2(base[1,1],base[0,1])
            angles = [angle, angle+np.pi]
            if previous is not None:
                angles += [angle+np.pi/2, angle-np.pi/2]
            for yaw in angles:
                rotation = rotate(base, yaw)
                pose = np.eye(4)
                pose[:3, :3] = rotation
                pose[:3, 3] = tcp
                solution = kin.solve(arm, pose, start)
                if not solution.ok or solution.collides:
                    continue
                cost = geometry_cost(candidate, center, np.asarray(solution.q)-start)
                if previous is not None and np.linalg.norm(tcp[:2]-previous[:2]) < .025:
                    cost += .04
                results.append({**candidate, 'tcp': tcp, 'rotation': rotation, 'arm': arm, 'cost': float(cost)})
    return sorted(results, key=lambda row: (row['cost'], row['id'], row['arm']))
