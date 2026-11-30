from manipulation_worker import source_model, work
from policy_models import stack_parent


def policy(session):
    source_model(session, stack_parent(work))
    return 'native_action_budget', {}
