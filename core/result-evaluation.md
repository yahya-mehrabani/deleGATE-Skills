# Evaluating results

A **result** is what the agent says. **Verification** is what independent evidence shows. Keep them apart.

For each task awaiting review:
1. Read `results`. Check `valid`, `warnings`, `requires_human_review` and `unresolved_questions`.
2. Check against each acceptance criterion, in proportion to risk: read the patch, run or re-run commands (`verify`), open the cited lines for review findings, open the key sources for research.
3. Record what you found, then decide.
```bash
$D evidence <run> <task> --type diff_inspection --description "..." --passed
$D accept <run> <task> --note "..."
```
`--evidence` on `accept` is a shortcut for a passing orchestrator evidence item. Write what you actually checked. A sentence that restates the agent's summary is not evidence.

Watch for: tests edited to pass, claims of tests run with no output, changes outside the task, a read-only task that changed files, secrets in a patch, denied permissions that left work half done.

`--override-invalid` (no parseable result) is for when you verified the work yourself. `--override-failed` (verification failed) needs the user's explicit decision.
