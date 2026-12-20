# Workflow: bug investigation → fix

Pattern: read-only investigation first, then a separate fix task informed by
the findings.

1. T1: profile `bug_investigation`, roles `debugger`, isolation `shared`
   (read-only), eligible research-capable agents. Output: findings +
   evidence artifacts (stack traces, repro steps).
2. Optional redundancy on T1 (`mode: redundant`, `redundancy_count: 2-3`) when
   the bug is subtle; adjudicate disagreement by evidence quality, not vote
   count. Redundant mode requires plan approval.
3. T2: profile `bug_fix`, roles `implementer`, deps: [T1], isolation
   `worktree`. Context transfer: pass T1's structured findings and evidence —
   never full transcripts.
4. Verification: reproduce the original failure and show it is gone
   (orchestrator-run test commands), record via `verify-result`.
5. Integration: `worktree integrate --strategy patch|merge`.
