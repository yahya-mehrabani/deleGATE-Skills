# Planning and task decomposition

Use this guide when converting a user request into a persisted Delegate Run.

## Planning principles

- Keep reasoning and decomposition in the Skill; use the local CLI for deterministic graph validation, plan persistence, assignment checks, and scheduling.
- Build the smallest task graph that makes work independently executable and reviewable. Do not split work solely to maximize agent count.
- Define each Task with a concrete objective, acceptance criteria, expected outputs, write/read classification, and independent verification strategy.
- Express prerequisites in `dependencies`; do not rely on prose ordering to communicate dependencies.
- For repository changes, plan one Worktree per modifying Execution. Read-only tasks may share the repository root.
- Select Profiles based on the nature of the work and Roles based on responsibility. They are independent arrays and can be combined.
- Choose `single`, `parallel`, `redundant`, or `auto` based on task structure and risk. Redundant assignments should be independent and should not receive each other's intermediate outputs.

## Graph rules

The deterministic planner rejects missing dependencies, self-dependencies, and cycles. It topologically orders Tasks and only schedules a Task after all dependencies are completed and accepted. Failed, blocked, or unaccepted dependencies block downstream Tasks; unrelated branches remain eligible.

## Plan review

Inspect the generated `plan.json` and CLI response before execution. Review the assignment for every Execution instance, runtime strictness, model/effort evidence, isolation, verification commands, concurrency, risks, approvals, and estimates. Cost remains `unknown` unless a provider provides reliable measured usage data. Obtain approval for the exact operation key returned by the plan.

## Example task graph

```yaml
# task-a.yaml
 task_id: inspect-api
 description: Inspect the API surface and propose a migration plan
 objective: Produce a migration report with compatibility risks
 roles: [architect, researcher]
 profiles: [architecture, research]
 dependencies: []
 agents: [codex]
 modifies_repository: false
 acceptance_criteria:
   - Report covers public API and compatibility risks
 verification:
   commands: []
```

```yaml
# task-b.yaml
 task_id: implement-migration
 description: Implement the approved migration
 objective: Update the repository and add regression tests
 roles: [implementer, tester]
 profiles: [implementation, testing]
 dependencies: [inspect-api]
 modifies_repository: true
 acceptance_criteria:
   - Migration matches accepted design
   - Regression tests pass
 verification:
   commands:
     - [python, -m, unittest, discover, -s, tests]
```

The snippets are examples; actual provider eligibility and verification command semantics depend on the target repository and installed tools.
