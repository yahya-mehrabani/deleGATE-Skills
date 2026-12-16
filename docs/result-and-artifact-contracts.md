# Results, evidence and artifacts

Agents end with a JSON report between `DELEGATE_RESULT_BEGIN` and `DELEGATE_RESULT_END` (or as structured output): `schemas/agent-output.schema.json`. Delegate wraps it with ids, timing, artifacts and validity into `schemas/result.schema.json`. An unparseable report is kept as raw text with `valid: false`.

Evidence (`schemas/evidence.schema.json`) records `type`, `source`, `passed` and details. Commands that Delegate runs itself are recorded as `orchestrator`. Claims in an agent's report are listed in the result with `passed: null` and never count towards acceptance.

Artifacts (`schemas/artifact.schema.json`) are redacted, size-capped, hashed and marked trusted or untrusted: logs, `changes.patch`, transcripts, verification output. Paths are confined to the run directory.

All documents carry `schema_version` 1.0.
