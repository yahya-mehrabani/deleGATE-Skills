# Profile: documentation

- **Purpose:** Write or update accurate documentation, references, runbooks, or inline docs reflecting actual system behavior.
- **Expected Deliverables:** Updated Markdown docs, examples, or reference artifacts verified against code and CLI behavior.
- **Relevant Constraints:** `access: write` (worktree) when editing repo docs, or `read_only` for standalone drafts. Document implemented reality, not unbuilt wishes.
- **Quality Criteria:** Accurate command flags, schemas, paths, and links; clear separation of implemented vs planned items.
- **Suitable Roles:** `technical-writer`, `reviewer`.
- **Verification Requirements:** Validate documented commands, schema fields, and file links against the codebase (`doc_validation`).
- **Expected Artifact Types:** `documentation`, `patch`, `log`.
