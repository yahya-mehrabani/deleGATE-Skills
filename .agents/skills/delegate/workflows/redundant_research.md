# Workflow: redundant research with adjudication

Pattern: independent research executions compared and adjudicated.

1. Plan: profile `research`, mode `redundant`, `redundancy_count: 3`, roles
   `researcher`, isolation `shared`. Prefer distinct eligible agents
   (independence); same-agent instances are the fallback.
2. Approval: required by the auto policy (redundant execution) — present the
   plan, wait for `approve`.
3. Independence: separate execution IDs, processes, and prompts; no shared
   scratch state; no cross-visibility of results.
4. Comparison: `collect-results --task-id T1`; disagreement flags
   `adjudication_required`.
5. Adjudication: weigh verification/evidence/reproducibility/requirement fit;
   if unresolvable, mark `requires_human_review` and present both sides with
   provenance. Majority vote alone is never the decision rule.
