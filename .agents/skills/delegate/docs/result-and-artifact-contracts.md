# Result and Artifact Contracts

Schemas: `../schemas/result.schema.json`, `evidence.schema.json`,
`artifact.schema.json`. Validation: `scripts/delegatelib/results.py`,
`artifacts.py`.

- Result v1.0: schema_version, run/task/execution ids, agent, runtime, role,
  profile, status, summary, artifacts[], evidence[], requires_human_review.
  Invalid records are stored with `result_validation.errors` and never
  accepted; a missing result is never success.
- Evidence: provenance required (implementing_agent / independent_tester /
  reviewer / orchestrator / external_tool).
- Artifacts: run-relative paths only (traversal rejected), sha256 + size,
  trust classification (untrusted / orchestrator_verified / user_provided),
  redaction applied when `security.redaction` is on.
