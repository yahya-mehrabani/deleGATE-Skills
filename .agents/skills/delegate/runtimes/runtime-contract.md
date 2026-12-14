# Runtime Contract

Every runtime implements the same logical operations; normalized outputs
follow common contracts so the scheduler never branches on runtime specifics.

| Operation | Semantics |
|---|---|
| `report_capabilities` | availability, background support, cancellation, notes |
| `available(config)` | opt-in and environment checks, executable discovery |
| `compatible_with(agent_capability)` | can this runtime run this agent |
| `start(...)` | launch an execution: argv via adapter, allowlisted env, cwd, logs |
| `poll(handle)` | current process/lifecycle state |
| `collect(handle)` | stdout/stderr text after exit |
| `cancel(handle, grace)` | staged termination: requested → initiated → terminated → outcome |
| `read logs` | per-execution stdout/stderr files under the run dir |

## Normalized lifecycle states

`working` (running) · `idle` · `blocked` · `done` · `unknown` for Herdr;
`created → starting → submitted → running → {completed, failed, timed_out,
blocked, cancelled}` for executions. Headless maps process exit codes onto
these; Herdr maps pane status onto these. Neither maps optimistic states onto
certainty: *idle/done does not prove background work finished; a submission
error does not prove the prompt was never submitted* (spec §6.4).

## Selection

`auto` → headless (herdr is never auto-selected). Strict selection never
falls back silently: unavailable/incompatible → explicit error with
actionable message. Fallback (auto only) is permitted only when the
alternative is authorized, compatible, and no state ambiguity makes fallback
unsafe; it is recorded in execution metadata (`selection_reason`).

Implementations: `runtimes/headless/runtime.md`, `runtimes/herdr/runtime.md`.
