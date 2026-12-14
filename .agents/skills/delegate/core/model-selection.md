# Model and reasoning-effort selection

## Configuration modes

- **Fixed** — `agents.config.<agent>.model` + `.effort`: one permitted pair.
- **Flexible** — `agents.config.<agent>.models`: a list of
  `{name, efforts: [...]}` entries. This is an ALLOWLIST: a combination not
  listed is not permitted, and the config validator rejects unknown models,
  unknown efforts, and profile overrides pointing outside the allowlist.

## Selection precedence

1. Explicit user instruction for this task (if authorized + supported).
2. Agent task-profile override (`agents.config.<agent>.task_profiles.<profile>`).
3. Your intelligent selection from allowed combinations — consider task
   complexity, role, quality bar, expected reasoning depth, latency, cost.
4. Agent default — only when nothing else is specified.

Record the reason in the plan/execution (`selection_reason` is stored per
execution; report requested vs. effective values).

## Canonical effort vocabulary

`minimal | low | medium | high | extra_high` — adapters map to CLI-specific
values (e.g. codex `extra_high → xhigh`). Rules enforced by the code:

- A requested effort that the adapter cannot apply is an **error**, never a
  silent substitution or a silent drop (spec §8.5).
- Per-model effort constraints: an effort valid for one model is not
  automatically valid for another model of the same agent.
- Where the CLI exposes no effort argument (e.g. claude today), the adapter
  reports effort unsupported; selecting an effort for that agent fails at
  validation with an explicit message.

## Effective vs. requested

The execution records `requested_model/effort` and, when the runtime output
provides evidence, `effective_model/effort`. If the mechanism cannot prove
which model actually ran, effective stays `None` — report that honestly
instead of claiming the request was applied.

## Unknown capability policy

`agent-capability --agent <id>` returns the descriptor; `unknown` means we
could not establish it. Unknown is treated as unsupported for anything
safety-relevant (permission escalation, credential handling) and as
"verify-then-use" for the rest. Do not pass raw CLI flags you have not
verified against the installed CLI; adapters exist precisely so provider
specifics stay in one auditable place.
