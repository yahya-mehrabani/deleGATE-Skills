# Profile: implementation

- **Purpose:** Deliver a new feature, module, or behavioral capability in the codebase.
- **Expected Deliverables:** Working implementation within scoped files, unit/integration tests covering new behavior, and concise change report.
- **Relevant Constraints:** Work in an isolated Git worktree (`access: write`). Keep edits minimal, adhere to repository conventions, and leave unrelated code untouched.
- **Quality Criteria:** Acceptance criteria fully satisfied; existing tests and linters pass; diff is clean and reviewable.
- **Suitable Roles:** `implementer` (primary), `architect` (optional upstream), `tester`, `reviewer`.
- **Verification Requirements:** Independent test/build/lint run by orchestrator or `tester` + independent `reviewer` diff inspection before integration.
- **Expected Artifact Types:** `patch`, `diff`, `source_file`, `test_report`, `build_report`, `log`.
