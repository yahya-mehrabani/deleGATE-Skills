# Headless runtime

Runs the CLI non-interactively in its own process group, with the prompt on stdin (on the command line for `agy`).

- Identity is PID + start time + boot id, so a reused PID is never mistaken for the agent.
- Output is read live into redacted logs, capped by `limits.output_bytes` (the tail is kept and truncation announced).
- Timeout or cancel: SIGTERM to the group, `grace_seconds`, then SIGKILL. Leftover background processes are stopped after the agent exits. A process that deliberately detaches into a new session escapes this.
- A detached supervisor owns each execution, so it finishes and records its outcome even if your session ends.
