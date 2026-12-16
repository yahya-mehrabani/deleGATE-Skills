# Workflow: bug_investigation

```text
Problem Analysis -> Independent Investigation -> Evidence Collection -> Root-Cause Evaluation -> Fix Proposal -> (Implementation) -> Verification
```

1. **Problem Analysis:** Capture exact symptoms, error messages, environment, and reproduction inputs.
2. **Independent Investigation:** For elusive or high-severity defects, run 2–3 `debugger` tasks in `redundant` mode with distinct hypotheses and no cross-talk.
3. **Evidence Collection:** Verify reproduction commands and file/line citations independently.
4. **Root-Cause Evaluation:** Compare candidate root causes with `compare-results` and `adjudicate` (explain *all* observed symptoms, not just one).
5. **Fix Proposal & Optional Implementation:** After root cause is accepted, create a dependent `bug_fix` task (`implementer` + regression test).
6. **Verification:** Confirm reproduction test fails before fix and passes after fix with no regressions.
