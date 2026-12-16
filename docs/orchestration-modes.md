# Orchestration modes

Tasks execute in one of four modes (spec 10.3). Mode is set per task in the
plan; `delegation.default_mode` applies when a task does not specify one.

| Mode | Behavior |
|---|---|
| `single` | Exactly one execution for the task |
| `parallel` | One execution per eligible/authorized agent, run concurrently (bounded by `execution.max_parallel` and per-agent `agents.max_concurrency`) |
| `redundant` | `redundancy_count` (default 2, must be >= 2) executions of the same task; distinct agents are preferred, agent reuse is allowed when insufficient distinct agents are eligible - each execution still gets its own execution ID, worktree, process, and result |
| `auto` | The Skill chooses per task based on risk, fan-out, and available agents; plans are validated the same way regardless of mode |

## Dependency-aware scheduling

Tasks may declare `dependencies` (task IDs that must be `completed` with
verification not failed). The scheduler (`orchestrator._schedule_pass`) starts
only dependency-ready tasks, respects the global and per-agent concurrency
limits, and never allows two modifying executions to share one working
directory (shared-isolation conflicts block the task with
`shared_directory_conflict`).

Multiple instances of the same agent are supported: each execution is an
independent process with its own execution ID, working directory (worktree by
default for modifying tasks), result, and artifacts. Per-agent concurrency is
limited by `agents.max_concurrency.<agent-id>`.

## Redundant execution and adjudication

Redundant mode preserves independence between participating executions
(separate worktrees, processes, and prompts). After all executions of a
redundant task finish, results are compared (`results.compare_results`);
disagreement marks the task `adjudication_required` and emits an
`adjudication_required` event that appears in the Run report's `conflicts`
section.

Adjudication is performed by the Skill (LLM) using evidence, correctness,
reproducibility, requirements coverage, and independent verification results.
The number of agreeing agents is explicitly **not** treated as correctness
(`core/conflict-resolution.md`). Redundant tasks additionally require plan
approval under the `auto` approval policy.

Redundant execution with real CLI concurrency (two opencode executions
modifying the same file in isolated worktrees) is validated in
`tests/test_real_clis.py::TestRealOpenCodeRedundantWorktree`; see
`docs/gap-report.md` for the independence caveat when both instances run the
same agent.
