# Model and effort selection

Canonical effort vocabulary: `minimal`, `low`, `medium`, `high`, `extra_high`.

## Precedence (highest wins)

1. Task-level `requested_model` / `requested_effort` in the plan.
2. `agents.config.<agent>.task_profiles.<profile>.model` / `.effort`.
3. `agents.config.<agent>.model` / `.effort` (fixed for the agent).
4. Adapter default (unset — the agent CLI's own default).

## Capability awareness

- An adapter declares `known_models` only when it can actually verify them
  (from CLI help/config or documented behavior). Otherwise the set is empty
  and configured models are passed through but marked `unverified`.
- Effort mapping is explicit per adapter (e.g. codex: `extra_high → xhigh`).
  A requested effort with no mapping is a validation error, never a silent
  downgrade.
- Capabilities that cannot be verified against the installed CLI are reported
  as `unknown`. `unknown` never means "supported".
- When `agents.config.<agent>.models` lists `{name, efforts[]}` entries,
  requested combinations outside the list are rejected.

## Effective vs requested

Executions record `requested_model`/`requested_effort` and results record
`effective_model`/`effective_effort` when the agent reports them. Selection
rationale is stored on the execution (`selection_reason`).
