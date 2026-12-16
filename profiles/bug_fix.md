# Profile: bug_fix

- **Purpose:** Fix a diagnosed defect cleanly and add regression tests proving the bug cannot silently recur.
- **Expected Deliverables:** Minimal fix in an isolated worktree, failing-before/passing-after regression test, and verification log.
- **Relevant Constraints:** Write-enabled (`access: write`, `isolation: worktree`). Do not suppress errors or weaken existing tests.
- **Quality Criteria:** Defect resolved at root cause; regression test added; full relevant test suite passes.
- **Suitable Roles:** `implementer`, `debugger`, `tester`, `reviewer`.
- **Verification Requirements:** Independent test execution demonstrating reproduction case passes and no regressions occur.
- **Expected Artifact Types:** `patch`, `test_report`, `log`.
