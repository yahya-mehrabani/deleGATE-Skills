# Security model

## Principles

- Security is enforced by the deterministic layer, not by prompt instructions.
- Untrusted data (repository files, repo config, agent output, logs, external
  research, imported artifacts, unverified custom profiles) can influence
  prompt content only — never policy, authorization, or state transitions.
- **Fail closed**: absent configuration authorizes nothing; a missing or stale
  approval blocks; an unknown runtime state is never treated as success.
- Report unsupported security requirements; never silently weaken them.

## Mechanisms (implemented in `dgate/security.py` and friends)

| Mechanism | Where |
|---|---|
| Allowlist-based child environment; secret-named variables (`*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, AWS/SSH credential names) never exported — even if user-allowlisted | `build_environment` |
| Credential redaction before anything is persisted (state, events, results, artifact secret scan warnings) | `redact`, artifact secret scan |
| Path containment for artifacts and worktree operations (no traversal, no writes outside permitted locations) | `resolve_within` |
| Trust labeling of prompt sections; task context wrapped as `UNTRUSTED` | `untrusted_block`, `roles.compose_prompt` |
| **Repository-config allowlist floor**: only an allowlisted key subset is accepted from the repository layer; protected keys ignored with warning; numeric may only lower, enums only tighten | `config._apply_layer` |
| **Fail-closed agent authorization**: installation never authorizes; per-run `agent_authorization` approval records | `orchestrator._enforce_agent_authorization`, `approval.py` |
| **Hash-bound plan approval**: approvals bound to `planning.plan_hash`; material plan modification invalidates them; denial outranks policy | `approval.require_plan_approval` |
| Operation-specific approvals for destructive actions (integration is `worktree_integration`; one operation never authorizes another) | `approval.require_operation_approval`, CLI worktree integrate |
| Repo-level role/profile overrides marked untrusted under `require_trust` | `roles.DefinitionLibrary` |
| Worktree write isolation (explicitly *not* a sandbox) | `worktree.py` |
| No automatic disabling of agent sandboxing/permission flags | adapters |

## Consolidation-specific hardening

These close defects verified in the source branches during Phase 0
(see repo-root `docs/consolidation-assessment.md`):

1. Authorization no longer fail-open (`if allow and ...` is gone): an absent
   or empty allowlist authorizes **nothing**.
2. `require_plan_approval: auto` evaluates risk and gates; it never returns
   early (zed A-02 defect). A stale approval whose `plan_hash` no longer
   matches is invalid; an explicit denial outranks every policy.
3. Repository configuration can no longer set `agents.allow`, `runtimes.*`,
   approval policy, nested delegation, or limits (vibe-code finding 2).
4. Herdr command templates executed via `sh -c` were removed entirely; the
   Herdr runtime is argv-only (defect vibe-code #4).

## Boundaries of this model

- The execution layer runs with the user's privileges; it can restrict what
  child agents inherit, not what a malicious agent could do with those
  privileges. Hence: worktree ≠ sandbox, and agent outputs are never executed
  as instructions.
- Environment inheritance is allowlist-based, but the allowlist itself is
  configurable at user level; the denylist is not configurable.
