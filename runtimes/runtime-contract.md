# Runtime contract

A runtime (`scripts/delegate_lib/runtimes/`) implements `available`, `capabilities`, `initialize`, `submit`, `status`, `cancel` and `collect`; `base.Runtime.run` provides the shared loop with timeout and cancellation. `status` returns `working`, `blocked`, `done` or `lost`.

Rules every runtime keeps:
- Raise `StartupError` only if no input can have reached an agent. Only then may `auto` fall back, and the fallback is recorded on the execution.
- A started process does not prove the task was accepted; exit 0 or an idle screen does not prove it is correct or finished.
- Report `cancelled` only when termination was observed; otherwise the outcome is unknown.
- Never retry an uncertain submission.

Selection: `headless` and `herdr` are strict. `auto` uses Herdr only when the user opted in and `HERDR_ENV=1`, else headless.
