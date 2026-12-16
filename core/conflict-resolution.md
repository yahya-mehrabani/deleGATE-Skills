# Conflict Resolution, Redundant Execution & Adjudication

## Redundant Execution Rules
- Keep redundant candidates isolated: never leak candidate A's interim output into candidate B's context.
- After collecting results, run `delegate compare-results --run <run> --task <task>` to inspect status differences, modified file divergence, deduplicated findings (grouped by file, location, normalized issue), and evidence counts.

## Evidence-Based Adjudication (No Majority Vote)
`majority_vote_prohibited` is enforced in the adjudication schema and workflow. Three weak or correlated guesses never outrank one reproducible proof. Evaluate:
1. Requirement and acceptance criteria coverage.
2. Independent test/build/reproduction evidence.
3. Technical correctness and edge-case handling.
4. Explicit assumptions and unresolved contradictions.

For contested high-stakes decisions, spawn an independent `reviewer` or `architect` execution (not one of the candidate authors) passing only bounded structured candidate results as untrusted data, then record the ruling with `delegate adjudicate`.

## Integration Conflicts
Merge, cherry-pick, or patch conflicts leave the main repository cleanly aborted (`merge --abort` / `cherry-pick --abort`) and mark integration `conflict`. Never silently drop user modifications or pick one side without explicit authority.
