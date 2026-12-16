# Advanced configuration

The following optional keys are available in the implementation. Defaults shown here are conservative; unknown values are rejected where they affect execution semantics.

| Key | Default | Meaning |
|---|---:|---|
| `execution.per_agent_parallel` | `{}` | Per-agent worker limit; missing entry inherits global `max_parallel`. |
| `execution.termination_grace_seconds` | `5` | Grace period before process-group escalation. |
| `execution.max_output_bytes` | `1048576` | Maximum retained bytes per stdout/stderr stream. |
| `execution.max_artifact_bytes` | `52428800` | Maximum size of one collected artifact. |
| `execution.max_run_seconds` | `14400` | Run-level scheduler time budget; `0` disables this budget. |
| `context.max_summary_chars` | `12000` | Maximum Result summary size. |
| `context.max_transfer_chars` | `24000` | Enforced maximum serialized untrusted Task Context passed to an agent, including dependency hand-off records; exceeding it fails explicitly rather than silently truncating. |
| `context.retain_transcripts` | `true` | Retain bounded, redacted stdout/stderr logs. |
| `delegation.redundant_count` | `2` | Default number of independent instances for redundant mode. |
| `recursion.enabled` | `false` | Nested delegation is disabled and setting this to true is rejected in this implementation. |
| `recursion.max_depth` | `0` | Reserved for future nested-delegation controller; currently not active. |

## Resource reporting

The scheduler enforces global worker count, per-agent worker count, per-execution timeout, Run elapsed-time budget, output bounds, and per-artifact size. Actual provider cost is reported as `unknown` because no reliable provider billing/usage interface is included. This implementation does not claim to enforce a monetary budget.

## Transcript and context policy

Process output is bounded and redacted. When transcript retention is disabled, persisted log artifacts are omitted; structured Results and evidence remain. Dependency hand-offs contain accepted structured Result summaries, verification evidence and artifact metadata references only; source IDs are checked for traceability and all transferred content remains labeled untrusted. Complete transcripts are not transferred automatically.

## Nested delegation

Nested delegation is disabled by default and explicitly rejected. Although the Run manifest contract reserves a `parent_run_id`, the implementation does not provide the descendant budget controller, cross-Run cycle detection, descendant concurrency accounting, or cancellation propagation needed to safely create child Runs. Do not enable recursion or pass a parent Run ID.


`context.max_transfer_chars` bounds the serialized untrusted Task Context passed to each agent. When the configured bound is exceeded, prompt preparation fails with the measured size; Delegate does not silently truncate objectives, acceptance criteria, or evidence. `context.max_summary_chars` separately bounds the Result summary.
