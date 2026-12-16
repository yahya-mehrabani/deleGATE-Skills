"""Runtime selection (spec 6.1, 6.5).

- `auto`: select an eligible runtime based on authorization, availability,
  compatibility, and task requirements. Fallback within auto is permitted and
  must be recorded.
- `headless` / `herdr`: strict selection — never silently falls back.
"""

from ..errors import AuthorizationError, RuntimeErrorError
from . import base as rt


def select_runtime(config, agent_id, task=None):
    """Return (runtime_id, reason, fallback_from).

    Raises AuthorizationError/RuntimeErrorError for strict selections that
    cannot be honored.
    """
    requested = config.get("runtime", "auto")
    registry = rt.build_registry()

    if requested == "headless":
        runtime = registry["headless"]
        available, reason = runtime.is_available(config)
        if not available:
            raise RuntimeErrorError(
                "strict runtime 'headless' is unavailable: %s (no fallback permitted)"
                % reason, details={"runtime": "headless"})
        return "headless", "strictly configured runtime", None

    if requested == "herdr":
        herdr = registry["herdr"]
        if not herdr.is_authorized(config):
            raise AuthorizationError(
                "strict runtime 'herdr' requires explicit opt-in "
                "(runtimes.herdr.authorized: true); no fallback permitted")
        available, reason = herdr.is_available(config)
        if not available:
            raise RuntimeErrorError(
                "strict runtime 'herdr' is unavailable: %s (no fallback permitted)"
                % reason, details={"runtime": "herdr"})
        return "herdr", "strictly configured runtime", None

    # auto
    headless = registry["headless"]
    available, reason = headless.is_available(config)
    if available:
        return "headless", "auto: headless available (default)", None
    herdr = registry["herdr"]
    if herdr.is_authorized(config):
        h_available, h_reason = herdr.is_available(config)
        if h_available:
            return "herdr", "auto: headless unavailable (%s); authorized herdr used" % reason, \
                "headless"
    raise RuntimeErrorError(
        "auto runtime selection failed: headless unavailable (%s) and no authorized "
        "alternative runtime is available" % reason,
        details={"runtime": "auto"},
    )


def check_current_session_control(config, runtime_id):
    """Controlling the current Herdr session requires HERDR_ENV=1 (spec 6.4)."""
    if runtime_id != "herdr":
        return
    import os
    registry = rt.build_registry()
    herdr = registry["herdr"]
    if herdr.is_authorized(config) and not herdr.herdr_env():
        raise AuthorizationError(
            "controlling the current Herdr session requires HERDR_ENV=1 in the "
            "delegate environment; refusing to control the session")
