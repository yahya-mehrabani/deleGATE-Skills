# Configuration reference

Files, in load order (later overrides earlier unless the security floor
applies):

1. Built-in defaults (trusted).
2. `~/.delegate/config.yaml` — user level, **trusted**.
3. `.agents/delegate.yaml` (or `.agents/delegate.json`) — repository level,
   **untrusted**.

Repository configuration cannot weaken security-critical keys: boolean
protections (`security.untrusted_agent_output`,
`delegation.require_confirmation_for_destructive_actions`,
`verification.require_independent`) merge as true-wins; enum policies
(`security.environment_policy`, `security.repository_instructions`) clamp to
the strictest value. Fatal validation errors fail loudly (exit 3), never
silently degrade.

The parser is a stdlib YAML subset (`dgate/yamlmini.py`): nested maps, block
sequences, inline lists, quoted strings, comments, literal blocks. Anchors,
aliases, and flow collections spanning lines are rejected. JSON config is
accepted via `.agents/delegate.json` for full JSON syntax.

## Keys

| Key | Default | Meaning |
|---|---|---|
| `version` | `1` | Config schema version |
| `runtime` | `auto` | `auto` \| `headless` \| `herdr` |
| `agents.allow` | `null` | Authorization allowlist. `null` = Default Discovery (all supported + installed). Listed-but-uninstalled agents are simply never eligible. |
| `agents.config` | `{}` | Per-agent model/effort/profile config (see model-selection) |
| `agents.max_concurrency` | `{}` | Per-agent concurrent execution caps |
| `execution.max_parallel` | `3` | Global concurrent executions |
| `execution.isolation` | `worktree` | `worktree` \| `shared` |
| `execution.timeout_seconds` | `1800` | Per-execution timeout |
| `execution.termination_grace_seconds` | `10` | SIGTERM→SIGKILL grace |
| `execution.poll_interval_seconds` | `2` | Poll cadence |
| `delegation.default_mode` | `auto` | `auto` \| `single` \| `parallel` |
| `delegation.require_plan_approval` | `auto` | `auto` \| `always` \| `never` (floor applies) |
| `delegation.require_confirmation_for_destructive_actions` | `true` | Cannot be weakened by repo config |
| `delegation.nested.enabled` / `.max_depth` | `false` / `0` | Nested delegation (off by default) |
| `security.environment_policy` | `allowlist` | Only permitted value |
| `security.environment_allowlist` | `[]` | Extra env vars passed to agents |
| `security.repository_instructions` | `require_trust` | `require_trust` \| `allow` |
| `security.untrusted_agent_output` | `true` | Cannot be weakened by repo config |
| `security.allow_user_level_paths` | `["~/.delegate"]` | Writable user-level paths |
| `verification.require_independent` | `true` | Cannot be weakened by repo config |
| `verification.default_profiles` | implementation, bug_fix, refactoring | Profiles verified by default |
| `limits.max_output_bytes` | `1048576` | Per-stream capture cap (middle-truncated) |
| `limits.max_artifact_bytes` | `52428800` | Artifact size cap |
| `limits.transcript_retention` | `artifact` | Transcript retention policy |
| `limits.max_run_seconds` | `0` | Run-level cap (0 = none) |
| `limits.cost_budget` | `null` | Optional cost budget (estimate vs actual is always labeled) |
| `runtimes.herdr.*` | — | Herdr opt-in and templates (see runtime docs) |

Validate: `scripts/delegate validate-config` (exit 0 + diagnostics JSON).
