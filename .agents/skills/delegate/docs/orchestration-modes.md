# Orchestration modes

- `single`: one agent instance for the Run's single task; scheduler worker limit is one.
- `parallel`: independent or dependency-ready Tasks may run concurrently under global and per-agent limits.
- `redundant`: multiple independent Executions run an equivalent Task; each receives a distinct Execution ID and isolated runtime process. Duplicated agent IDs are allowed and represent separate instances.
- `auto`: choose a mode from task count and task redundancy settings; one task defaults to `single`, multiple tasks to `parallel`.

## Task graph

A Task record includes stable ID, description, objective, acceptance criteria, Profile IDs, Role IDs, optional explicit agent IDs, dependencies, isolation, expected artifacts, verification commands, model/effort requests, and timeout. Dependency IDs must exist; self-dependencies and cycles are rejected. The topological order is deterministic.

The scheduler only releases a dependent Task after all dependency Tasks are completed **and accepted**. Failed, blocked, cancelled, or completed-but-unaccepted prerequisites block downstream work.

## Concurrency

`execution.max_parallel` controls the global worker pool. `execution.per_agent_parallel.<id>` limits instances of that agent; missing entries inherit the global limit. Parallel task waves follow dependency order. Redundant copies also use the per-agent limit and run as separate subprocesses.

## Redundant execution and adjudication

Executions are independent and are not given each other's interim findings. All completed redundant Tasks remain `adjudication_required`, even if the summaries agree. The Skill compares evidence, requirement coverage, reproducibility, tests, assumptions and contradictions, then records an explicit accept/reject/inconclusive decision with a reason. No majority vote is used.

## Plan and approvals

The plan includes Task order/dependencies, assignments, runtime selection, isolation, requested model/effort, concurrency, risk, approval requirements, verification plan, and a cost field of `unknown`. The current approval engine records approvals for exact operation strings. High-risk fan-out, redundant execution, repository writes, integration and cleanup require task-specific review or approval as documented by the command interface.
