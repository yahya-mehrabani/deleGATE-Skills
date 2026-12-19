# Headless runtime

Direct CLI execution of agent adapters as child processes. Fully independent
of Herdr; the default target of `auto`.

## Behavior

- Spawns the adapter command with an allowlisted environment
  (`security.environment_policy`), the task worktree as cwd, and
  `DELEGATE_RUN_ID` / `DELEGATE_EXECUTION_ID` / `DELEGATE_NESTING_DEPTH` set.
- stdout/stderr are captured to files under
  `runs/<run-id>/executions/io/<exec-id>.{stdout,stderr}` (middle-truncated at
  `limits.max_output_bytes`).
- The prompt is passed via `--prompt-file` argument or stdin when the adapter
  declares `stdin_prompt` (argv ends with `-`).
- `poll` observes the true exit code for processes started by the current
  orchestrator process (Popen handle). Cross-process polls (separate CLI
  invocation) cannot observe exit codes; they classify from parsed output and
  the recorded process identity (pid + start time + cmdline) to detect PID
  reuse.
- Timeouts: `execution.timeout_seconds` (default 1800) → status `timed_out`.
- Cancellation: SIGTERM, escalating to SIGKILL after
  `execution.termination_grace_seconds` (default 10), only after the process
  identity still matches (refuses to signal a reused PID).

## Capabilities

`background_execution: true`, `cancellation: supported`,
`status_inspection: supported`, `blocked_state_detection: unsupported`.
