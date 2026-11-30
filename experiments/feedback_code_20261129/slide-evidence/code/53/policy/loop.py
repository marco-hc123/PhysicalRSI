"""Execute the C13–C16 interventions over the frozen C12 observer and controls."""

from collections import Counter, defaultdict

from outer_loop import QUATERNIONS, RECOVERABLE, initial_assignments, observations
from geometry import select_category
from policy.control import associate, distance, mid, side_assignments
from policy.motion import grasp


def visible_baskets(items, anchors):
    visible = {}
    for basket in sorted((item for item in items if item["category"] == "basket"),
                         key=lambda item: tuple(item["p"][:2])):
        matches = [i for i, anchor in enumerate(anchors) if distance(anchor,basket) < .0025]
        if not matches:
            matches = [len(anchors)]
            anchors.append(basket)
        if len(matches) == 1:
            visible[matches[0]] = basket
    return visible


def get_outside(session, items, visible, assigned):
    outside = defaultdict(list)
    for item in items:
        category = item["category"]
        basket = visible.get(assigned.get(category))
        if basket is None or item.get("deferred") or session.inside(item,basket):
            continue
        outside[category].append((distance(item,basket),item,basket))
    return outside


def observe_turn(session, anchors, assigned, tracks, initialize=False):
    seen = observations(session)
    visible = visible_baskets(seen,anchors)
    items = [item for item in seen if item["category"] != "basket"]
    session.add_public_geometry(items)
    if session.tier >= 15 and not initialize:
        session.route_items(items, assigned)
    if session.tier >= 14:
        candidates = [item for item in items if not item.get("deferred")]
        added = side_assignments(candidates,visible,assigned,session.inside)
        assigned.update(added)
    elif initialize:
        added = initial_assignments(items,anchors,session.inside)
        assigned.update(added)
    else:
        session.update_assignments(seen,anchors,assigned,session.inside)
        added = {}
    if session.tier >= 15 and initialize:
        session.seed_prototypes(items, assigned, visible)
        session.route_items(items,assigned)
    if session.tier >= 14 or initialize:
        session.save_assignments(visible, assigned, added)
    workspace = [item for item in items if assigned.get(item["category"]) not in visible
                 or not session.inside(item,visible[assigned[item["category"]]])]
    tracks[:] = associate(tracks,workspace)
    # A visually mis-sorted object inside another basket can still be corrected.
    for item in items:
        if "track" not in item:
            associate([], [item])
    session.assignments = {cat:visible[i] for cat,i in assigned.items() if i in visible}
    session.assignment_indices = assigned
    return get_outside(session,items,visible,assigned)


def choose(eligible, placed, locked, switch, side_priority):
    candidates = eligible
    if side_priority:
        candidates = {cat: rows for cat,rows in eligible.items()
                      if not mid(rows[0][2])} or eligible
    if switch:
        alternatives = {cat: rows for cat,rows in candidates.items() if cat != locked
                        and len(rows) == 1 and rows[0][1]["confidence"] >= .25}
        if alternatives:
            candidates = alternatives
            locked = None
    category = select_category(candidates,placed,locked)
    return category, min(candidates[category],key=lambda entry:entry[0])


def overlap_candidate(session, eligible, item, turn):
    if session.tier != 16 or turn >= 21 or 1100-session.seq < 255 or abs(item["p"][0]) <= .08:
        return None
    side = "left" if item["p"][0] < 0 else "right"
    options = [
        row for cat, rows in eligible.items() if cat != item["category"]
        for row in rows if abs(row[1]["p"][0]) > .08
        and (row[1]["p"][0] < 0) != (side == "left")
        and (row[1].get("prototype_score") or 0.) >= .86
        and row[1]["track"].attempts == 0
    ]
    return min(options, key=lambda row:row[0],default=None)


def run_turn(session, entry, outside, turn, follow=None, prior=None):
    _, item, basket = entry
    category = item["category"]
    session.begin(category,item["p"][:2],basket["p"][:2])
    session.record.update(turn=turn, stagnant_before=item["track"].attempts,
                          visual_route=item.get("route"), seen_as=item["seen_as"])
    session.last_in_category = len(outside[category]) == 1
    arm = None if follow is None else ("left" if follow[1]["p"][0] < 0 else "right")
    pending = grasp(session,item,basket,QUATERNIONS,prior=prior,follow=arm)
    record = session.record
    if record["stop"] in RECOVERABLE:
        session.recover_failed_item()
    else:
        report = record.get("retreat")
        if report and not report["ok"]:
            session.clean_terminal()
    item["track"].tried(turn,record.get("arm"))
    return pending, record


def run_loop(session, tier):
    if session.tier != tier:
        raise ValueError("Worker tier does not match the frozen candidate")
    assigned, tracks, baskets = {}, [], []
    placed = Counter()
    outside = observe_turn(session,baskets,assigned,tracks,initialize=True)
    locked, switched, final_sweep = None, False, False
    turn = 0
    try:
        while turn < 22:
            if 1100-session.seq < 85:
                return "terminal_action_reserve"
            eligible = {cat: [row for row in rows if row[1]["track"].eligible(turn)]
                        for cat,rows in outside.items()}
            eligible = {cat: rows for cat,rows in eligible.items() if rows}
            if not eligible:
                cooling = any(track.attempts < 3 and turn < track.cooldown_until
                              for rows in outside.values() for _,item,_ in rows for track in (item["track"],))
                if cooling:
                    turn += 1
                    continue
                if not final_sweep and 1100-session.seq >= 140:
                    session.clean_terminal()
                    session.cached = -1
                    outside = observe_turn(session,baskets,assigned,tracks)
                    final_sweep = True
                    continue
                return "no_eligible_objects"

            locked, entry = choose(eligible,placed,locked,switched,tier >= 14)
            follow = overlap_candidate(session,eligible,entry[1],turn)
            pending, record = run_turn(session,entry,outside,turn,follow=follow)
            evaluated = [(record,entry[1])]
            turn += 1
            if pending is not None:
                if 1100-session.seq < 160:
                    session.retreat_without_capture(pending["arm"],pending)
                else:
                    _, next_record = run_turn(session,follow,outside,turn,prior=pending)
                    evaluated.append((next_record,follow[1]))
                    turn += 1
            new_outside = observe_turn(session,baskets,assigned,tracks)
            switched = False
            for record, item in evaluated:
                category = record["category"]
                if record["deposited"]:
                    before, after = len(outside[category]),len(new_outside[category])
                    settled = after < before
                    record.update(outside_before=before,outside_after=after,verified_basket_gain=settled,
                                  bounced_or_unsettled=not settled)
                    if settled:
                        placed[category] += 1
                        session.record_prototype(category,item,record)
                if record is evaluated[0][0]:
                    switched = record.get("bounced_or_unsettled",False) or record["stop"] == "drop_plans_rejected"
            outside = new_outside
        return "turn_limit"
    finally:
        session.clean_terminal()
