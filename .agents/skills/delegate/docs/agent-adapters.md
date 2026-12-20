# Agent adapters

Contract, rules, and per-agent command shapes live in the skill:
`agents/adapter-contract.md` and `agents/adapters/<agent>.md`.

Summary of implemented adapters:

| Agent | Executable | Command shape | Effort | Status |
|---|---|---|---|---|
| `claude` | `claude` | `--print --output-format json [--model M] <prompt-file>` | unsupported (rejected) | unverified against installed CLI |
| `codex` | `codex` | `exec --json --skip-git-repo-check [-m M] [-c model_reasoning_effort="E"] -` | canonical→codex mapping | unverified against installed CLI |
| `opencode` | `opencode` | `run --format json [-m M]` (prompt via stdin) | unsupported (rejected; `--variant` failed server-side) | **verified against opencode 1.19.6** (discovery, parsing, E2E, worktree, redundant) |
| `gemini` | `gemini` | `--output-format json [-m M] <prompt-file>` | unsupported (rejected) | unverified against installed CLI |
| `antigravity` | — | refuses to build commands | — | discovery-only by design |
| `mock` | `mock_agent.py` | test fixture (`DELEGATE_ENABLE_MOCK=1`) | full | test-only, never an integration |

`discover-agents` reports authorization **fail-closed**: without
`agents.allow`, every real agent is listed as installed-but-unauthorized with
actionable guidance (per-run `authorize-agent` or a user-level allowlist).

## Adding an adapter

1. Subclass `BaseAdapter` in `dgate/adapters/<agent>.py`.
2. Implement `discover`, `capabilities`, `known_models`, `effort_mapping`,
   `validate_request`, `build_command`, `parse_output`, `classify_error`,
   `limitations`.
3. Register the ID in `dgate/vocabulary.py` (`KNOWN_AGENT_IDS`) and the
   adapters registry.
4. Add unit tests (command construction, parsing, classification, refusal
   paths). No orchestrator or runtime changes are required.

Honesty rules: capabilities unverifiable against the installed CLI remain
`unknown`; effort/model requests without verified mappings are validation
errors; an unobserved exit code (`None`, as delivered by the Herdr pane
runtime) is treated as unknown, never as failure; limitations are explicit
strings surfaced in discovery output.
