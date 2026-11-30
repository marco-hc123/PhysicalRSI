from classify_candidate import run_candidate


def policy(session, memory):
    return run_candidate(session, use_gate=True, use_relay=True, distribute=True)
