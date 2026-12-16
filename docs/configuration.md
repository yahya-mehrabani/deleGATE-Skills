# Configuration

Optional. Without it: auto runtime, worktrees, 3 parallel, 30 minute timeout, and agents you did not name need approval.

- User level (trusted): `~/.agents/delegate.yaml` or `.json` (`$DELEGATE_CONFIG` overrides the path).
- Repository level: `.agents/delegate.yaml`, restricted until trusted (`delegate trust`).

Start from `examples/delegate.yaml`. Check with `delegate validate-config`; show the effective result with `delegate config`.

| Key | Default | Meaning |
|---|---|---|
| `runtime` | auto | auto, headless, herdr |
| `agents.allow` | unset | Authorized agents: codex, claude, opencode, agy |
| `agents.config.<id>.model` + `effort` | CLI default | Fixed model |
| `agents.config.<id>.models[]` | | Allowed models, each with `efforts` |
| `agents.config.<id>.task_profiles.<profile>` | | Preferred model and effort per task type |
| `execution.max_parallel` | 3 | Concurrent executions |
| `execution.isolation` | worktree | worktree or shared (for modifying tasks) |
| `execution.timeout_seconds` | 1800 | Upper bound per execution |
| `delegation.require_plan_approval` | auto | auto, always, never |
| `security.environment_policy` | allowlist | allowlist or inherit |

The YAML reader supports a subset (maps, lists, inline lists, scalars, block text). Anchors and multi-document files are not supported; use JSON if in doubt.

Custom roles and profiles: Markdown with `name` and `description` frontmatter (profiles also `modifies: true|false`) in `~/.agents/delegate/roles|profiles/`, or `<repo>/.agents/delegate/roles|profiles/` (used only when the repository is trusted). Later layers replace earlier ones by name, and skill updates do not touch them.
