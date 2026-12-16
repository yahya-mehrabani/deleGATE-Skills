# Orchestration (run driver)

`delegate run RUN [--redundant N]`:

1. **Approval gate** — `dlg_plan_gate`; high-risk runs without a recorded
   approval exit 9 `plan_approval_required` with a reviewable message.
2. **Runtime selection** — strict; unavailable runtime exits 1 (never falls
   back).
3. **Agent selection** — once per run, from eligible agents (allowlist order
   when present). Selection failures are re-raised at top level (command
   substitution on this host contains `exit`, so error JSON and codes are
   explicitly re-raised after capture).
4. **Schedule loop** — repeatedly ask the scheduler for one ready task
   (dependency-aware, `max_parallel`-aware, 200-iteration safety cap),
   create a NEW execution per attempt, execute headless, classify outcome.
5. **Redundancy** — with `--redundant N`, the task executes N times
   sequentially (each attempt gets a new Execution ID; duplicate prevention
   forbids two ACTIVE executions of one task). Attempts run in
   `-r<i>`-suffixed worktrees when isolation is `worktree`.
6. **Outcome mapping** — single execution: completed -> task completed;
   failed/timed_out -> task failed + dependents blocked.
7. **Adjudication** — redundant runs are adjudicated by
   `dlg_adjudicate`: agreement -> `accepted` with
   `requires_human_review: true` (self-reported evidence is never proof);
   disagreement -> `disagreement`, task `blocked`, `majority_vote_used:
   false`. Majority voting is NEVER used.
8. **Finalize** — run status `completed` when no task is failed/blocked;
   otherwise `completed_with_failures` / `failed` per state machine.

## Worktree isolation

Tasks with `isolation: worktree` get a dedicated worktree when `git` is
available. Without git, `run` fails explicitly `git_unavailable` (exit 1) —
it never silently downgrades to shared isolation. `cleanup RUN` removes
worktrees (state preserved); dirty worktrees require `--force`.

## Concurrency

`execution.max_parallel` bounds concurrent executions. On the verification
host background execution is not truly asynchronous (`&` is synchronous),
so the driver effectively serializes; the config field is honored where the
host allows real background processes.
