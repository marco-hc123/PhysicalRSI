from policy_models import detector
from stack_strategy import run_stack


def policy(session):
    session.setup_motion()
    return run_stack(session, 1, detector())
