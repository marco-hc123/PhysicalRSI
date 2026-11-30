"""Classification candidate C14."""

from policy.loop import run_loop


def policy(session, memory):
    return run_loop(session, 14)
