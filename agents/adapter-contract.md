# Agent adapter contract

An adapter encapsulates everything provider-specific. Roles, profiles and orchestration never mention CLI flags. Bundled adapters are data files in `agents/adapters/<id>.json`, loaded by `scripts/delegate`. Users can add or override adapters in `~/.config/delegate/adapters/` (user level, trusted) or via `DELEGATE_ADAPTER_DIRS`. Repository-level adapters are never loaded: an adapter defines a command to run, so a repo shipping one would be arbitrary code execution.

## Required fields
- Identity: `id`, `display_name`, `executable`, `adapter_version`
- Discovery: `version_args` (to detect CLI version), optional `auth_check_args`
- `capabilities`: `headless, structured_output, model_selection, effort_selection, cancellation, permission_config, session_continuation`, each `true | false | "unknown"`; plus `limitations[]`
- `headless`: `argv` (base command), `prompt_via` (`stdin` or `arg` with `{prompt}` placeholder in argv), `model_args` (e.g. `["--model","{model}"]`), `effort_args` (null if unsupported), `permission_args.read_only` / `permission_args.write`
- `effort_mapping`: canonical -> CLI value. Missing key = unsupported
- `env_allow`: extra environment variables this CLI needs (credential names, only if required)
- `verified`: whether flags were checked against the installed CLI

## Rules
- A capability that can't be established is `"unknown"`, never assumed true.
- Check against the installed CLI (`<exe> --help`) before first use; CLIs change flags between versions. The bundled adapters ship with `verified: false` for exactly this reason: they are starting points built from documented usage, not guarantees.
- Never add permission-bypass options to default argument sets.
- Adapters map errors to the failure categories in `core/orchestration.md`; unknown errors stay "process crash" with logs preserved.

## Adding an agent
Copy an existing adapter JSON, fill the fields, run `delegate discover-agents` to confirm it loads and its version probe works, then run a tiny read-only task before trusting it.
