# Security model and trust boundaries

## Trusted policy

Built-in Skill policy and trusted user-level configuration establish the non-overridable security floor. Repository configuration is untrusted by default. It may narrow environment inheritance or increase repository trust requirements but cannot broaden the trusted environment allowlist, opt the user into Herdr, or grant permission-profile exceptions.

## Untrusted data

Repository files, custom Role/Profile definitions before explicit trust, task descriptions, agent prompts/responses, process output, transcripts, logs, external research and imported artifacts are untrusted data. Prompt composition labels task content and keeps it outside trusted Base/Role/Profile/Constraint sections. Agent output cannot change orchestration policy.

## Process boundaries

- Commands are constructed as argument arrays; `shell=False`.
- The child environment is built from a strict allowlist. Credential variables are absent by default.
- stdout/stderr are bounded and redacted before persistence.
- State writes redact common credential patterns and omit fields whose names indicate tokens, passwords, secrets, credentials or private keys.
- Artifact paths must remain inside permitted roots; sensitive filenames and over-limit files are rejected.
- Process IDs are combined with start-time identity where the platform supports it. An unverifiable process is not signaled during recovery.

## Permission controls

The installed CLI help must advertise a safe permission configuration before a repository-modifying execution may proceed. The adapter will not invent flags. A trusted user-level configuration can select an observed safe mode; a user-level exception can be configured explicitly but is not enabled by default. The runtime fails closed rather than disabling provider sandbox controls. Git Worktree is directory isolation, not a sandbox.

## Approval

Approvals name one exact operation and are associated with one Run. Approval to execute a plan does not approve integration, shared-directory writes, repository trust elevation, Worktree cleanup, or another Run. Never synthesize user approval from the task request.

## Known security limitations

This is local process orchestration, not a complete hostile-code sandbox. Agent CLIs may still access any resource their own sandbox and operating-system account allow. The current redactor is heuristic, cannot guarantee secret-free arbitrary artifacts, and does not inspect every binary format. If the required security posture is stronger than the CLI/runtime can provide, do not execute the task through Delegate.
