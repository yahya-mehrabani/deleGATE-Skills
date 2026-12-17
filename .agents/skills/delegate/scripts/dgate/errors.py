"""Error types and exit codes for the delegate deterministic execution layer.

Exit codes are part of the public script contract (docs/cli.md):
  0  success
  2  usage error (bad arguments)
  3  validation error (config, schema, plan, state)
  4  not found (run/task/execution/agent/worktree)
  5  state conflict (invalid transition, duplicate execution, locked)
  6  authorization / policy denial (approval missing, agent not allowed, herdr opt-in)
  7  process / runtime error (spawn failure, runtime unavailable)
  8  timeout
  9  internal error (bug)
"""

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_VALIDATION = 3
EXIT_NOT_FOUND = 4
EXIT_CONFLICT = 5
EXIT_AUTHORIZATION = 6
EXIT_RUNTIME = 7
EXIT_TIMEOUT = 8
EXIT_INTERNAL = 9


class DelegateError(Exception):
    """Base error. `exit_code` maps to the documented script exit codes."""

    exit_code = EXIT_INTERNAL
    error_code = "internal_error"

    def __init__(self, message, *, details=None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self):
        return {
            "error": self.error_code,
            "message": self.message,
            "details": self.details,
        }


class UsageError(DelegateError):
    exit_code = EXIT_USAGE
    error_code = "usage_error"


class ValidationError(DelegateError):
    exit_code = EXIT_VALIDATION
    error_code = "validation_error"


class NotFoundError(DelegateError):
    exit_code = EXIT_NOT_FOUND
    error_code = "not_found"


class ConflictError(DelegateError):
    exit_code = EXIT_CONFLICT
    error_code = "conflict"


class AuthorizationError(DelegateError):
    exit_code = EXIT_AUTHORIZATION
    error_code = "authorization_error"


class RuntimeErrorError(DelegateError):
    exit_code = EXIT_RUNTIME
    error_code = "runtime_error"


class TimeoutErrorError(DelegateError):
    exit_code = EXIT_TIMEOUT
    error_code = "timeout"


class LockError(ConflictError):
    error_code = "lock_error"
