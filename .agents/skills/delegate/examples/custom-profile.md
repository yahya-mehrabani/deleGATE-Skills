# Custom Profile: release_readiness

Purpose: assess whether a change is ready for a controlled release.

Expected deliverables: release-readiness report, test evidence, rollback considerations, and unresolved risks.

Constraints: do not make a release, tag, publish, or deploy. Do not infer test success from agent self-report.

Quality criteria: requirements mapped to evidence; tests and build outputs independently reproducible; compatibility and operational risks documented; unknowns stated explicitly.

Suitable roles: architect, reviewer, tester, security-auditor, technical-writer.

Verification requirements: run project-defined tests/builds where safely available and report exact commands and exit codes.

Expected artifacts: test_report, build_report, review_report, documentation.
