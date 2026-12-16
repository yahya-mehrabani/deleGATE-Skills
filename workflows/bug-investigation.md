# Workflow: bug investigation

1. Collect the symptom: exact error, reproduction steps, what changed. Put pasted logs in `untrusted_context`.
2. Investigate first (`bug_investigation`, `debugger`, read-only). Ask for root cause, reproduction and the evidence for each. For an elusive bug use `redundancy` and an adjudicator.
3. Confirm the root cause yourself (run the reproduction) before accepting.
4. Fix in a dependent `bug_fix` task whose `verify.commands` include the reproduction. A test that passed before the fix proves nothing.
