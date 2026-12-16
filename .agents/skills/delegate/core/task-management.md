# Task management

Tasks are persisted at `.agents/delegate/state/runs/<run-id>/tasks/<task-id>.json`.

## Task fields

| Field | Meaning |
|---|---|
| `task_id` | Stable ID from the plan (`T1`, ...) |
| `run_id` | Owning run |
| `description` / `objective` | What the agent must do |
| `acceptance_criteria` | Checkable conditions for done |
| `profile` | Task profile name (drives prompt + isolation defaults) |
| `roles` | One or more roles composed into the prompt |
| `dependencies` | Task IDs that must complete first |
| `eligible_agents` | Restriction of the authorized set (empty = all) |
| `mode` | `single`, `parallel`, `auto`, `redundant` |
| `redundancy_count` | Executions for redundant mode |
| `isolation` | `worktree` (default for modifying profiles) or `shared` |
| `verification` | Verification requirements |
| `status` | `pending → ready → running → completed/failed/blocked/cancelled` |
| `execution_ids` | All attempts (each attempt = new execution ID) |
| `verification_status` | `not_verified`, `pending`, `passed`, `failed`, `adjudication_required`, `waived`, `not_required` |
| `failure_class` | Classification of the last failure |
| `adjudication` | Persisted adjudication decision (winner, rationale, decided_by/at, compared evidence) |
| `redundancy_comparison` | Evidence comparison persisted when redundant executions disagree |

## Profiles that modify the repository

`implementation`, `bug_fix`, `refactoring`, `documentation`, `testing` are
treated as repo-modifying: they get a worktree under `execution.isolation:
worktree` (default) and require exclusive access when forced into `shared`
isolation (concurrent writers are refused; the second task is blocked with
`shared_directory_conflict`). Read-only profiles (research, review,
investigation, analysis) may share a working directory. A plan task may set
`modifies_repo: true|false` explicitly to override profile-based inference.

## Adding tasks at runtime

`add-task --run-id <id> --task-file task.json` appends a task to a live run
(state machine still enforced). Dependencies on already-completed tasks are
satisfied immediately. Adding tasks to a run whose plan was already approved
changes the effective task graph: re-run `plan` and re-approve, or the next
execution gate rejects the stale approval (plan-hash binding).
