# Task and Execution management

A Run is the durable container for one user request. A Task represents a logical unit of work. An Execution is one specific agent attempt for a Task. These identities must not be conflated.

Task lifecycle: `pending → ready → running → completed | blocked | failed | cancelled`. Execution lifecycle: `created → starting → submitted/running → completed | blocked | failed | timed_out | cancelled | unknown`. Recovery may reconcile an `unknown` Execution to an observed state. Terminal states are not silently reset; selective restart creates a new Execution ID and preserves prior attempts.

Tasks should include:

- `task_id`, `description`, `objective`
- `dependencies`
- `roles`, `profiles`
- optional `agents` array (repeated canonical IDs represent independent instances)
- `acceptance_criteria`, `expected_artifacts`
- `modifies_repository`, optional `isolation`
- optional `runtime`, `requested_model`, `requested_effort`, `timeout_seconds`
- `verification.commands`: arrays of executable argv arrays, never shell command strings

Task acceptance is separate from the agent's Result. A Task remains unaccepted when verification is inconclusive, and may be explicitly adjudicated by the Skill/user with an evidence-based reason.
