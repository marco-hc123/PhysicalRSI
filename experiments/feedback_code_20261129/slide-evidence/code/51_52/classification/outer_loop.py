"""C8/C9 control changes over the frozen C7 grasp path."""
from collections import Counter, defaultdict

import numpy as np
from closed_loop import neighbor

from geometry import select_category

ARMS = ('left', 'right')
RECOVERABLE = {
    'selected_instance_cloud_missing', 'contact_plan_rejected',
    'lift_plan_rejected', 'drop_plans_rejected', 'approach_plans_rejected',
}

def normalized(values):
    vector = np.asarray(values, dtype=float)
    return (vector / np.linalg.norm(vector)).tolist()

QUATERNIONS = {
    'left': normalized([.613, -.3593, .6163, .3392]),
    'right': normalized([.3814, -.6197, .3785, .572]),
}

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

def observations(session):
    scene = session.scene()
    instances = session.visual.instances
    items = []
    for name, data in scene['objects'].items():
        category, _, suffix = name.rpartition('_')
        if not suffix.isdigit() or len(data['pose']) != 7 or len(data['dims']) != 3:
            continue
        values = (*data['pose'], *data['dims'])
        if not np.isfinite(values).all() or min(data['dims']) <= 0:
            continue
        items.append({'category': category, 'p': data['pose'], 'd': data['dims'],
                      'confidence': instances.get(name, {}).get('score', 0.), 'name': name})
    return items

def blocked(session, item, turn):
    past = [record for record in session.records if neighbor(record, item['category'], item['p'][:2])]
    return len(past) >= 2 or any((record['deposited'] and record.get('ee_at_basket', 0)>=.020) or record.get('cooldown_until', 0)>turn for record in past)

def run_loop(session, tier):
    initial = observations(session)
    baskets = sorted((item for item in initial if item['category']=='basket'), key=lambda item: tuple(item['p'][:2]))
    inside = session.inside if tier >= 10 else planar_inside
    assignment = initial_assignments([item for item in initial if item['category']!='basket'], baskets, inside)
    placed = Counter()
    locked = None
    final_sweep = False
    max_turns = 15 if tier>=9 else 8
    try:
        for turn in range(max_turns):
            if session.seq >= (1005 if tier>=9 else 1070):
                return 'terminal_action_reserve'
            current = observations(session)
            session.update_assignments(current, baskets, assignment, inside)
            visible = [item for item in current if item['category']=='basket']
            outside = defaultdict(list)
            for item in current:
                category = item['category']
                if category not in assignment or blocked(session, item, turn):
                    continue
                anchor = baskets[assignment[category]]
                matches = [basket for basket in visible if distance(basket, anchor)<.0025]
                if len(matches)==1 and not inside(item, matches[0]):
                    outside[category].append((distance(item, matches[0]), item, matches[0]))
            if not outside:
                if tier==12 and not final_sweep and 1100-session.seq>=140:
                    session.clean_terminal()
                    session.cached = -1
                    final_sweep = True
                    continue
                return 'no_eligible_objects'
            if tier>=9:
                locked = select_category(outside, placed, locked)
                choices = outside[locked]
            else:
                choices = [entry for entries in outside.values() for entry in entries]
            _, item, basket = min(choices, key=lambda entry: entry[0])
            session.begin(item['category'], item['p'][:2], basket['p'][:2])
            session.record.update(turn=turn, locked_category=locked)
            session.assignments = {cat: baskets[i] for cat, i in assignment.items()}
            session.last_in_category = len(outside[item['category']]) == 1
            session.migrated_turn(f'C{tier}', item, basket, QUATERNIONS)
            if session.record['deposited']:
                placed[session.record['category']] += 1
            elif session.record['stop'] in RECOVERABLE:
                session.record['cooldown_until'] = turn+2
                session.recover_failed_item()
        return 'turn_limit'
    finally:
        session.clean_terminal()
