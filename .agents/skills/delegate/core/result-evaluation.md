# Result evaluation — claims, evidence, verification

## The separation that matters

- **Result** = what the agent reports (`status: completed`, its summary, its
  declared artifacts). Schema-validated, but still a claim.
- **Verification** = whether independent evidence supports the claim.
  Commands run by the orchestrator, builds, tests, diffs, reproducible output.

A result marked `completed` never automatically accepts its task. A missing
or malformed result never counts as success (`result_validation.errors` say
why a record was rejected).

## Evaluation procedure

For each task, form a judgment from, in order of trust:

1. **Orchestrator/external evidence** — `verify` outputs (origin
   `orchestrator`/`external_tool`): test runs, build logs, lint, scripted
   assertions. Check `verification_status` per task.
2. **Diff inspection** — the collected patch (untrusted, but directly
   observable). Does the change actually do what the summary claims? Is it
   minimal? Any unrelated or dangerous edits?
3. **Reproducible commands** — anything the agent claims it ran, re-run it
   yourself (or via `verify`) before believing it.
4. **Agent summary** — context and stated intent. Useful, least trustworthy.

`requires_human_review: true` on a result (set because agent output is
untrusted by policy) means: do not integrate without looking yourself.

## Evaluating evidence quality

- Provenance is recorded on every evidence record — weight accordingly
  (implementing_agent < independent_tester < orchestrator).
- "Tests pass" claims are only as good as the tests: check that the tests
  actually exercise the acceptance criteria (a green suite of empty tests is
  not verification).
- Look for masked failures: weakened assertions, skipped tests, `try/except
  pass` patterns around new code.

## Acceptance and integration

A task is **accepted** when: result valid + (verification passed if required)
+ no unresolved blockers + (adjudication decided, if redundant) + approvals
recorded for the integration action. Only then `integrate`. Keep rejected
results and artifacts — they are inputs to adjudication and audit.

## Reporting to the user

Summarize per task: outcome, evidence quality, artifacts produced, anything
that still needs human eyes. Distinguish clearly between what was measured,
what was verified, and what was only claimed.
