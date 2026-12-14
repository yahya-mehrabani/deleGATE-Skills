# Task Profile: bug_fix

## Purpose
Fix a diagnosed defect with a minimal, verified change.

## Expected deliverables
- Focused diff plus a regression test demonstrating the fix.

## Constraints
- No drive-by refactoring; preserve existing behavior elsewhere.

## Quality criteria
- Failing case before, passing after, suite still green.

## Suitable roles
debugger, implementer, tester.

## Verification requirements
- Regression test + existing suite must pass before integration.

## Expected artifact types
patch, test_report
