# Orchestration and execution semantics

## Modes

- `single`: one Task is assigned one agent instance unless the Task explicitly lists multiple agents.
- `parallel`: independent Tasks may execute concurrently when dependencies permit.
- `redundant`: the same logical Task is assigned to multiple independent Execution instances. Duplicate agent IDs create multiple instances of that adapter.
- `auto`: the Skill chooses a suitable mode; deterministic CLI resolves a one-Task Run to `single` and a multi-Task Run to `parallel` unless redundant intent is expressed.

## Scheduling

The scheduler enforces `execution.max_parallel`, optional `execution.per_agent_parallel`, Task dependencies, authorization, runtime compatibility, and per-Execution timeouts. A Task must not start until all dependencies are accepted. Each Execution has a unique ID and an idempotency key scoped to its attempt. Repeating an already-created attempt is rejected.

## Redundant execution

Create separate Execution IDs, working directories, process records, Results, and artifact paths. Do not send one Execution's conclusions or transcript to another until both independent attempts are complete. Redundancy is a way to gather independent evidence, not a voting system. Compare requirements, evidence quality, reproducibility, and contradictions; record a reasoned adjudication.

## Failure isolation

Partial failure preserves successful artifacts. Authentication failures stop; permission failures block; invalid configuration is rejected before execution; timeouts and communication failures require process reconciliation; dependency failures block descendants; integration conflicts require human/Skill resolution. Do not automatically retry an ambiguous submission.

## Resource limits

The scheduler bounds concurrent executions, per-agent concurrency, Run elapsed time, individual execution time, stdout/stderr retention, summaries, and artifact size. Provider monetary cost is not measured by this release. Nested delegation is disabled and child Runs are rejected; there is no descendant budget controller.
