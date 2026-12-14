# Delegate CLI Reference

All commands: JSON on stdout, diagnostics on stderr. Global flags:
`--repo-root PATH` (default: git discovery from cwd), `--config PATH`.

Exit codes: `0` ok · `1` failure · `2` usage/config · `3` not found ·
`4` state conflict · `5` execution/verification failure · `6`
authorization/security · `7` timeout.

| Command | Purpose | Key flags |
|---|---|---|
| `validate-config` | merge + validate config, print effective values | |
| `discover-agents` | installed ∩ authorized agent inventory | |
| `agent-capability` | one agent's capability descriptor | `--agent ID` |
| `list-definitions` | roles/profiles incl. user overrides + provenance | |
| `create-run` | persistent run | `--request/--request-file`, `--mode`, `--runtime`, `--parent-run`, `--plan-file` |
| `add-task` | add one task | `--run --title --description`, `--profile --role --agent --depends --isolation --modifies-repo --verification-cmd NAME=CMD --redundancy N --model --effort --timeout-seconds --criteria --expected-artifact` |
| `plan` | plan preview + plan hash (approval binding) | `--run` |
| `approve` | record approval for ONE operation | `--run --operation`, `--plan-hash --approver --note --deny` |
| `execute` | scheduling + execution loop | `--run`, `--mode`, `--max-parallel` |
| `status` / `inspect` | state summary / full detail | `--run` |
| `resume` | reconcile interrupted run | `--run` |
| `restart` | new attempt, NEW execution id | `--run --task [--agent] [--execute]` |
| `cancel` | staged cancellation | `--run [--task --execution --reason]` |
| `abandon` | mark abandoned; artifacts preserved | `--run` |
| `collect-results` | validated result records | `--run` |
| `verify` | independent verification commands | `--run --task` |
| `adjudicate` | compare redundant results / record decision | `--run --task [--winner EXEC --rationale]` |
| `integrate` | merge/cherry-pick/patch/manual | `--run --task --strategy [--force]` |
| `cleanup` | worktree status/cleanup (approval-gated) | `--run --action status|cleanup [--force --approved]` |
| `worktree` | collect diff for a task's worktree | `--run --task` |
| `report` | final report (json/markdown) | `--run [--format --out]` |
| `events` | audit trail | `--run [--type --task --execution]` |
| `artifacts` | artifact metadata | `--run [--task]` |
| `version` | skill version | |

## State layout

```
<repo>/.agents/delegate/state/runs/<run-id>/
  manifest.json  state.json  events.jsonl  plan.json
  tasks/<task-id>.json          executions/<execution-id>.json
  executions/<execution-id>.prompt.md
  approvals/<approval-id>.json  artifacts/<task>/<exec>/...
  worktrees/<task>/             (git worktree on branch delegate/<run>/<task>)
```

`.agents/delegate/state/` is appended to `.gitignore` automatically; state and
artifacts are never committed.
