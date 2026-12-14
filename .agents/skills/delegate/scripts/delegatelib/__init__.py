"""Delegate deterministic execution layer.

Local, dependency-light implementation of the Delegate architecture (spec v2.0):
state management, scheduling, agent adapters, runtimes, worktrees, artifacts,
results and verification. The orchestration *reasoning* lives in SKILL.md and
core/*.md; everything deterministic lives here.
"""

__version__ = "1.0.0"
SPEC_VERSION = "2.0"
RESULT_SCHEMA_VERSION = "1.0"
STATE_SCHEMA_VERSION = "1.0"
