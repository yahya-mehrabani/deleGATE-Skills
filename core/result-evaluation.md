# Result Evaluation & Independent Verification

## Result vs Verification
- **Result (`collect-results`):** Structured record (`schemas/result.schema.json`) of what the agent produced and reported (`summary`, `changes`, `findings`, `artifacts`, `usage`, `failure_category`).
- **Verification (`verify-result`):** Independent evidence (`schemas/evidence.schema.json`) determining whether the work satisfies acceptance criteria.

`delegate verify-result --accept` enforces that at least one passed evidence item comes from a source other than `implementing_agent` (`orchestrator`, `independent_tester`, `reviewer`, `external_tool`, `human`), and refuses acceptance if un-overridden independent checks failed.

## Verification Strategies by Profile
- **Implementation / Bug Fix / Refactoring:** Run tests, build, and linters in the worktree (`orchestrator` or `tester`) and inspect the full diff for scope creep.
- **Investigation / Research:** Verify cited file paths/lines and reproduce commands directly.
- **Review / Security Review:** Confirm high/critical findings against real source lines and redact secrets.
- **Documentation:** Check CLI commands, schema keys, and file links against the codebase.
