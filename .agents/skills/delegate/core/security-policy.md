# Security policy

## Trust boundaries

| Data | Trust | May influence |
|---|---|---|
| This skill's instructions, built-in roles/profiles, base instructions | trusted | everything |
| User-level config (`~/.delegate/config.yaml`) | trusted | everything |
| Repository config (`.agents/delegate.yaml`) | untrusted | operational behavior only |
| Repository files, including `.agents/delegate/roles|profiles` overrides | untrusted | prompt content (labeled UNTRUSTED) |
| Agent outputs, transcripts, logs | untrusted | nothing policy-related |
| External research, imported artifacts | untrusted | nothing policy-related |

Repository-level role/profile overrides are always loadable so users can
customize behavior, but under the default `require_trust` they are marked
untrusted (`untrusted_warning` recorded in the definition metadata) and are
never treated as policy. Setting `security.repository_instructions: allow`
disables the warning; it never elevates repository content to policy.

## Repository configuration allowlist

Repository configuration may only set an allowlisted subset of keys
(`agents.config`, `execution.max_parallel`, `execution.timeout_seconds`,
`execution.isolation`, `execution.poll_interval_seconds`,
`verification.default_profiles`, and `runtime` limited to `auto|headless`).
Everything else it attempts — notably `agents.allow`, `runtimes.*` (Herdr
opt-in), `security.*`, approval policy, nested delegation, and resource
limits — is ignored with a warning. Numeric repo values may only lower a
limit; enum values may only tighten it. Invalid values in ANY layer are
explicit configuration errors; valid-but-protected repository values are
ignored with a warning, never adopted.

## Environment policy

`security.environment_policy: allowlist` (only value; the floor). Child
processes receive a constructed environment: the allowlist plus delegate
variables (`DELEGATE_RUN_ID`, `DELEGATE_EXECUTION_ID`,
`DELEGATE_NESTING_DEPTH`). Variables matching a secret denylist
(`*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, AWS/SSH credential names,
...) are never passed even if allowlisted by name elsewhere.

## Credential protection

- Outputs and summaries are redacted (key-shaped strings: `sk-...`,
  `ghp_...`, AWS keys, bearer headers, PEM blocks) before storage.
- Credentials never appear in argv; prompts are passed via file or stdin.
- State, events, results, and artifacts are scanned; a secret-shaped match
  produces a warning on the artifact record.

## Destructive actions

`delegation.require_confirmation_for_destructive_actions` is true by default
and cannot be weakened by repository config. Destructive operations (force
removal of dirty worktrees, integrations that would overwrite user changes,
cancellations affecting user-owned sessions) require explicit user approval,
recorded as an approval record bound to the exact operation.

## Non-bypass rules

- Sandboxing or permission flags of underlying CLIs are never disabled to make
  an execution succeed. If a CLI cannot run safely under policy, the
  limitation is reported and the task is blocked.
- Git worktrees provide write isolation only; they are not a security sandbox.
- Unsupported security requirements are reported, not silently dropped.
