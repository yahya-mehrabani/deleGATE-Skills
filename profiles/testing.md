# Profile: testing

- **Purpose:** Author missing tests or independently execute verification suites against target code or patches.
- **Expected Deliverables:** Deterministic tests (if write-enabled) and structured test execution report listing pass/fail counts and gaps.
- **Relevant Constraints:** `access: write` (worktree) when adding tests, or `access: read_only` when running suites. Never modify production logic to fake passing tests.
- **Quality Criteria:** Meaningful assertions tied directly to acceptance criteria; reproducible command lines.
- **Suitable Roles:** `tester`.
- **Verification Requirements:** Orchestrator checks test execution logs and confirms assertions actually exercise the target behavior.
- **Expected Artifact Types:** `test_report`, `patch`, `log`.
