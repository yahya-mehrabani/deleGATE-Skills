# Configuration reference (`.agents/delegate.yaml`)

Built-in defaults apply when the file is absent. `delegate validate-config` checks everything below and separates fatal errors from warnings.

```yaml
version: 1
runtime: auto                 # auto | headless | herdr
agents:
  allow: [codex, claude]      # omit => discover all supported+installed (still needs per-request authorization)
  config:
    codex:                    # flexible: an allowlist of model/effort pairs
      models:
        - {name: <model-a>, efforts: [medium, high, extra_high]}
        - {name: <model-b>, efforts: [low, medium, high]}
      task_profiles:          # optional per-profile pick
        implementation: {model: <model-a>, effort: high}
    claude:                   # fixed
      model: <model>
      effort: high
execution:
  max_parallel: 3
  isolation: worktree         # worktree | shared
  timeout_seconds: 1800
  kill_grace_seconds: 10
  per_agent_max: {}           # optional, e.g. {codex: 2}
delegation:
  default_mode: auto          # auto | single | parallel
  require_plan_approval: auto # auto | always | never
  require_confirmation_for_destructive_actions: true
security:
  environment_policy: allowlist
  env_allow: []               # extra variable names agents may inherit
  repository_instructions: require_trust
  untrusted_agent_output: true
herdr:
  enabled: false              # explicit opt-in
```
Model identifiers are whatever the agent's CLI accepts; the examples use placeholders on purpose. Validation checks effort names against the canonical vocabulary and, when an adapter exists, that the adapter can map them. It can't know which model names a CLI accepts, so a wrong name fails at run time; run a tiny read-only task first when you add one.

Advanced settings (raw CLI args, retry/recovery policy, retention, per-agent timeouts, context limits) belong in a separate advanced file, not here. Keep this file readable.
