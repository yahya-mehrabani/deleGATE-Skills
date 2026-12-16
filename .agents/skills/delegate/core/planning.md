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
unknown dependency references, invalid modes, missing descriptions, unknown
profiles/roles, unsupported agents, invalid isolation values, and
`redundancy_count < 2`.

## Plan hash (approval identity)

`planning.plan_hash(plan)` computes a canonical SHA-256-based hash over the
identity-bearing fields of every task (id, dependencies, profile, roles,
eligible agents, mode, redundancy, isolation, requested model/effort,
verification). Free text (descriptions) does not participate. The hash is
recorded on the run and bound into the plan-execution approval record;
execution recomputes it and refuses to run when they differ. Any material
plan modification therefore invalidates prior approvals.

## Risk classification

`planning.classify_risk` evaluates, with explicit reasons:

- declared plan risk `high`/`critical` → that level
- redundant execution → `medium`
- more than 3 tasks (parallel fan-out) → `medium`
- any task writing a shared working directory → `high`
- destructive-operation note is always attached when the policy requires
  confirmation

Risk feeds the approval policy (below) and the Skill's own caution. Under
`auto`, a plan whose risk is `medium` or above requires an approval record;
a low-risk plan passes the gate with a recorded note — the check is never
silently skipped.

## Approval policy

`delegation.require_plan_approval`:

- `auto` (default): approval required when the risk classification is medium
  or above.
- `always` / `never`: fixed policy. `never` cannot override an explicit
  denial; a recorded `denied` decision blocks execution under every policy.

Approvals are stored per run with operation `plan_execution` and the
`plan_hash`. Approval is operation-specific: an approval for one run's plan
does not authorize any other run or operation, and a hash mismatch at
execution time proves the plan changed after approval and invalidates it.
