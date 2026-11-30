"""Preserve the native action guards when recovering a rejected movement."""

import numpy as np


PLAN_BOUND = "Native CuRobo path exceeds primitive bound"
TRACKING_ERROR = "Observed robot diverged from planned trajectory"


class RollbackRejected(RuntimeError):
    """Unable to return through measured waypoints without violating a guard."""


def error_from(actual, target):
    return float(np.max(np.abs(np.asarray(actual) - target)))


def rollback(session, arm, measured, phase):
    """Retrace only configurations measured on the just-executed path."""
    if not measured:
        return
    if len(measured) + 4 > 1100 - session.seq:
        raise RollbackRejected("The native step limit cannot accommodate a guarded backtrack")

    session.phase = "recover_backtrack"
    target_tolerance = .025 if phase == "gentle_lower" else .08
    for target in reversed(measured):
        target = np.asarray(target)
        if error_from(session.joints(arm), target) > session.robot.max_joint_step:
            raise RollbackRejected("A recorded return waypoint exceeds the native joint-step guard")
        session.correct(arm, target.tolist())
    initial = measured[0]
    for _ in range(3):
        remaining = error_from(session.joints(arm), initial)
        if remaining < target_tolerance:
            return
        if remaining > session.robot.max_joint_step:
            break
        session.correct(arm, initial.tolist())
    if error_from(session.joints(arm), initial) >= target_tolerance:
        raise RollbackRejected("The arm could not settle at the original pose")


def try_move(session, underlying, phase, arm, position, quat, *, slow=False):
    """Convert only evidenced, bounded movement failures into explicit rejections."""
    start = session.seq
    old_step = session.robot.step
    measured = []

    def track(action, *, deadline):
        measured.append(np.asarray(session.joints(arm),dtype=float).copy())
        return old_step(action,deadline=deadline)

    session.robot.step = track
    try:
        return underlying(phase,arm,position,quat,slow=slow)
    except ValueError as exc:
        reason = str(exc)
        if reason not in (PLAN_BOUND,TRACKING_ERROR):
            raise
        if reason == PLAN_BOUND and (measured or session.seq != start):
            raise
    finally:
        session.robot.step = old_step

    action_count = session.seq - start
    details = dict(phase=phase,arm=arm,reason=reason,issued_steps=action_count,start_sequence=start)
    session.record.setdefault("motion_recoveries",[]).append(details)
    try:
        if action_count:
            if action_count != len(measured):
                raise RollbackRejected("The number of measured waypoints and applied actions differs")
            rollback(session,arm,measured,phase)
    except (RollbackRejected,ValueError) as exc:
        session.motion_cleanup_blocked = True
        details.update(rollback_ok=False,rollback_error=str(exc),end_sequence=session.seq)
        raise RollbackRejected(f"Unrecoverable {phase} rejection: {exc}") from exc
    details.update(rollback_ok=True,rollback_steps=session.seq-start-action_count,end_sequence=session.seq)
    session.record.setdefault("moves",[]).append(dict(phase=phase,arm=arm,seq=session.seq,
                                                        ok=False,reason=reason))
    return False
