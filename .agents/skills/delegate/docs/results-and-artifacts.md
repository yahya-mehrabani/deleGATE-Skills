# Results, Verification and Artifacts

## Result vs. Verification

A Result is an agent execution report. It includes schema version, Run/Task/Execution IDs, agent, runtime, Role, Profile, status, concise summary, artifact references, evidence, requested/effective model and effort fields, warnings, errors and `requires_human_review`.

Verification is stored independently and records a status (`passed`, `failed`, `inconclusive`, `not_run`), evidence, verifier identity, timestamp, and the same three traceability IDs. A command in the Task's `verification.commands` is an argv array executed locally with `shell=False` and the allowlisted environment. No configured verification commands means `inconclusive`, not `passed`.

An agent's report, confidence, self-declared tests, or zero exit code is not independent proof. For non-command work such as architecture or research, the Skill must perform evidence review and adjudication; the deterministic verifier cannot automatically prove those outcomes.

## Artifact metadata

Artifact records include artifact ID, Run/Task/Execution IDs, type, path relative to the Run directory, creation timestamp, byte size, SHA-256, source, and trust classification (`trusted`, `untrusted`, `derived`, `verified`). Supported type values: `diff`, `patch`, `source_file`, `test_report`, `build_report`, `log`, `research_report`, `review_report`, `documentation`, `media`, `other`.

The collector resolves paths, enforces root containment and size limits, rejects sensitive-looking credential files, redacts common secret patterns in text artifacts, hashes the stored artifact, and records metadata. Artifact references are hash-checked when validated.

## Limitations

Redaction is pattern-based and cannot prove that arbitrary binary or semantic secret material is absent. Treat agent-generated artifacts as untrusted. Review exported artifacts before sharing or committing them. The current collector recognizes common text/code formats; unsupported binary artifacts are copied unchanged under size limits.
