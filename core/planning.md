# Planning & Execution Modes

## Task Decomposition
Split work along clean boundaries: separate files/modules, implementation vs testing vs independent review, or competing investigative hypotheses.
Every task requires: `task_id`, `objective`, observable `acceptance` criteria, `profile`, `role`, `depends`, `isolation` (`worktree` | `shared`), `access` (`write` | `read_only`), expected artifacts, and verification strategy.
- Write tasks default to `worktree` isolation; concurrent shared-directory writes are refused.
- Independent verification must be a separate task or orchestrator/tester check — never accept self-graded implementation claims alone.

## Execution Modes
- **single:** One focused task, one execution.
- **parallel:** Independent ready tasks executed concurrently up to `execution.max_parallel` and `per_agent_max`.
- **redundant (`--mode redundant`):** Multiple independent executions on the same task (distinct `execution_id`s, distinct worktrees for writes, no shared interim conclusions). Reserved for high-risk designs, security audits, or contentious bugs.
- **auto:** Select `single`, `parallel`, or `redundant` based on task independence, risk, and configured budgets.

## Plan Preview & Risk Classification
Run `delegate plan --run <run_id>` before dispatching multi-agent or risky work:
- **low:** Single read-only task.
- **medium:** Write tasks in isolated worktrees with fan-out <= `max_auto_fanout` (default 3).
- **high:** Fan-out > `max_auto_fanout`, redundant execution, shared-write tasks, permission/trust elevation, or branch integration.
Present the plan table (`Task | Role/Profile | Agent/Model/Effort | Depends | Isolation | Verification`), runtime, max concurrency, risk level, approval reasons, and estimated limits (explicitly labeled as estimates). Approval is scoped to that exact operation.
