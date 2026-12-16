# Advanced configuration

| Key | Default | Meaning |
|---|---|---|
| `execution.grace_seconds` | 10 | SIGTERM to SIGKILL |
| `execution.run_budget_seconds` | none | Stop starting tasks after this |
| `execution.cost_budget_usd` | none | Same, using reported cost only; agents that report none are not counted |
| `delegation.fan_out_threshold` | 3 | Wider plans need approval |
| `delegation.default_mode` | auto | auto, single, parallel |
| `delegation.require_confirmation_for_destructive_actions` | true | Gate discarding work |
| `delegation.nested.enabled` / `max_depth` / `max_executions` | false / 1 / 8 | Agents delegating further |
| `security.env_pass` | [] | Extra variables agents receive |
| `security.repository_instructions` | require_trust | or ignore |
| `security.allow_full_permission` | false | Permits `permission: full`, still gated per run |
| `agents.config.<id>.executable` / `extra_args` / `env_pass` | | User level only |
| `agents.config.<id>.max_parallel` / `timeout_seconds` | | Per-agent limits |
| `limits.output_bytes` / `artifact_bytes` | 5 MB / 20 MB | Log and artifact caps |
| `limits.summary_chars` / `context_transfer_chars` | 4000 / 12000 | Passed to dependent tasks |
| `verification.allow_commands` | [] | Commands that need no approval (user level only) |
| `verification.timeout_seconds` | 900 | Per command |

`security.untrusted_agent_output` is always true. Environment: `DELEGATE_HOME` (default `~/.agents/delegate`, holds trust, worktrees, user roles), `DELEGATE_STATE_ROOT` (moves run state).
