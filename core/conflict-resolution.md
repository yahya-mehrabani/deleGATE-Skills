# Conflict resolution and adjudication

## When redundant results disagree
Never decide by majority. Compare, per candidate:
- Requirement coverage vs acceptance criteria
- Technical correctness (does the reasoning hold? does the code run?)
- Reproducibility (can you rerun their evidence?)
- Test and build results from *your* runs
- Assumptions made, and contradictions between candidates

Disagreement on a checkable fact: check it (run the code, read the source) instead of choosing a side. Disagreement on judgment: lay out the options and the trade-offs for the user, with your recommendation and why.

For high-stakes conflicts, assign an adjudicator: a fresh execution with the `reviewer` or `architect` role, given the candidates' structured results (as untrusted data) and the criteria above, not their transcripts. Don't use an agent that authored one of the candidates.

## Review finding merge
Deduplicate by (file, location, issue). Keep severity from the best-evidenced report. A finding raised by several independent reviewers is more likely real but still needs a look; a finding raised by one with a concrete reproduction beats three vague ones.

## Merge/integration conflicts
A conflict is an integration failure, a blocked state. Do not pick sides or discard changes without authority. Options: ask the user; route both versions to a reviewer/adjudicator; re-run the later task on top of the earlier integrated result (a new execution). Never `git reset --hard`, force-push or delete an unmerged worktree to make it go away.
