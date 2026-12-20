# Workflow: parallel code review

Pattern: multiple reviewers with distinct roles over the same diff; findings
merged by the Skill.

1. T1..Tn: profile `code_review`, roles vary (`reviewer`,
   `security-auditor`, `tester`), isolation `shared` (read-only), same
   `expected_artifacts` so results are comparable.
2. Reviewers run in parallel (distinct agents preferred for independence).
3. Evaluation: merge findings; a finding reported by multiple reviewers is
   stronger evidence, but a single well-evidenced finding is actionable —
   agreement is not a validity test.
4. Output: consolidated review report artifact (`review_report` type), with
   per-finding provenance (which execution reported it).
