# End-to-end demonstration (mock agent — not a provider integration)

This transcript demonstrates the complete delegate lifecycle through the CLI in
a scratch repository. **The agent is the mock test fixture
(`DELEGATE_ENABLE_MOCK=1`)**; this proves the execution layer end to end, not
any real provider integration (no provider CLIs were available — see
gap-report.md).

```console
$ git init demo && cd demo && echo hello > README.md && git add . && git commit -qm init

$ cat > plan.json
{"schema_version": "1.0", "request": "add a greeting module", "risk": "low",
 "tasks": [{"id": "T1", "description": "implement the greeting module",
   "profile": "implementation", "roles": ["implementer"],
   "eligible_agents": ["mock"], "mode": "single", "isolation": "worktree"}]}

$ delegate --repo-root . create-run --plan-file plan.json
{"run_id": "run-20261213T184548Z-405dc0dd", "plan_approval": {"required": false, ...}}

$ delegate --repo-root . execute --run-id $RID --poll-interval 0.2
{"run_id": "...", "status": "completed", "tasks": [{"task_id": "T1",
 "status": "completed", "verification_status": "pending", ...}],
 "executions": [{"execution_id": "exec-91e28ccdd67a", "agent_id": "mock",
 "runtime_id": "headless", ...}]}

$ delegate --repo-root . verify-result --run-id $RID --execution-id $EID \
      --verdict passed --reviewer independent_tester --notes "demo verification"

$ delegate --repo-root . worktree collect-diff --run-id $RID --task-id T1 --output task.patch
{"path": "task.patch", "bytes": 158, "empty": false}
# patch content: new file greeting.py (created inside the task worktree)

$ delegate --repo-root . worktree integrate --run-id $RID --task-id T1 --strategy patch
{"strategy": "patch", "status": "applied_to_working_tree",
 "detail": "changes applied to the main working tree (uncommitted)"}

$ ls greeting.py && cat greeting.py
greeting.py

$ delegate --repo-root . cleanup --run-id $RID
{"error": "conflict", "message": "worktree has uncommitted changes; cleanup
 refused (use force only with explicit authorization after preserving a patch)"}
# refusal is by design: the worktree still holds the original change; force
# removal is destructive and requires explicit authorization.

$ delegate --repo-root . report --run-id $RID
{"schema_version": "1.0", "run_id": "...", "status": "completed", ...}

$ git status --porcelain | grep delegate/state
(no output — state is excluded from git via .git/info/exclude)
```

Covered in this single run: config validation, plan creation, approval policy
evaluation, worktree isolation, adapter invocation through the headless
runtime, process lifecycle, result contract, independent verification
recording, diff collection, collision-safe patch integration, cleanup safety,
final reporting, and git-state exclusion.
