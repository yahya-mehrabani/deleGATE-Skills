# Result evaluation and verification

## Result contract (schema_version 1.0)

Required fields: `schema_version`, `run_id`, `task_id`, `execution_id`,
`agent`, `runtime`, `role`, `profile`, `status` (`completed|failed|blocked|
unknown`), `summary`, `artifacts`, `evidence`, `requires_human_review`.
Additional fields: `findings`, `output_stats`, `effective_model`,
`effective_effort`, `exit_code`, `errors`, `created_at`.

Invalid or incomplete results are rejected, never silently accepted.

## Verification independence

An agent's claim of completion is not proof. Verification options, in order of
strength:

1. Deterministic checks run by the orchestrator (tests, builds, linters) —
   evidence source `external_tool` / `orchestrator`.
2. An independent agent executing a verification profile (e.g. `tester`) —
   source `independent_tester`.
3. Reviewer-agent review — source `reviewer`.
4. User review — source `user`.

`verification.require_independent` defaults to true; profiles
`implementation`, `bug_fix`, `refactoring` are verified by default.

Record verification (writes `<execution>.verification.json`, updates the task,
and appends an event):

```bash
scripts/delegate verify-result --run-id R --execution-id E \
  --verdict passed --reviewer independent_tester --notes "pytest green"
```

A `failed` verification blocks dependents of the task.

## Comparison and adjudication

For redundant groups, `compare_results` flags `disagreement` when summaries or
statuses differ, and always notes that agreement is "not proof of
correctness". Adjudication (Skill-owned) considers: verification outcomes,
evidence attached to each result, reproducibility (can the winning approach be
re-run?), requirement fit, and conflicts. Outcome: select one result, request
more verification, or escalate to the user. Escalated results keep
`requires_human_review: true`.
