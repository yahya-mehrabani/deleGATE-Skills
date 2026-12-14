"""Runtime layer: shared Runtime Contract + registry + auto selection.

A Runtime encapsulates execution-environment differences behind a common
contract (spec §6.2): discover availability, initialize execution, submit
task input, read output, query status, cancel, collect artifacts, report
capabilities, handle errors.

Selection policy:
  - ``headless`` is always eligible (direct subprocess execution).
  - ``herdr`` requires EXPLICIT opt-in (runtimes.herdr.enabled). ``auto``
    NEVER selects herdr on its own — installation implies nothing.
  - Strict selection (config ``runtime: headless|herdr`` or explicit request)
    never silently falls back; an unavailable runtime is a clear error.
"""

from ..errors import AuthorizationError, ExecutionError, SecurityError

RUNTIME_IDS = ["auto", "headless", "herdr"]


class BaseRuntime:
    id = None
    display_name = None

    def report_capabilities(self):
        raise NotImplementedError

    def available(self, config):
        raise NotImplementedError

    def compatible_with(self, agent_capability):
        raise NotImplementedError


class RuntimeRegistry:
    _runtimes = {}

    @classmethod
    def register(cls, runtime_cls):
        cls._runtimes[runtime_cls.id] = runtime_cls
        return runtime_cls

    @classmethod
    def get(cls, runtime_id):
        return cls._runtimes.get(runtime_id)

    @classmethod
    def ids(cls):
        return sorted(cls._runtimes.keys())


def select_runtime(config, requested, agent_capability, strict=True):
    """Resolve the runtime for an execution.

    requested: 'auto' | 'headless' | 'herdr'
    agent_capability: descriptor from the adapter (runtime compatibility).
    strict=True (default): never silently fall back. Strict selection of an
    unavailable or incompatible runtime raises; auto resolves to headless
    (herdr is opt-in only and is never chosen by auto).
    Returns (runtime_id, rationale).
    """
    headless_cls = RuntimeRegistry.get("headless")
    herdr_cls = RuntimeRegistry.get("herdr")

    if requested not in RUNTIME_IDS:
        raise ExecutionError(f"unknown runtime {requested!r}; expected one of {RUNTIME_IDS}")

    if requested == "auto":
        # Auto: headless first (always available locally). Herdr is opt-in and
        # is never auto-selected; that choice belongs to the user alone.
        agent_supports = agent_capability.get("execution", {}).get("headless")
        if agent_supports is False:
            raise ExecutionError(
                f"agent '{agent_capability.get('id')}' does not support headless execution; "
                "auto mode found no eligible runtime (herdr is never auto-selected)"
            )
        return "headless", "auto: headless is the default execution path; herdr requires explicit opt-in"

    if requested == "headless":
        if not headless_cls or not headless_cls().available(config):
            raise ExecutionError("headless runtime is unavailable on this host")
        if agent_capability.get("execution", {}).get("headless") is False:
            raise ExecutionError(
                f"agent '{agent_capability.get('id')}' does not support headless execution"
            )
        return "headless", "strict selection: headless"

    if requested == "herdr":
        herdr_cfg = (config.get("runtimes") or {}).get("herdr") or {}
        if not herdr_cfg.get("enabled"):
            raise AuthorizationError(
                "runtime 'herdr' requires explicit opt-in (runtimes.herdr.enabled: true). "
                "Herdr being installed does not authorize its use."
            )
        if not herdr_cls or not herdr_cls().available(config):
            raise ExecutionError("herdr runtime is unavailable (CLI not found or not opted in)")
        compat = herdr_cls().compatible_with(agent_capability)
        if not compat:
            raise ExecutionError(
                f"agent '{agent_capability.get('id')}' is not compatible with the herdr runtime"
            )
        return "herdr", "strict selection: herdr (explicit opt-in)"

    raise ExecutionError(f"unhandled runtime selection: {requested!r}")


# Import runtime implementations so registration runs.
from . import headless as _headless  # noqa: E402,F401
from . import herdr as _herdr  # noqa: E402,F401
