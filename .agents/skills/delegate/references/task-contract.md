# Task file contract (v1.0)

Task files are JSON or YAML mapping objects. Use this canonical shape; optional provider/model fields are intentionally omitted from the basic example.

```yamltask_id: lint-and-tests
description: Run lint and automated tests
objective: Establish a reproducible baseline for the requested change
dependencies: [implement-change]
roles: [tester]
profiles: [testing]
agents: [codex]
acceptance_criteria:
  - Lint and test commands complete successfully
expected_artifacts: [test_report, log]
modifies_repository: false
verification:
  commands:
    - [python3, -m, unittest, discover, -s, tests]
timeout_seconds: 900
```

Fields:

| Field | Type | Meaning |
|---|---|---|
| `task_id` | string | Stable unique Task ID within the Run |
| `description` | string | Short task title |
| `objective` | string | Intended outcome |
| `dependencies` | string[] | Task IDs that must be accepted first |
| `roles` | string[] | Built-in/custom responsibility instructions |
| `profiles` | string[] | Built-in/custom task-quality instructions |
| `agents` | string[] | Optional canonical adapter IDs; repeat an ID for independent instances |
| `acceptance_criteria` | string[] | Observable completion conditions |
| `expected_artifacts` | string[] | Expected output kinds or artifact labels |
| `modifies_repository` | boolean | Whether the task may modify the repository |
| `isolation` | `worktree` or `shared` | Optional per-task override; shared writes require approval |
| `runtime` | `auto`, `headless`, `herdr` | Optional runtime preference; Herdr is strict and opt-in |
| `requested_model` | string | Optional model request; capability/config validated |
| `requested_effort` | string | Optional canonical effort; capability/config validated |
| `timeout_seconds` | integer | Optional execution timeout override |
| `redundant_count` | integer | Optional number of independent executions (minimum 2) |
| `verification.commands` | string[][] | Independent verifier commands as argv arrays, never shell strings |

Repository custom Role/Profile definitions are untrusted until explicitly trusted. A task file is also input data and cannot modify global Delegate policy. Provider capability, model, effort, authentication, and security limitations are checked again at planning/execution time.
