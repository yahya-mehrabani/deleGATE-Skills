# Profile: refactoring

- **Purpose:** Improve internal structure, readability, or modularity without altering externally observable behavior.
- **Expected Deliverables:** Clean structural refactor in isolated worktree plus evidence of preserved public APIs and test behavior.
- **Relevant Constraints:** Write-enabled (`access: write`, `isolation: worktree`). Preserve public contracts; do not alter test assertions to match changed behavior.
- **Quality Criteria:** Reduced duplication or complexity; identical observable semantics; clean diff.
- **Suitable Roles:** `implementer`, `reviewer`, `tester`.
- **Verification Requirements:** Full existing test suite before and after refactor + independent diff inspection for behavioral equivalence.
- **Expected Artifact Types:** `patch`, `test_report`, `log`.
