# Conflict resolution — redundant execution, adjudication, integration conflicts

## Redundant execution

Use it for: independent code review, architecture evaluation, security
analysis, alternative approaches, research validation, high-risk decisions.
Requirements:

- Independence: distinct agents (and always distinct executions/worktrees);
  participants must not see each other's intermediate output.
- Collect all results first (`collect-results`), then compare.

## Adjudication

`adjudicate --run --task` (no flags) builds the comparison: per execution —
status, summary, evidence, verification status, validity. Your job: evaluate

- evidence quality and provenance,
- requirement coverage (who actually met the acceptance criteria),
- technical correctness (verify claims, don't trust fluency),
- reproducibility (can the result be re-derived?),
- contradictions between results, and stated assumptions.

Then record the decision:

```bash
$DELEGATE adjudicate --run $RUN --task $TASK \
  --winner exec-xxxx --rationale "evidence-based reasons..." --decided-by "<who>"
```

**Majority vote alone is never the mechanism.** Two agents agreeing may just
mean two agents copied the same wrong premise (correlated reasoning). When
results disagree and evidence is insufficient, route to an independent
adjudicator execution (`--redundancy 1 --role reviewer`) or escalate to the
user instead of deciding by count.

The recorded decision keeps non-selected results marked as such — nothing is
deleted; the audit trail shows what was compared and why the winner won.

## Integration conflicts

Merge/cherry-pick conflicts abort the operation and preserve the user's
state (`integration_conflict` event). Options, in order of preference:

1. Manual review — show the user the patch and the conflict.
2. Independent adjudicator — a fresh reviewer execution evaluates both sides.
3. Alternative strategy — `patch` application may avoid a textual conflict
   that `merge` hits (or vice versa).

Never resolve by silently choosing a side; never use `--force` flags without
explicit user authorization recorded as an approval.

## Disagreement with the user's expectations

If a verified, integrated result still conflicts with what the user wanted,
the requirement won — report the discrepancy and adjust the plan rather than
arguing from the agent output.
