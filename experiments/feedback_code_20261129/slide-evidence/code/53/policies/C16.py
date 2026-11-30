"""Classification candidate C16."""

from policy.loop import run_loop


def policy(session, memory):
    return run_loop(session, 16)
