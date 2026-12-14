# Agent Adapter Contract

An adapter encapsulates ALL provider-specific behavior. The runtime and
scheduler never contain provider logic. Contract (spec §7.4):

## Identity
- canonical `id` (config keys use this), `display_name`, `adapter_version`.
- `executable_names` for PATH discovery.

## Discovery
- `resolve_executable()` → path or None.
- `probe()` → installed, executable, version (via `--version` only — safe
  flags), probe errors. Cached per instance.

## Capabilities (version-aware descriptor)
`execution.{headless, structured_output, cancellation, prompt_mode}`,
`models.{selection, discovery}`, `effort.{supported, canonical_map}`,
`auth.{check, status}`, `limitations[]`. Anything not establishable stays
`unknown` — never assumed. See `schemas/capability.schema.json`.

## Execution
- `build_command(prompt, model, effort, extra_args)` → `(argv, prompt_mode)`.
  Only documented, non-interactive flags. No sandbox/permission bypass flags.
- `parse_output(stdout, stderr, exit_code)` → `{status, summary, structured,
  ...}` — defensive parsing; falls back to exit-code semantics + text tail.
- `classify_error(exit_code, stderr, stdout=None)` → failure class
  (`startup_failure | authentication_failure | permission_denied |
  process_crash | process_error | task_failed | ...`). `stdout` (added
  2026-12-14) lets adapters classify errors that CLIs report inside
  structured stdout — e.g. Claude Code emits
  `{type: result, is_error: true, result: "Not logged in · Please run /login"}`
  on stdout with exit code 1, verified live against claude 2.1.346.

## Model mapping
- `effort_cli_value(canonical)` maps canonical efforts to CLI values; missing
  mapping → explicit refusal (never silent substitution).

## Registration
Add a module under `scripts/delegatelib/adapters/<id>.py` defining
`AdapterClass`, then register it in `adapters/__init__.py`. Capability-first:
build the descriptor conservatively, then prove capabilities before flipping
them on. Pair each adapter with `agents/adapters/<id>.md` documenting the CLI
interface it relies on and its limitations.

## Initial adapters
`claude`, `codex`, `opencode`, `gemini`, `agy` (Antigravity, capability
unknown — execution refuses explicitly), `mock` (test double, explicit
authorization required).
