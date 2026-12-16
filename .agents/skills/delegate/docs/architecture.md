# Architecture overview

Delegate separates LLM-level reasoning from predictable local operations.

```text
User / Host Skill loader
        |
        v
 delegate/SKILL.md  -- intent, decomposition, roles, profiles,
        |                agent/model/runtime selection, evaluation,
        |                adjudication and synthesis
        v
 deterministic CLI (scripts/delegate)
        |
        +-- config and trust policy
        +-- versioned data contracts and JSON/JSONL State Store
        +-- DAG planner / bounded scheduler
        +-- Result, Verification and Artifact managers
        +-- Worktree lifecycle / recovery / process supervision
        |
        +-- Runtime contract
        |      +-- Headless (implemented)
        |      +-- Herdr (strict, fail-closed integration scaffold)
        |
        +-- Agent Adapter contract
               +-- Claude Code adapter
               +-- Codex adapter
               +-- OpenCode adapter
               +-- Gemini CLI adapter
               +-- Antigravity adapter
```

The Skill reasons about the user's request and interprets evidence. The deterministic layer performs configuration validation, executable discovery, authorization checks, scheduling, process lifecycle, state changes, locking, Worktrees, artifact collection, verification command execution, and recovery. Provider-specific command syntax is contained in adapters; runtime-specific operations are contained in runtime modules.

## Stable contracts

- Run, Task, Execution and approval records carry schema version `1.0`.
- Agent and Runtime capability records distinguish `supported`, `unsupported`, and `unknown`.
- Result and Verification are separate persisted objects.
- Artifact metadata traces every file to a Run, Task and Execution.
- An Execution ID is unique per attempt; a task/agent/instance/attempt key prevents duplicate creation.
- The Runtime and Adapter abstract contracts intentionally have no MCP dependency.

## Control-flow guarantees

- A task is scheduled only after dependencies are completed and accepted.
- A modifying task uses a separate Worktree by default.
- Global worker count and per-agent semaphores bound concurrent work.
- A missing independent verification does not produce acceptance.
- Redundant execution always requires adjudication; there is no majority-vote correctness rule.
- A timeout, broken prompt pipe, missing process record, or unverifiable PID can result in `unknown`, which is not retried automatically.
- Strict Headless/Herdr selection does not silently select the other runtime.

## Storage abstraction

The current storage backend is local JSON and JSONL. `JSONStateStore` is the storage boundary; a future implementation can replace it while retaining the Run/Task/Execution model and event/result contracts. No database, remote queue, broker, daemon, or MCP server is introduced.

## Key implementation decisions

1. **Capability probes are evidence-based.** Adapters use installed `--version` and `--help` output and emit only observed flags. CLI prompt behavior is considered supported only when its help establishes a non-interactive interface.
2. **No automatic agent authorization.** With no allowlist, all supported adapters are discovered, but a discovered executable is not authorized. Authorization is configured in trusted user settings or granted for one Run.
3. **Permission control is separate from Worktree isolation.** A repository-modifying CLI must demonstrate a safe permission profile, or use an explicit trusted user-level exception. Worktrees do not prevent access to other files, network, environment variables, or credentials.
4. **Repository custom content is untrusted.** Custom role/profile files override built-ins only after explicit repository trust.
5. **No speculative Herdr commands.** Herdr uses only `herdr --help` for discovery, is gated by explicit opt-in and `HERDR_ENV=1` in a current session, and refuses execution until its installed command contract and official Skill instructions have been verified.
6. **Costs stay unknown.** Provider pricing/usage interfaces are not probed or inferred. Reports never turn an estimate into measured spend.

## Further details

See `core/` for planning and execution semantics; `agents/adapter-contract.md` and `runtimes/runtime-contract.md` for extension points; `docs/security-model.md` for trust boundaries; and `schemas/` for versioned payload definitions.
