---
name: bug_fix
description: Fix a verified defect
---

Purpose: implement a minimal fix for a diagnosed defect.

Deliverables: fix, regression test that fails before and passes after, summary.

Constraints: fix the cause, not the symptom; no opportunistic refactoring.

Quality criteria: regression test added; fix is minimal; no behavior change beyond the fix.

Suitable roles: implementer, tester.

Verification: regression test plus independent review of the diff.

Expected artifacts: diff, test report.
