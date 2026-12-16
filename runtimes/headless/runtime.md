# Headless Runtime

Direct CLI subprocess execution implemented by `scripts/delegate_lib/runtimes/headless.py`. Fully functional independently of Herdr.

## Mechanics
- Constructs argv deterministically from the adapter descriptor (`model_args`, `effort_args`, `permission_args`).
- Spawns detached process group (`start_new_session=True`) inside the execution's worktree (or repo root for read-only tasks) with allowlist-only environment variables (`DELEGATE_RUN_ID`, `DELEGATE_EXECUTION_ID`, `DELEGATE_DEPTH`, `DELEGATE_ANCESTOR_RUNS`).
- Delivers prompts via `stdin`, `arg`, or `file_arg` (`{prompt_file}`) per adapter.
- Records `pid`, `pgid`, and OS `start_time` (`proc_start_time`), verifying identity before any signal (`SIGTERM` -> `kill_grace_seconds` -> `SIGKILL`).
- Captures stdout+stderr into `artifacts/<exec_id>/execution.raw.log` and wrapper exit code into `exit_code`.

## Limitations
- Headless agents cannot answer interactive prompts; misconfigured permission flags stall until timeout.
- Process identity does not survive OS reboots; post-reboot active executions reconcile as `orphaned`.
- Process start != prompt acceptance, and exit code `0` != verified correctness.
