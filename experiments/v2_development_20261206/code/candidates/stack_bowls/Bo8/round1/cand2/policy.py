import math
import numpy as np


def _read(robot, fresh):
    obs = robot.observe_3d(reobserve=fresh)
    rows = list(obs.get('instances', []))
    labeled = [v for v in rows if 'bowl' in (str(v.get('category', '')) + ' ' + str(v.get('name', ''))).lower()]
    if labeled and len(rows) > 3:
        rows = labeled
    out = []
    for v in rows:
        p = np.asarray(v['p'], dtype=float).reshape(-1)[:3]
        if len(p) != 3 or not np.isfinite(p).all():
            continue
        pts = np.asarray(v.get('cloud', []), dtype=float).reshape(-1, 3)
        pts = pts[np.all(np.isfinite(pts), axis=1)]
        r = v.get('radius')
        if r is None or not np.isfinite(r) or r <= .01:
            if len(pts) < 5:
                continue
            r = np.percentile(np.linalg.norm(pts[:, :2] - p[:2], axis=1), 93)
        top = float(np.percentile(pts[:, 2], 97)) if len(pts) >= 8 else float(p[2])
        out.append({'p': p.copy(), 'r': float(r), 'top': top})
    return out, float(obs['z_table'])


def _yaw(q, a):
    w, x, y, z = q
    c, s = math.cos(a / 2), math.sin(a / 2)
    u = np.array([c*w - s*z, c*x - s*y, c*y + s*x, c*z + s*w])
    return (u if u[0] >= 0 else -u).tolist()


def _xaxis(q):
    w, x, y, z = q
    return np.array([1 - 2*(y*y + z*z), 2*(x*y + w*z), 2*(x*z - w*y)])


def _turn(v, a):
    c, s = math.cos(a), math.sin(a)
    return np.array([c*v[0] - s*v[1], s*v[0] + c*v[1], v[2]])


def _route(robot, arm, p, q, start):
    if start is None:
        return robot.check_ik(arm, p, q, details=True)
    return robot.check_ik(arm, p, q, start=start, details=True)


def _delivery(robot, arm, delta, q, dest, start, exclude=()):
    for degrees in (0, 30, -30, 60, -60, 90, -90, 150, -150, 180):
        a = math.radians(degrees)
        dq = _yaw(q, a)
        release = dest + _turn(delta, a)
        if not robot.check_ik(arm, release, dq, details=True, kinematic=True)['ok']:
            continue
        for dz in (.075, .045, .022):
            key = (degrees, dz)
            if key in exclude:
                continue
            hover = release + [0, 0, dz]
            h = _route(robot, arm, hover, dq, start)
            if h['ok'] and robot.check_ik(arm, release, dq, start=h['end']):
                return hover, release, dq, key
    return None


def _plan(robot, b, dest, retry):
    center = b['p']
    offsets = (0, -35, 35, -75, 75, 180) if not retry else (-25, 25, 0, -70, 70, 180)
    for offset in offsets:
        picks = []
        for arm, nominal in (('left', [.613, -.3593, .6163, .3392]), ('right', [.3814, -.6197, .3785, .572])):
            q0 = np.array(nominal) / np.linalg.norm(nominal)
            w, x, y, z = q0
            closing_dir = math.atan2(1 - 2*(x*x + z*z), 2*(x*y - w*z))
            bearing = (math.pi if arm == 'left' else 0.) + math.radians(offset)
            radial = np.array([math.cos(bearing), math.sin(bearing)])
            r = b['r'] - (.0015 if retry else 0.)
            tcp = center + np.r_[r * radial, -.012 if retry else -.009]
            for flip in (0., math.pi):
                q = _yaw(q0, bearing - closing_dir + flip)
                wrist = tcp - .145 * _xaxis(q)
                ki = robot.check_ik(arm, wrist, q, details=True, kinematic=True)
                if not ki['ok']:
                    continue
                high = wrist.copy()
                high[2] = max(1.02, high[2] + .083)
                h = _route(robot, arm, high, q, None)
                if not h['ok']:
                    continue
                c = _route(robot, arm, wrist, q, h['end'])
                if c['ok']:
                    picks.append((h['length'] + c['length'], ki['joint_cost'], arm, high, wrist, q, h['end']))
        for _, _, arm, high, wrist, q, end in sorted(picks, key=lambda e: e[:2]):
            delivery = _delivery(robot, arm, wrist - center, q, dest, end)
            if delivery is not None:
                return arm, high, wrist, q, delivery
    return None


