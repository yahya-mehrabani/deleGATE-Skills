"""Typed errors and stable exit codes for the Delegate CLI."""
from __future__ import annotations

class DelegateError(Exception):
    exit_code = 1

class UsageError(DelegateError):
    exit_code = 2

class ConfigurationError(DelegateError):
    exit_code = 3

class AuthorizationError(DelegateError):
    exit_code = 4

class RuntimeUnavailable(DelegateError):
    exit_code = 5

class AdapterError(DelegateError):
    exit_code = 6

class StateError(DelegateError):
    exit_code = 7

class TransitionError(StateError):
    pass

class DuplicateExecution(StateError):
    pass

class ApprovalRequired(DelegateError):
    exit_code = 8

class SecurityError(DelegateError):
    exit_code = 9

class VerificationError(DelegateError):
    exit_code = 10

class IntegrationConflict(DelegateError):
    exit_code = 11
