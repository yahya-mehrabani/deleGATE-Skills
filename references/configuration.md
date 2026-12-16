# Configuration

## Hierarchy (lowest to highest precedence)

1. Built-in defaults (`DLG_DEFAULTS_JSON` in `scripts/lib/config.sh`).
2. User-level `~/.agents/delegate.yaml` (optional).
3. Repository `.agents/delegate.yaml` (optional; repo root = nearest ancestor
   with `.agents/delegate.yaml` or `.git`, or `$DLG_REPO_ROOT`).

Merge is a deep JSON merge (`jq -s '.[0] * .[1] * .[2]'`). The repository
YAML must parse with the bundled YAML-subset parser
(`scripts/lib/yaml2json.awk`); parse failure is a hard `invalid_config`.

## Keys

```yaml
version: 1
runtime: auto            # auto | headless | herdr
agents:
  allow: [codex, claude] # absent = default discovery (supported+installed);
                         # mock test adapters NEVER default-authorized
execution:
  max_parallel: 3
  isolation: worktree    # worktree | shared
  timeout_seconds: 1800
delegation:
  default_mode: auto
  require_plan_approval: auto   # never | auto (high-risk only) | always
  require_confirmation_for_destructive_actions: true
security:
  environment_policy: allowlist
  repository_instructions: require_trust
  untrusted_agent_output: true
```

## Security floor (non-negotiable)

`environment_policy=allowlist`, `repository_instructions=require_trust`,
`untrusted_agent_output=true`,
`require_confirmation_for_destructive_actions=true` are re-applied after
merge. A repository/user value that tries to weaken them is reset and
reported as a warning by `validate-config` — it can never take effect.

## Validation

`delegate validate-config` checks: YAML parses, version present, agents.allow
entries are known agents, numeric fields are numeric (`max_parallel`), effort
values canonical, `require_plan_approval` in {never, auto, always}. Numeric
validation is `tr -d '0123456789'` residue based because the host glob
engine's negated character class `[!0-9]` matches digits.
