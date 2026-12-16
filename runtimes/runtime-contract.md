# Runtime contract

Every runtime implements the same logical operations and returns normalized output. Orchestration never depends on which runtime ran an execution.

| Operation | Meaning |
|---|---|
| discover | Is the runtime available, authorized, compatible with this agent/task? |
| initialize | Prepare an execution (working dir, env, session) |
| submit | Deliver the composed prompt |
| read_output | Collect output without altering the execution |
| status | Normalized state (below) |
| cancel | Request and, where supported, confirm termination |
| collect | Gather artifacts |
| capabilities | Report what this runtime can do (unknown if unsure) |

## Runtime selection (`runtime:` in config)
- `auto`: choose an eligible runtime from user authorization, explicit instructions, availability, agent compatibility and task needs. Headless is the default when Herdr isn't opted in.
- `headless`: direct CLI execution. If unavailable/incompatible, fail with a diagnostic.
- `herdr`: strict. Never fall back silently.

Fallback is allowed only in `auto`, to an authorized runtime that supports the agent and task, when no execution-state ambiguity makes it unsafe. Record the fallback in execution metadata.

## Normalized lifecycle distinctions
Keep these apart: process started, input submitted, agent working, agent completed, agent failed, blocked, state unknown. A started process does not prove the agent accepted the task; a zero exit code does not prove the work is correct.
