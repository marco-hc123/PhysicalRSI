from classify_candidate import run_candidate


def policy(session, memory):
    return run_candidate(session, use_gate=False, use_relay=False, distribute=False)
