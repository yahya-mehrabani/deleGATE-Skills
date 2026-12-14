# Headless Runtime

Direct subprocess execution of agent CLIs. Fully independent of Herdr.

## Behavior

- Children start in their own process group (`start_new_session`) so timeout
  and cancellation terminate the whole tree, not just the parent CLI.
- stdout/stderr stream to `runs/<run>/artifacts/<task>/<exec>/{stdout,stderr}.log`.
- Environment: allowlist-based (`security.environment_policy`); explicit
  overrides only via config, never copied wholesale.
- Timeout: configurable per run (`execution.timeout_seconds`), per task
  (`timeout_seconds`), or per verification command. Enforcement: SIGTERM →
  grace period (`termination_grace_seconds`) → SIGKILL; available output and
  artifacts are preserved; final state recorded (`timed_out`).
- Prompt delivery: argv (single argument) via the adapter's `build_command`.

## Semantics you must respect

- A successful process start does NOT prove the agent accepted the task.
- Exit code 0 does NOT prove task correctness — parse + verification decide.
- Cancellation distinguishes requested/accepted/initiated/terminated/unknown.

## Recovery

Process identity = pid + /proc start-time + cmdline hint + cwd (Linux). On
reconciliation, a dead process without a recorded result is `ambiguous →
blocked`, never auto-retried. On hosts without /proc, identity checks
degrade gracefully and are documented as less strict.