def _put_back(robot, arm, high, wrist, q):
    if robot.move('recover_over_source', arm, high, q):
        for dz in (.006, .024):
            if robot.move('recover_lower', arm, wrist + [0, 0, dz], q):
                robot.gripper(arm, 1)
                robot.move('recover_clear', arm, high, q)
                return robot.retreat_home(arm)
        robot.gripper(arm, 1)
        return robot.retreat_home(arm)
    return False


def _transfer(robot, b, dest, retry):
    plan = _plan(robot, b, dest, retry)
    if plan is None:
        return 'no_plan'
    arm, high, wrist, q, d = plan
    if not robot.move('approach', arm, high, q):
        return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
    if not robot.move('contact', arm, wrist, q):
        return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
    robot.gripper(arm, 0)
    if not robot.move('lift', arm, high, q):
        robot.gripper(arm, 1)
        robot.move('clear_source', arm, high, q)
        return 'retry' if robot.retreat_home(arm) else 'retreat_rejected'
    excluded = []
    for k in range(3):
        if d is None:
            break
        hover, release, dq, key = d
        if robot.move('stack_hover', arm, hover, dq) and robot.move('stack_release_position', arm, release, dq, slow=True):
            robot.step_joint_delta(arm, [0.0]*6)
            robot.gripper(arm, 1)
            if not robot.move('stack_clear', arm, hover, dq):
                robot.move('short_clear', arm, release + [0, 0, .027], dq)
            return 'placed' if robot.retreat_home(arm) else 'retreat_rejected'
        excluded.append(key)
        if k < 2:
            d = _delivery(robot, arm, wrist - b['p'], q, dest, None, excluded)
    return 'retry' if _put_back(robot, arm, high, wrist, q) else 'recovery_rejected'


def _dist(a, b):
    return float(np.linalg.norm(a[:2] - b[:2]))


def _source_match(items, b, base):
    nearby = [v for v in items if _dist(v['p'], base['p']) > 1.25 * base['r']]
    if nearby:
        v = min(nearby, key=lambda t: _dist(b['p'], t['p']))
        if _dist(b['p'], v['p']) < min(.060, .44 * _dist(b['p'], base['p'])):
            return v
    return None


def _tower(items, base, height):
    close = [v for v in items if _dist(v['p'], base['p']) < .75 * base['r']]
    target = base['p'].copy()
    bias = float(np.clip(base['top'] - target[2], -.018, .040))
    def level(v):
        return max(v['p'][2], v['top'] - bias)
    if close:
        top = max(close, key=level)
        rise = level(top) - target[2]
        if .004 < rise <= height + .025:
            target[:2] += .65 * (top['p'][:2] - target[:2])
            target[2] += rise
            return target, True
    target[2] += .48 * height
    return target, False


def policy(robot, memory):
    bowls, table = _read(robot, False)
    if len(bowls) != 3:
        bowls, table = _read(robot, True)
    if len(bowls) != 3:
        return 'three_rims_not_resolved'
    base = min(bowls, key=lambda b: abs(b['p'][0]))
    sources = sorted([b for b in bowls if b is not base], key=lambda b: _dist(b['p'], base['p']))
    seat = base['p'].copy()
    height = float(np.clip(max(base['top'], seat[2]) - table + .005, .046, .082))
    robot.gripper('left', 1)
    robot.gripper('right', 1)
    fresh = []
    for i, original in enumerate(sources):
        b = _source_match(fresh, original, base) or original
        for attempt in range(2):
            if robot.remaining_steps() < 120:
                return 'terminal_action_reserve'
            result = _transfer(robot, b, seat + [0, 0, height], attempt > 0)
            if result not in ('placed', 'no_plan', 'retry'):
                return result
            fresh, _ = _read(robot, True)
            at_source = _source_match(fresh, b, base)
            if result == 'placed':
                new_seat, elevated = _tower(fresh, base, height)
                missed = at_source is not None and (i == 1 or not elevated)
                if not missed:
                    seat = new_seat
                    break
                result = 'bowl_still_at_source'
            if attempt == 1:
                return result
            if at_source is not None:
                b = at_source
    return 'stack_sequence_complete'
