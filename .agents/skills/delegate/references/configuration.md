# Configuration Reference

Primary: `<repo>/.agents/delegate.yaml`. User-level trusted overrides:
`~/.agents/delegate.yaml`. Both optional — conservative defaults apply.
Full JSON Schema: `schemas/config.schema.json`.

```yaml
version: 1

runtime: auto                # auto | headless | herdr (herdr needs opt-in below)

agents:
  allow: [codex, claude]     # authorization; empty = default discovery
  config:
    codex:                   # flexible: explicit model/effort allowlist
      models:
        - name: gpt-5.1-codex
          efforts: [medium, high]
      task_profiles:
        implementation: { model: gpt-5.1-codex, effort: high }
        code_review:    { model: gpt-5.1-codex, effort: high }
    claude:                  # fixed: single permitted pair
      model: claude-opus-4-5
      effort: high

execution:
  max_parallel: 3
  per_agent_concurrency: { codex: 2 }
  isolation: worktree        # worktree | shared
  timeout_seconds: 1800
  termination_grace_seconds: 10

delegation:
  default_mode: auto         # auto | single | parallel | redundant
  require_plan_approval: auto   # auto | true | false
  require_confirmation_for_destructive_actions: true   # FLOOR: cannot weaken

security:
  environment_policy: allowlist    # FLOOR at repo level
  environment_allowlist: []        # extra vars to inherit
  redaction: true
  repository_instructions: require_trust   # FLOOR: repo cannot self-trust
  untrusted_agent_output: true     # FLOOR: repo cannot disable

resources:
  run_timeout_seconds: 0           # 0 = unlimited
  max_output_bytes: 1048576
  max_summary_chars: 4000
  max_artifact_bytes: 10485760
  max_context_transfer_chars: 12000

nesting:                            # nested delegation: disabled by default
  enabled: false
  max_depth: 2
  max_descendant_concurrency: 2
  max_active_nested_runs: 3

runtimes:
  herdr:
    enabled: false                  # explicit opt-in REQUIRED
    control_current_session: false  # also requires HERDR_ENV=1
    command_templates: {}           # validated against `herdr --help` before use
```

## Semantics

- **`agents.allow`** — authorization. Missing = Default Discovery (all
  supported + installed). `agents.config` = permitted models/efforts; the
  model/effort combinations form an allowlist enforced at execution.
- **Validation** distinguishes warnings (agent authorized but not installed;
  credential-shaped env var allowlisted; herdr selected without opt-in) from
  fatal errors (unknown agent, unknown model, unsupported/incompatible
  effort, invalid runtime/isolation/concurrency).
- **Security floors**: repo-level config cannot set
  `environment_policy != allowlist`, `untrusted_agent_output: false`,
  disable destructive confirmation, or mark its own instructions trusted.
  Only the user-level file may change these — that is the trust boundary.

## Model/effort rules

- Canonical effort vocabulary: `minimal low medium high extra_high`; adapters
  map to CLI values (`extra_high → xhigh` for codex). Unmappable requests are
  errors — never silently substituted or dropped.
- Fixed vs flexible configuration is per agent; combining both is an error.
- Profile overrides must reference declared models and efforts within that
  model's declared list.
