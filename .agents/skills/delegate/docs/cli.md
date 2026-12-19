# delegate CLI contract

Executable: `.agents/skills/delegate/scripts/delegate` (Python 3, stdlib only).

Global options: `--repo-root <path>` (default: cwd / `DELEGATE_REPO_ROOT`),
`--config <path>` (explicit config file).

## Output contract

- **stdout**: machine-readable JSON only (one object per command).
- **stderr**: human-readable diagnostics, never mixed into stdout.
- Success: exit 0. Errors: JSON object with `error`, `message`, `details` on
  stdout and a diagnostic line on stderr.

## Exit codes

| Code | Meaning | Raised by |
|---|---|---|
| 0 | success | — |
| 2 | usage error | unknown command/flag |
| 3 | validation | invalid config, plan, input, state transition |
| 4 | not found | unknown run/task/execution/artifact/schema |
| 5 | conflict | duplicate execution, dirty tree, active executions |
| 6 | authorization | missing/stale/denied approval, unauthorized agent/runtime |
| 7 | runtime | spawn/start failures |
| 8 | timeout | execution/run timeout |
| 9 | internal | unexpected failure |

## Commands

| Command | Purpose | Notable flags |
|---|---|---|
| `validate-config` | Validate layered configuration; print diagnostics | — |
| `discover-agents` | Capability descriptors; **authorization reported fail-closed** (no `agents.allow` ⇒ nothing authorized, with guidance) | `--all` (include unsupported) |
| `create-run` | Create run + tasks from a plan file; records canonical `plan_hash` and `requested_agents` | `--plan-file` (req), `--request-file`, `--parent-run` |
| `add-task` | Append a task to a live run | `--run-id`, `--task-file` |
| `approve` | Record an operation-specific approval decision | `--run-id`, `--approval-id`, `--decision approved\|denied`, `--decided-by` |
| `authorize-agent` | Record a per-run agent authorization (or `--deny` refusal); scoped to this run only, never mutates user config | `--run-id`, `--agents a,b,c`, `--decided-by`, `--deny`, `--reason` |
| `adjudicate` | Record a persisted evidence-based decision for a redundant task | `--run-id`, `--task-id`, `--winner-execution`, `--rationale`, `--decided-by` |
| `execute` | Schedule, run, and finalize (enforces `limits.max_run_seconds`) | `--max-seconds`, `--poll-interval`, `--no-wait` |
| `status` | Run overview (tasks, executions, results) | `--run-id` |
| `poll` | Single poll pass; finalizes finished executions | `--run-id` |
| `cancel` | Cancel run or one execution, with canonical outcomes | `--run-id`, `--execution-id`, `--reason` |
| `verify-result` | Record independent verification verdict | `--run-id`, `--execution-id`, `--verdict`, `--reviewer`, `--notes` |
| `collect-results` | Results (+ comparison for redundant groups) | `--run-id`, `--task-id` |
| `resume` | Recovery: inspect/resume/restart/cancel/abandon | `--run-id`, `--mode`, `--task-id`, `--reason` |
| `compose-prompt` | Show the composed prompt for a task | `--run-id`, `--task-id` |
| `worktree` | `inspect` \| `list` \| `create` \| `collect-diff` \| `integrate` \| `remove` | `--strategy merge\|cherry-pick\|patch\|manual`, `--patch-file`, `--output`, `--approval-id`, `--force` |
| `artifact` | `list` \| `collect` artifact metadata/content | `--type`, `--source`, `--trust`, `--attach` |
| `report` | Final consolidated run report (spec 17.2 fields) | `--run-id` |
| `cleanup` | Remove run worktrees (safety-checked) | `--run-id`, `--force` |
| `env` | Show the effective child environment allowlist | — |
| `schema <name>` | Print a JSON schema (config, plan, run, task, execution, capability, result, evidence, artifact, approval, event) | — |

## Authorization flow (fail closed)

1. `create-run` records `requested_agents` on the run.
2. `execute` → `begin` refuses with exit 6 until every requested agent is
   authorized: either listed in user-level `agents.allow` or explicitly
   authorized for the run via `authorize-agent` (approval record
   `agent_authorization`, scope `{agents: [...]}`). A recorded refusal also
   blocks.
3. The authorization never mutates user-level configuration.
