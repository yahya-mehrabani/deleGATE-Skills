# Advanced Configuration

All under the same file; defaults shown.

```yaml
execution:
  per_agent_concurrency: {}     # agent-id -> max concurrent executions
  termination_grace_seconds: 10 # SIGTERM -> SIGKILL window

resources:
  run_timeout_seconds: 0        # run-level budget; 0 = unlimited
  max_output_bytes: 1048576     # persisted output cap (explicit truncation)
  max_summary_chars: 4000
  max_artifact_bytes: 10485760
  max_context_transfer_chars: 12000

nesting:                        # nested delegation: disabled by default
  enabled: false
  max_depth: 2
  max_descendant_concurrency: 2
  max_active_nested_runs: 3

runtimes:
  herdr:
    enabled: false              # explicit opt-in (user-level file only)
    control_current_session: false   # additionally requires HERDR_ENV=1
    command_templates: {}       # create_pane/submit_prompt/read_output;
                                # validated against `herdr --help` before use
```

Notes:
- Raw CLI arguments per execution are passed through adapters only
  (`extra_args` is reserved; not exposed as config on purpose — provider
  specifics belong in audited adapter code, not config).
- Retry policy is deliberately NOT automatic: retries are explicit
  (`restart`) after failure classification and state inspection.
- Cost budgets are accepted as a future extension point; actual cost is
  reported only when provider usage data exists (it never is invented).
