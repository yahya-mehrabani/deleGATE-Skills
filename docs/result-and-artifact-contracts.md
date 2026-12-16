# Result and artifact contracts

## Result (schema_version 1.0)

Stored per execution at `executions/<execution-id>.result.json` (results are
separate from verification). Required fields: `schema_version`, `run_id`,
`task_id`, `execution_id`, `agent`, `runtime`, `role`, `profile`, `status`
(`completed|failed|blocked|unknown`), `summary`, `artifacts`, `evidence`,
`requires_human_review`. Invalid results are rejected, never coerced.

Every result is traceable to its execution; every execution to its task and
run.

## Verification (separate from results)

`executions/<execution-id>.verification.json` with verdict
(`passed|failed|adjudication_required|waived|not_required`), reviewer, notes,
timestamp. Also mirrored on the task (`verification_status`) and emitted as an
event. An agent's self-report is never treated as verification; a `failed`
verification blocks dependent tasks.

## Evidence

Structured evidence objects (source ∈ `implementing_agent`,
`independent_tester`, `reviewer`, `orchestrator`, `external_tool`, `user`)
attach to results; trust classification is preserved when data moves between
agents.

## Artifacts

Metadata record per artifact: `artifact_id`, `run_id`, `task_id`,
`execution_id`, `type` (16 canonical types), `path`, `created_at`, `size`,
`sha256`, `source`, `trust`, warnings. Paths are validated for containment
(no traversal, no writes outside permitted locations); oversized artifacts are
rejected per `limits.max_artifact_bytes`; secret-shaped content produces a
recorded warning. Prompts are collected as `prompt` artifacts automatically.

## Comparison

`compare_results` for redundant groups reports agreement/disagreement and
always notes that agreement is **not proof of correctness**. See
core/result-evaluation.md in the skill for adjudication guidance.
