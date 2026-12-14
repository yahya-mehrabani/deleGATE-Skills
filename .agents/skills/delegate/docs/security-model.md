# Security Model

## Trust boundaries

| Content | Default trust | Consequence |
|---|---|---|
| Skill instructions, core/*.md | trusted | define policy |
| User-level config (~/.agents) | trusted | may relax floors deliberately |
| Repo config (.agents/delegate.yaml) | untrusted | cannot weaken floors; loader enforces |
| Repo-defined roles/profiles | untrusted | fenced in prompts; require review |
| Repository files / task context | untrusted | fenced with UNTRUSTED markers |
| Agent output, transcripts, logs | untrusted | never promoted to policy |
| External research, imported artifacts | untrusted | labeled on transfer |

## Prompt-injection defense (structural)

`prompt.py` composes trusted instruction blocks and fences all untrusted
content between explicit `UNTRUSTED DATA BEGIN/END` markers with provenance
labels. Inter-agent context transfers are labeled "AGENT-GENERATED, UNTRUSTED"
and bounded (`resources.max_context_transfer_chars`). Agent output can never
modify policy, approvals, or the task graph — it is data.

## Environment restrictions

Children inherit ONLY allowlisted variables (`security.environment_policy:
allowlist`, default allowlist in `redact.py`). Credential-shaped variable
names are excluded even under `inherit` and flagged if explicitly allowlisted.

## Credential protection

Pattern-based redaction on persisted text (state, logs, artifacts): OpenAI/
Anthropic/GitHub/AWS/Slack tokens, JWTs, bearer headers, key=value secrets,
private-key blocks. Secrets never enter results; artifacts carry trust
classification; `sha256` + size recorded for integrity.

## Approval gates

`delegation.require_confirmation_for_destructive_actions: true` is a floor.
Recorded approvals (one operation each): plan approval bound to plan hash;
`destructive:integrate:<task>`; `destructive:cleanup:<task>`; force variants.
No permission-bypass/sandbox-disabling CLI flags are ever set by adapters.

## Worktree ≠ sandbox

Worktrees isolate working directories only — not filesystem, env, network, or
processes. Host sandboxing (where available) is complementary; Delegate never
claims sandbox guarantees it does not enforce.

## Reporting over bypassing

If a CLI cannot execute a task under the configured policy (e.g. adapter
cannot apply an effort, cannot run headless), Delegate reports the limitation
and stops — weakening policy to make something run is a violation, not a fix.
