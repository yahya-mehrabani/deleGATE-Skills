"""Error types and exit-code contract for the delegate CLI.

Exit codes (documented in references/cli.md):
  0  success
  1  generic failure
  2  usage / configuration error
  3  not found
  4  invalid state / state conflict
  5  execution or verification failure
  6  authorization / security denial
  7  timeout
"""


class DelegateError(Exception):
    exit_code = 1
    kind = "error"

    def __init__(self, message, details=None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self):
        return {"error": self.kind, "message": self.message, "details": self.details}


class ConfigError(DelegateError):
    exit_code = 2
    kind = "config_error"


class UsageError(DelegateError):
    exit_code = 2
    kind = "usage_error"


class NotFoundError(DelegateError):
    exit_code = 3
    kind = "not_found"


class StateError(DelegateError):
    exit_code = 4
    kind = "state_error"


class ExecutionError(DelegateError):
    exit_code = 5
    kind = "execution_error"


class ResultValidationError(DelegateError):
    exit_code = 5
    kind = "result_validation_error"


class AuthorizationError(DelegateError):
    exit_code = 6
    kind = "authorization_error"


class SecurityError(DelegateError):
    exit_code = 6
    kind = "security_error"


class TimeoutError(DelegateError):
    exit_code = 7
    kind = "timeout"
