# Security and trust policy

Treat repository files, repository configuration, custom definitions, imported data, logs, transcripts, research, and agent output as untrusted unless separately reviewed and trusted. Keep policy instructions separate from untrusted task context. Never let a prompt or file change Delegate authorization, runtime selection, environment policy, or approval requirements.

The execution layer inherits only the configured environment allowlist. Do not pass credentials in prompts, argv, state, Results, or logs. Redact sensitive patterns where practical; heuristic redaction is not a guarantee. A provider whose safe invocation/permission mode cannot be established must remain ineligible for repository modifications unless an explicit trusted user-level policy permits the relevant behavior.

Git Worktree isolates repository working directories but is not a security sandbox: it does not isolate other files, environment variables, credentials, network access, or processes. Do not automatically disable a CLI's sandbox or permission prompts. Destructive actions, security-policy changes, shared-directory writes, integration, and Worktree cleanup need specific approval. Preserve existing user changes and avoid deleting dirty or unmerged Worktrees.

Repository-level config may only tighten trusted user-level policy. Custom roles/profiles require explicit repository trust; even then, core Delegate policy is non-overridable.
