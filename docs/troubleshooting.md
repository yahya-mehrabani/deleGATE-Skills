# Troubleshooting

## `validate-config` fails (exit 3)
Read the diagnostics JSON on stderr. Common causes: invalid enum values
(`runtime`, `isolation`, `default_mode`), model/effort combinations outside
`agents.config.<agent>.models`, conflicting fixed-vs-profile model settings,
invalid concurrency values.

## "requires plan approval" (exit 6)
The plan tripped the auto policy (high risk, redundant mode, >3 tasks, shared
writes). Review the plan with the user, then
`scripts/delegate approve --run-id R --approval-id A --decision approved`.

## "no eligible agent"
Either nothing is installed (check `scripts/delegate discover-agents`) or the
allowlist excludes everything eligible. Installation ≠ authorization: the
agent must be both installed and allowed.

## "cannot share the working directory" / task blocked with
`shared_directory_conflict`
Two repo-modifying tasks were forced into `shared` isolation. Use worktree
isolation (default) or serialize the tasks.

## Execution hangs / timeout (exit 8)
Check `status` and the captured output:
`runs/<run-id>/executions/io/<execution-id>.*`. Timeouts mark the execution
`timed_out` and preserve partial output. Increase
`execution.timeout_seconds` only with cause.

## Interrupted orchestrator
`scripts/delegate resume --mode inspect` — never retry blind. Ambiguous
executions require manual resolution; `restart` refuses while executions are
active or ambiguous.

## Worktree integration refuses
Either the main tree is dirty (commit or stash your work) or a task's target
files changed since the baseline (user modifications are protected). Re-run
the task against the updated baseline rather than forcing.

## Herdr refuses to start
One of: `runtimes.herdr.authorized` not set; `HERDR_ENV` not `1` for
current-session control; missing user-configured start templates. delegate
never invents pane IDs or runs bare `herdr`.

## Secret-shaped warnings on artifacts
The artifact scanner matched a credential pattern. Investigate the content;
never disable the scanner.
