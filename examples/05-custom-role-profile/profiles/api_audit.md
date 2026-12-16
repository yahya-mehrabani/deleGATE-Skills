# Custom Profile: api_audit

- **Purpose:** Verify API routes and contract schemas before release.
- **Expected Deliverables:** API compatibility checklist and prioritized breaking-change findings.
- **Relevant Constraints:** Read-only (`access: read_only`).
- **Quality Criteria:** Covers auth boundaries, validation errors, and schema backwards compatibility.
- **Suitable Roles:** `api-reviewer`, `reviewer`, `security-auditor`.
- **Verification Requirements:** Spot-check flagged endpoints against integration tests.
- **Expected Artifact Types:** `review_report`, `log`.
