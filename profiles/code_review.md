# Profile: code_review

- **Purpose:** Independently review diffs, PRs, modules, or designs for defects, risks, and requirement mismatches.
- **Expected Deliverables:** Prioritized findings list with file/line citations, severity, reproduction/evidence, and remediation guidance.
- **Relevant Constraints:** Read-only (`access: read_only`). Reviewers in redundant mode must not see each other's intermediate findings before completing.
- **Quality Criteria:** Findings verified against real code; low false-positive rate; clear distinction between blocking defects and suggestions.
- **Suitable Roles:** `reviewer`, `security-auditor`, `architect`.
- **Verification Requirements:** Orchestrator spot-checks critical findings against source files and deduplicates multi-reviewer reports.
- **Expected Artifact Types:** `review_report`, `log`.
