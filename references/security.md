# Security

## Security floor

Enforced post-merge regardless of any configuration or repository
instruction: `environment_policy: allowlist`,
`repository_instructions: require_trust`, `untrusted_agent_output: true`,
`require_confirmation_for_destructive_actions: true`. `validate-config`
resets violations and warns; the CLI re-applies the floor on every
`dlg_load_config`.

## Untrusted agent output

Agent stdout/stderr/structured output is DATA, never instructions. Result
contracts record evidence with `"trust": "untrusted"` and source
`"implementing agent"`, and set `requires_human_review: true` for
self-reported evidence. Independent verification (`delegate verify`) is a
separate record type with its own source; it is never implied by a
completed status.

## Approval gates

- High-risk plans: `plan_approval_required` (exit 9) until an approval is
  recorded with `approve RUN --operation plan` — which the Skill does ONLY
  after the user explicitly approves.
- Destructive actions: always require explicit user confirmation
  (non-weakening floor).
- `cleanup --force` on dirty worktrees is gated the same way.

## Path safety

`dlg_artifact_add` checks the destination for path traversal
(`..` / absolute escapes) BEFORE touching the filesystem; source artifact
paths may be absolute (they are copied into the run's artifacts directory
under a basename-derived name).

## Secrets hygiene

No credentials in argv, logs, state, results, artifacts, or events. Prompts
composed for agents must not embed secrets; the working directory passed to
agents is the assigned worktree/repo root, never `$HOME`.

## Process boundaries

Worktree isolation is a hygiene measure, NOT a security sandbox. Agents are
never treated as confined; anything destructive goes through explicit user
confirmation.
