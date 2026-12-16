# State and recovery

State is independent of conversation context and stored in JSON/JSONL under:

```text
.agents/delegate/state/runs/<run-id>/
  manifest.json
  state.json
  events.jsonl
  plan.json
  tasks/<task-id>.json
  executions/<execution-id>.json
  approvals/<approval-id>.json
  processes/<execution-id>.json
  results/<execution-id>.json
  verifications/<execution-id>.json
  artifacts/
```

JSON updates are written to a sibling temporary file, fsynced, and atomically replaced. A per-Run OS advisory lock protects concurrent updates. Events are appended with fsync. Every Run, Task, Execution, Approval, Result, Verification and Artifact has a stable identifier and schema version.

## State machines

Run: `created → planned → running → completed|partial|failed|blocked|cancelled|abandoned` (with documented resume transitions from `partial`/`blocked`).

Task: `pending → ready → running → completed|failed|blocked|cancelled`.

Execution: `created → starting → submitted → running → completed|failed|blocked|timed_out|cancelled`, with additional `unknown` recovery state.

Invalid transitions fail. Terminal Tasks/Executions are not silently moved back to active states. An explicit selective restart creates a new Execution ID and preserves the earlier attempt.

## Recovery sequence

1. `delegate inspect --run-id <id>` reads the durable state and event history.
2. `delegate resume --run-id <id>` inspects process identity and reconciles persisted Results without starting new work.
3. Review any `unknown` Execution. A missing process record, ambiguous submission, PID reuse, or platform without trustworthy identity must not be interpreted as a safe retry.
4. Request cancellation when appropriate, then inspect/reconcile again.
5. Only after resolving prior execution state should the user authorize a selective restart with a reason.
6. `delegate abandon` preserves state and artifacts and refuses while active/ambiguous executions remain.

`restart-task` is conservative: it refuses if any prior Execution for the Task is active or ambiguous. A Run-level communication timeout does not prove that the provider never received the prompt.

## Cancellation

`cancel` writes a durable request marker. The running process supervisor observes it, records acceptance, initiates termination, escalates after the configured grace period, and records whether termination was confirmed or unknown. A cancellation request alone is not reported as successful termination.

## Limits

The process recovery identity check is strongest on Linux `/proc`. On platforms without an OS-provided identity that can verify PID reuse, Delegate avoids sending signals to an unverifiable process and returns `unknown`. No remote-runtime session reconciliation is currently available because Herdr execution is not implemented.
