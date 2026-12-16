# Agent Adapter Contract

Adapters encapsulate all provider- and CLI-specific details behind JSON descriptors (`agents/adapters/<id>.json`) and `scripts/delegate_lib/adapters.py`. Roles, profiles, workflows, and orchestration never hardcode CLI flags.

## Discovery & Trust Boundaries
- Loaded from: `SKILL_DIR/agents/adapters/`, `~/.config/delegate/adapters/`, and `DELEGATE_ADAPTER_DIRS`.
- **Never loaded from the target repository** because adapters define executable commands.

## Required Fields (`schemas/capability.schema.json`)
- **Identity:** `schema_version`, `id`, `display_name`, `adapter_version`, `executable`, `herdr_kind`, `supported_runtimes`, `verified`, `verified_against_version`.
- **Discovery & Auth:** `version_args`, `version_regex`, `auth_check` (`args`, `parser`).
- **Capabilities (`true | false | "unknown"`):** `headless`, `herdr`, `structured_output`, `model_selection`, `effort_selection`, `cancellation`, `permission_config`, `session_continuation`, `sandbox`.
- **Version Constraints:** `version_constraints` downgrades version-gated capabilities to `false` (or `"unknown"` if unparseable) rather than assuming support.
- **Headless Invocation:** `argv`, `prompt_via` (`stdin` | `arg` | `file_arg`), `model_args`, `effort_args`, `permission_args` (`read_only` | `write`), `output_parser`.
- **Effort & Env:** `effort_mapping` (canonical `low|medium|high|extra_high` -> CLI token; missing = unsupported and refused), `env_allow`, `limitations`.

## Rules
- Never guess or silently substitute unsupported effort levels or models.
- Never include permission-bypass flags (`--yolo`, `--dangerously-skip-permissions`) in default adapter definitions.
- Mark unverified or unobservable capabilities explicitly as `"unknown"`.
