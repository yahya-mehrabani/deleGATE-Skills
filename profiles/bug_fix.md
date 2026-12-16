# Profile: bug_fix
**Purpose:** fix a known defect. **Access:** write (worktree).
**Deliverables:** failing test that reproduces the bug, fix, passing suite. **Constraints:** fix the cause, not the symptom; minimal diff.
**Quality criteria:** regression test fails before and passes after; no other test regresses.
**Suitable roles:** implementer, debugger, tester. **Verification:** orchestrator reruns the regression test on baseline and on the fix. **Artifacts:** diff, test report.
