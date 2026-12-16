# Command-line interface

Invoke the executable relative to the project root:

```bash
python3 .agents/skills/delegate/scripts/delegate --root /path/to/repository <command>
```

The `scripts/delegate` launcher emits one JSON response on stdout. Errors are returned as JSON and echoed to stderr. Exit codes: `0` success, `2` argument usage, `3` configuration, `4` authorization, `5` runtime unavailable, `6` adapter, `7` state/transition, `8` approval required, `9` security, `10` verification, `11` integration conflict, `130` interrupt. Unexpected errors use `1` and should be treated as implementation defects.

## Commands

| Command | Purpose |
|---|---|
| `validate-config` | Load built-in, user, and repository configuration and report warnings |
| `discover-agents [--agents ID] [--trust-repository]` | Discover adapters/capabilities separately from authorization |
| `runtime-info [--runtime auto\|headless\|herdr]` | Report runtime availability and authorization |
| `create-run --request TEXT [--mode MODE] [--runtime RUNTIME]` | Create durable Run; `--runtime herdr` is explicit opt-in |
| `add-task --run-id ID --task-file FILE` | Add a structured JSON/YAML Task |
| `plan --run-id ID [--trust-repository]` | Validate DAG and create plan preview |
| `authorize-agent --run-id ID --agent ID --reason TEXT` | Authorize an agent for this Run only |
| `approve --run-id ID --operation KEY --decision approved\|denied` | Record operation-specific approval |
| `execute --run-id ID [--trust-repository]` | Execute eligible Tasks from the stored plan |
| `status --run-id ID` | Read Run, Task, and Execution state |
| `inspect --run-id ID [--reconcile]` | Inspect, optionally reconcile process identity |
| `resume --run-id ID [--execute]` | Reconcile; optionally continue pending Tasks |
| `restart-task --run-id ID --task-id ID --reason TEXT` | Explicitly authorize a new attempt after inspection |
| `cancel --run-id ID [--execution-id ID]` | Request cancellation and preserve outcome uncertainty |
| `abandon --run-id ID --reason TEXT` | Mark abandoned after checking active/ambiguous state; retain artifacts |
| `verify-result --run-id ID --task-id ID --execution-id ID` | Run independent configured verifier commands |
| `adjudicate --run-id ID --task-id ID --decision DECISION --reason TEXT [--execution-id ID]` | Persist evidence-based accept/reject/inconclusive decision; accepting redundant Tasks requires the exact Execution ID |
| `accept-task --run-id ID --task-id ID --reason TEXT [--execution-id ID]` | Persist explicit human acceptance; redundant Tasks require the exact Execution ID |
| `report --run-id ID` | Generate consolidated Run report |
| `worktree-inspect` | Inspect Git root, branch, baseline and dirty state |
| `worktree-diff --run-id ID --execution-id ID` | Collect diff and untracked-file inventory |
| `worktree-integrate --run-id ID --task-id ID --execution-id ID --strategy merge\|cherry-pick\|patch` | Approval-gated integration after acceptance and verification/adjudication |
| `worktree-cleanup --run-id ID --execution-id ID` | Approval-gated cleanup of clean, safely integrated worktree |

Use the exact operation key in approval records. An approval does not authorize another Task or operation. The CLI's `--parent-run-id` option is retained for forward-compatible argument parsing but child Run creation is currently rejected because nested-delegation budgets and cancellation propagation are not implemented.

## Process exit and ambiguity

A process start does not prove that prompt submission succeeded. An input-write failure may be recorded as `unknown`; inspect/reconcile before retry. Timeouts and cancellation requests preserve partial output and report the last observed process state. A retry always gets a new Execution ID.
