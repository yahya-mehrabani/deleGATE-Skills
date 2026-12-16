# Tasks and executions

A **task** is a unit of work. An **execution** is one attempt at it. A retry is a new execution id; old attempts are kept.

Task: `pending → ready → running → completed | blocked | failed | cancelled`
Execution: `created → starting → submitted → running → completed | blocked | failed | timed_out | cancelled`, plus `lost` (outcome unknown).

`completed` is not **accepted**. Verification is tracked separately: `not_run`, `passed`, `failed`, `accepted`, `rejected`. Dependents start only when every dependency is accepted. If a dependency fails or is rejected, dependents are blocked with "dependency failed" and become ready again if a retry succeeds. Unrelated tasks continue.

To extend an idle run (for example an adjudicator or a fix task after review):
```bash
$D add-task <run> task.json      # one task object, or a list
```
It may raise new approval gates; earlier approvals only cover what they named.
