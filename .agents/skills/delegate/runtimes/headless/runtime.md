# Headless Runtime

Headless is direct local CLI process execution and works independently of Herdr. The runtime receives a provider-neutral Adapter Invocation, builds a minimal allowlisted environment, starts a process without a shell, tracks OS process identity, bounds stdout/stderr, enforces timeout/cancellation, redacts output, and records the result.

Adapters probe only executable `--version` and safe `--help` commands. Flags are emitted only when observed in the installed help. Prompt, structured-output, model, effort, authentication, and permission capabilities remain `unknown` unless established. Modifying tasks require a verified safe configured permission mode or an explicit trusted user-level policy exception; Git Worktree alone is not sufficient.

On Linux, process identity is checked using `/proc/<pid>/stat` start ticks before treating a PID as the recorded process. On platforms without a strong identity check, a live PID is not killed during recovery; it is marked `unknown` for manual reconciliation.
