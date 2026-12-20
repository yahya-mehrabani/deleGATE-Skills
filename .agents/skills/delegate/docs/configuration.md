# Configuration reference

Files, in load order (later overrides earlier unless the security floor
applies):

1. Built-in defaults (trusted).
2. `~/.delegate/config.yaml` — user level, **trusted**.
3. `.agents/delegate.yaml` (or `.agents/delegate.json`) — repository level,
   **untrusted**.

## Repository security floor (consolidation hardening)

Repository configuration may only set an **allowlisted subset** of keys:
`runtime` (limited to `auto`/`headless` — never `herdr`), `agents.config`,
`execution.max_parallel`, `execution.timeout_seconds`,
`execution.isolation`, `execution.poll_interval_seconds`, and
`verification.default_profiles`. Everything else it attempts is **ignored
with a warning** — a repository can never grant agent authorization
(`agents.allow`), opt into Herdr (`runtimes.*`), weaken approval policy,
enable nested delegation, or raise limits. Numeric repo overrides may only
**lower** a limit; enum values may only **tighten** it.

Malformed values are errors in **any** layer (fail loudly, exit 3); a
well-formed but weaker value from the repository layer is ignored with a
warning, never adopted. This closes the audit finding that repo config could
override trust-sensitive settings.

The parser is a stdlib YAML subset (`dgate/yamlmini.py`): nested maps, block
sequences, inline lists, quoted strings, comments, literal blocks. Anchors,
aliases, and duplicate keys are rejected. JSON config is accepted via
`.agents/delegate.json`.

## Keys

| Key | Default | Meaning |
|---|---|---|
| `version` | `1` | Config schema version |
| `runtime` | `auto` | `auto` \| `headless` \| `herdr` (repo: auto/headless only) |
| `agents.allow` | `null` | Authorization allowlist. **`null` authorizes nothing** (fail closed): discovery reports agents, execution refuses until each agent is authorized per run (`authorize-agent`) or listed here. |
| `agents.config` | `{}` | Per-agent model/effort/profile config (repo may set) |
| `agents.max_concurrency` | `{}` | Per-agent concurrent execution caps |
| `execution.max_parallel` | `3` | Global concurrent executions |
| `execution.isolation` | `worktree` | `worktree` \| `shared` |
| `execution.timeout_seconds` | `1800` | Per-execution timeout |
| `execution.termination_grace_seconds` | `10` | SIGTERM→SIGKILL grace |
| `execution.poll_interval_seconds` | `2` | Poll cadence |
| `delegation.default_mode` | `auto` | `auto` \| `single` \| `parallel` |
| `delegation.require_plan_approval` | `auto` | `auto` \| `always` \| `never`; `auto` evaluates plan risk and requires approval for medium+ risk — it never silently skips the gate. A recorded **denial** blocks execution under every policy. |
| `delegation.require_confirmation_for_destructive_actions` | `true` | Cannot be weakened by repo config |
| `delegation.nested.enabled` / `.max_depth` | `false` / `0` | Nested delegation (off by default; repo cannot enable) |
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
| `limits.max_run_seconds` | `0` | Run-level cap; when exceeded, active executions are cancelled and the run fails `budget_exceeded` (event `run_budget_exceeded` recorded) |
| `limits.cost_budget` | `null` | Optional cost budget — always an estimate; no provider billing data exists |
| `runtimes.herdr.authorized` | `false` | Herdr opt-in — **user level only** |

Validate: `scripts/delegate validate-config` (exit 0 + diagnostics JSON).
