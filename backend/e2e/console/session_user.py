"""Which user the console session journey may sign in as, and the runs it must fail on instead."""

from webbpulse.e2e import E2EEnvironment


def session_journey_skips(env: E2EEnvironment) -> bool:
    """Whether the session journey has no place on this run.

    Production has no end-to-end user, so its run signs in as nobody.

    Args:
        env: The run's environment.

    Returns:
        True on production only. Every other run must sign in or fail.
    """
    return env.is_production


def missing_session_user(env: E2EEnvironment, *, ephemeral: bool) -> str:
    """Say why a run that must sign in has no acceptable user to do it with.

    A skipped sign-in journey reads as a passing one, so a run whose setup is missing fails on
    this reason. A staging run must have its own temporary user: the shared durable one is a
    fallback for a mint that failed, and a session proved with it says nothing of that failure.

    Args:
        env: The run's environment.
        ephemeral: Whether the run's user was minted for this run.

    Returns:
        The reason, or an empty string when the user will do.
    """
    if not (env.signs_in or env.signs_in_read_only):
        return f"The {env.environment} run signs in as nobody, so the console session journey cannot run."
    if not env.is_local and not ephemeral:
        return f"The {env.environment} run has no temporary user of its own, so the session journey will not run."
    return ""
