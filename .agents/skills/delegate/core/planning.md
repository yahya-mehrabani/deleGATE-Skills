# Planning

The Skill decomposes the user request into a plan object (schema_version 1.0)
and persists it via `create-run --plan-file plan.json`.

## Plan shape

```json
{
  "schema_version": "1.0",
  "request": "user request text",
  "risk": "low|medium|high",
  "tasks": [
    {
      "id": "T1",
      "description": "imperative task description",
      "objective": "optional refinement",
      "acceptance_criteria": ["..."],
      "profile": "implementation",
      "roles": ["implementer"],
      "eligible_agents": ["codex", "claude"],
      "mode": "single|parallel|auto|redundant",
      "redundancy_count": 3,
      "dependencies": ["T0"],
      "isolation": "worktree|shared",
      "expected_artifacts": ["diff"],
      "verification": {"required": true},
      "requested_model": "optional-model",
      "requested_effort": "high"
    }
  ]
}
```

Validation rejects: non-object plans, empty task lists, duplicate task IDs,
unknown dependency references, invalid modes, missing descriptions.

## Risk classification

- `high`: destructive operations, security-sensitive changes, wide fan-out,
  public-facing/irreversible effects.
- `medium`: multi-task changes, refactors, redundant execution.
- `low`: single read-only or small isolated change.

Risk feeds the approval policy (below) and the Skill's own caution.

## Approval policy

`delegation.require_plan_approval`:

- `auto` (default): approval required when risk is high, any task uses
  redundant mode, the plan has more than 3 tasks, or more than one task writes
  the shared working directory.
- `always` / `never`: fixed policy (`never` cannot override a high-risk plan;
  the security floor applies).

Approvals are stored per run with an operation name (`plan_execution`) and a
decision by the user. Approval is operation-specific: an approval for one run's
plan does not authorize any other run or operation.
