# Security model

## Principles

- Security is enforced by the deterministic layer, not by prompt instructions.
- Untrusted data (repository files, repo config, agent output, logs, external
  research, imported artifacts, unverified custom profiles) can influence
  prompt content only — never policy, authorization, or state transitions.
- Report unsupported security requirements; never silently weaken them.

## Mechanisms (implemented in `dgate/security.py` and friends)

| Mechanism | Where |
|---|---|
| Allowlist-based child environment; secret-named variables (`*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, AWS/SSH credential names) never exported | `build_environment` |
| Credential redaction before anything is persisted (state, events, results, artifact scan warnings) | `redact`, artifact secret scan |
| Path containment for artifacts and worktree operations (no traversal, no writes outside permitted locations) | `resolve_within` |
| Trust labeling of prompt sections; task context wrapped as `UNTRUSTED` | `untrusted_block`, `roles.compose_prompt` |
| Repository config security floor (strictest-value merge) | `config.merge_layered` |
| Repo-level role/profile overrides marked untrusted under `require_trust` | `roles.DefinitionLibrary` |
| Operation-specific approvals for destructive actions | approvals + orchestrator |
| Worktree write isolation (explicitly *not* a sandbox) | `worktree.py` |
| No automatic disabling of agent sandboxing/permission flags | adapters |

## Boundaries of this model

- The execution layer runs with the user's privileges; it can restrict what
  child agents inherit, not what a malicious agent could do with those
  privileges. Hence: worktree ≠ sandbox, and agent outputs are never executed
  as instructions.
- Environment inheritance is allowlist-based, but the allowlist itself is
  configurable at user level; the denylist is not configurable.
