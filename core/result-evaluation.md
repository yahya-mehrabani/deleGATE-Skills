# Result evaluation

## Result vs Verification
- **Result**: what the agent reports (summary, artifacts, self-reported evidence). Produced by `collect-results`.
- **Verification**: whether independent evidence supports it. Recorded by `verify-result`. Only this can accept a task.

`verify-result --accept` is refused unless at least one *passed* evidence item comes from a source other than the producing agent (`orchestrator`, `independent_tester`, `reviewer`, `external_tool`, or `human`). Evidence from the implementer alone is recorded but treated with caution.

## Choosing evidence by profile
- Code changes: run the test suite and build yourself in the worktree; run linters/static analysis; read the diff against the acceptance criteria (scope creep and unrelated edits are failures).
- Bug fix: reproduce before, show the failing test passes after, and the rest still passes.
- Investigation/research: check that claims cite checkable sources or reproducible commands; spot-check two or three.
- Review: confirm findings point at real code (file/line exists, issue is real); drop the ones that don't.
- Documentation: validate links, commands and code samples actually work.

## What to look for in a Result
- Missing result or invalid schema -> not successful; ask for correction or re-run.
- Exit code 0 with empty diff for a write task -> suspicious.
- Claims of passing tests with no log -> unverified.
- Changes outside the task's scope or touching security-sensitive files -> escalate.
- Secrets in the output -> redact and tell the user.

## Evidence record
`{type, description, source, passed, artifact?}`. Describe exactly what ran and what it showed ("pytest tests/auth: 41 passed, 0 failed"), so a reader without this conversation can judge it.
