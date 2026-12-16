# Profile: security_review

- **Purpose:** Audit code, configs, permissions, and data flows for security vulnerabilities and trust-boundary failures.
- **Expected Deliverables:** Prioritized security findings report with attack scenarios, impact, affected lines, remediation, and audit scope.
- **Relevant Constraints:** Read-only (`access: read_only`). Never expose real secrets or bypass controls during verification.
- **Quality Criteria:** Actionable, exploit-grounded findings with secrets redacted and scope boundaries explicitly stated.
- **Suitable Roles:** `security-auditor`, `reviewer`.
- **Verification Requirements:** Independent source inspection confirming high/critical findings; redundant audits recommended for security-critical modules.
- **Expected Artifact Types:** `review_report`, `log`.
