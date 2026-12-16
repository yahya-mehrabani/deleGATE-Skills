# Headless runtime

Direct CLI execution, implemented by `scripts/delegate execute`. This is the only runtime implemented by the bundled script.

## What the CLI does for you
- Builds argv from the agent adapter (model/effort/permission args), never from free text.
- Starts the agent detached in its own process group, working directory = worktree (or repo root for shared/read-only), prompt on stdin (or argv per adapter), stdout+stderr to a raw log, exit code to an exit file.
- Records pid **and** process start time as identity; verifies both before any signal.
- Enforces timeout: record event -> inspect -> SIGTERM -> grace period -> SIGKILL (policy `execution.kill_grace_seconds`, default 10) -> preserve output.
- Reconciles on every `status`: exit file present -> completed/failed; process alive and identity matches -> running; process gone, no exit file -> `orphaned`.

## States
created -> starting (process spawned) -> submitted (stdin handed over / prompt in argv) -> running -> terminal. `starting` and `submitted` are recorded separately because a spawned process proves nothing about the agent.

## Limits
- Headless agents can't answer interactive permission prompts. A CLI waiting for input will hang until timeout; configure the adapter's permission mode up front, and treat a hang near the start as probably blocked.
- Process recovery works while the machine hasn't rebooted. After a reboot every active execution is `orphaned`; check worktrees for finished work before restarting.
