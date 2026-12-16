"""Runtime Contract (spec 6.2).

Every runtime implements the same logical operations with normalized outputs:
  discover availability, start execution, poll status, cancel, collect output.

Runtimes are independent modules; the headless runtime must be fully usable
without Herdr and vice versa. Registry mirrors the adapter pattern.
"""

_REGISTRY = {}

LIFECYCLE_STATES = ["working", "idle", "blocked", "done", "unknown"]

# Normalized runtime execution states (subset used by the state machine).
NORMALIZED = {
    "working": "running",
    "running": "running",
    "idle": "unknown",
    "blocked": "blocked",
    "done": "completed",
    "completed": "completed",
    "failed": "failed",
    "unknown": "unknown",
}


def normalize_state(raw_state):
    return NORMALIZED.get(raw_state, "unknown")


class BaseRuntime(object):
    id = None

    def capabilities(self):
        return {
            "background_execution": True,
            "cancellation": "unknown",
            "status_inspection": "unknown",
            "blocked_state_detection": "unknown",
        }

    def is_available(self, config):
        """Return (available: bool, reason: str)."""
        raise NotImplementedError

    def start(self, execution, task, prompt_file, config, store):
        """Start the execution; returns the updated execution dict."""
        raise NotImplementedError

    def poll(self, execution, config, store):
        """Inspect an active execution.

        Returns (updates: dict, normalized_status: str, result_payload: dict|None).
        Must not change persistent state itself.
        """
        raise NotImplementedError

    def cancel(self, execution, config):
        """Request cancellation. Returns dict with explicit `outcome` from
        CANCELLATION_OUTCOMES."""
        raise NotImplementedError

    def register(self):
        _REGISTRY[self.id] = self
        return self


def get_runtime(runtime_id):
    if runtime_id not in _REGISTRY:
        raise KeyError(runtime_id)
    return _REGISTRY[runtime_id]


def build_registry():
    from . import headless as _headless  # noqa: F401
    from . import herdr as _herdr  # noqa: F401
    return _REGISTRY
