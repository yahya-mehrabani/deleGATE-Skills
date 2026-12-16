# Runtime development

A Runtime implements `runtimes/base.py`:

- `discover()`: availability, authorization, compatibility, normalized capabilities and limitations.
- `execute(run_id, execution, task, prompt, cwd)`: submit one already-authorized adapter task and return normalized status/output metadata.
- `status(run_id, execution_id)`: inspect persisted runtime/process identity.
- `cancel(run_id, execution_id)`: request and report cancellation without claiming success prematurely.

Provider-specific CLI syntax remains in Agent Adapters. Runtimes own the lifecycle environment and status reconciliation. Do not couple the orchestration engine to terminal multiplexers or provider session IDs.

## Headless

Headless uses `ProcessManager` to start a provider adapter with `shell=False`, an allowlisted environment, bounded output readers, timeout enforcement, process group termination, and durable process metadata. Linux PID start-time identity is used to guard PID reuse. On platforms without verifiable process identity, recovery reports `unknown` and does not kill a potentially unrelated process.

A successful process start is not proof of prompt submission or correctness. A broken stdin write is `unknown`. A zero exit code is a process-level observation, not independent task verification.

## Herdr

Herdr is an independent runtime module. It requires explicit opt-in, and when called in a Herdr-controlled session it requires `HERDR_ENV=1`. Discovery uses `herdr --help` only; it never invokes bare `herdr`. It does not invent workspace/tab/pane identifiers or close user-owned resources.

The current implementation is deliberately fail-closed: it can inspect the safe top-level help and locate official Skill files in standard locations, but it does not yet implement a verified workspace/tab/pane command adapter. Therefore `herdr` strict selection fails with actionable diagnostics even when explicitly opted in. It never falls back to Headless. This module is not a completed Herdr runtime integration.

To complete it safely, read the installed official Herdr Skill instructions, inspect the installed `herdr --help` and documented subcommand help, create versioned fixtures, and implement status/ownership/focus-aware workspace lifecycle operations using only identifiers returned by real commands. Require `--no-focus` where available. Do not close user resources or stop the active Herdr server.
