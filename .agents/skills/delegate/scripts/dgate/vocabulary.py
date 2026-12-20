"""Shared canonical vocabularies.

These are the delegate-canonical terms that adapters map to provider-specific
values. Keeping them in one place lets config validation, adapters, and the
scheduler agree without circular imports.
"""

# Canonical reasoning-effort vocabulary (spec 8.5).
EFFORTS = ["minimal", "low", "medium", "high", "extra_high"]

# Canonical agent IDs known to this installation. Discovery of an installed
# CLI that is not listed here reports it as `unsupported`, not eligible.
KNOWN_AGENT_IDS = ["claude", "codex", "opencode", "gemini", "antigravity", "mock"]

# Canonical runtime IDs (spec 6.1).
RUNTIMES = ["auto", "headless", "herdr"]

# Canonical execution statuses (spec 11.5).
EXECUTION_STATES = [
    "created", "starting", "submitted", "running", "blocked",
    "completed", "failed", "timed_out", "cancelled", "unknown",
]

# Canonical task states (spec 11.5).
TASK_STATES = [
    "pending", "ready", "running", "blocked", "completed", "failed", "cancelled",
]

# Canonical run states.
RUN_STATES = [
    "created", "planned", "awaiting_approval", "running", "completed",
    "failed", "cancelled", "abandoned",
]

TERMINAL_EXECUTION_STATES = {"completed", "failed", "timed_out", "cancelled"}
TERMINAL_TASK_STATES = {"completed", "failed", "cancelled"}
TERMINAL_RUN_STATES = {"completed", "failed", "cancelled", "abandoned"}

# Failure classifications (spec 16.4).
FAILURE_CLASSES = [
    "startup_failure", "authentication_failure", "permission_denied",
    "timeout", "process_crash", "invalid_configuration", "dependency_failure",
    "result_validation_failure", "integration_conflict", "runtime_unavailable",
    "cancelled", "unknown",
]

# Artifact types (spec 12.4).
ARTIFACT_TYPES = [
    "diff", "patch", "source_file", "test_report", "build_report", "log",
    "research_report", "review_report", "documentation", "screenshot",
    "prompt", "result", "plan", "transcript", "media", "other",
]

# Cancellation outcome vocabulary (spec 16.2).
CANCELLATION_OUTCOMES = [
    "requested", "accepted", "termination_initiated", "terminated", "unknown",
]

# Canonical task profiles (spec 9.2).
KNOWN_PROFILE_IDS = [
    "implementation", "code_review", "bug_investigation", "bug_fix",
    "architecture", "refactoring", "testing", "documentation", "research",
    "security_review", "performance_analysis",
]

# Canonical roles (spec 9.3).
KNOWN_ROLE_IDS = [
    "architect", "implementer", "reviewer", "tester", "researcher",
    "debugger", "security-auditor", "technical-writer",
]

# Verification verdicts (spec 12.2).
VERIFICATION_VERDICTS = ["passed", "failed", "adjudication_required", "waived", "not_required"]

# Approval operations (spec 10.7): approval is per-operation, never blanket.
APPROVAL_OPERATIONS = [
    "plan_execution", "agent_authorization", "repository_trust",
    "worktree_integration", "destructive_operation", "herdr_session_control",
    "nested_delegation",
]

RESULT_SCHEMA_VERSION = "1.0"
PLAN_SCHEMA_VERSION = "1.0"
CONFIG_VERSION = 1
