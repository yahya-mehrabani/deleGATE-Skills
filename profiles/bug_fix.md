---
name: bug_fix
description: Remove a defect without creating another.
modifies: true
---
**Purpose:** Remove a defect without creating another.
**Expected deliverables:** A fix and a regression test.
**Constraints:** Smallest change that removes the cause.
**Quality criteria:** The new test fails before the fix and passes after.
**Suitable roles:** debugger, implementer, tester
**Verification requirements:** Run the regression test and the existing suite.
**Expected artifacts:** diff, test_report
