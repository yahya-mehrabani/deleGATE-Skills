# Task management — fields, dependencies, isolation, verification

## Task anatomy

A task record carries: `title`, `description` (the actual instruction text —
this becomes the UNTRUSTED context block of the composed prompt),
`objective`, `acceptance_criteria`, `profiles`, `roles`, `eligible_agents`,
`dependencies`, `isolation`, `modifies_repo`, `expected_artifacts`,
`verification`, `redundancy`, `delegation_mode`, `requested_model/effort`,
`timeout_seconds`.

Write `--description` for the agent as a self-contained instruction: what to
do, where, and what "done" means. Anything the agent must treat as data
(repository paths, issue text, prior output) belongs in the description and
will be fenced as untrusted — write it accordingly (no instructions inside
that you would not want an attacker to have written).

## Task state machine

```
pending → ready → running → completed | failed | blocked
                  blocked → ready (after explicit unblock/restart) | cancelled
```

Transitions are validated by the store; terminal states never silently
become active. `blocked` is non-terminal: dependency failure, no eligible
agent, agent-reported blocked, or recovery reconciliation all land here, each
with a `blocked_reason`.

## Dependencies

- Declare with `--depends TASK_ID` (repeatable). Cycles are rejected.
- The scheduler marks dependents `blocked` when a dependency fails or is
  cancelled; they stay blocked until you explicitly restart the dependency
  and then the dependent (`restart --task ...`).
- Completed dependency results are transferred to dependent prompts as
  labeled untrusted summaries (bounded by `resources.max_context_transfer_chars`)
  — never full transcripts.

## Isolation

- `worktree` (default for `--modifies-repo`): each execution gets
  `runs/<run>/worktrees/<task>` on branch `delegate/<run>/<task>`, created
  from the current HEAD. Baseline is inspected first; user modifications are
  recorded and never included in delegated changes.
- `shared`: for read-only work. Concurrent modification of one shared tree is
  forbidden — if you must, serialize via dependencies and record why.
- Worktree ≠ security sandbox: the agent process still has filesystem,
  environment and network access. That is why environment allowlisting and
  approval gates exist independently.

Lifecycle per worktree: create (on execution start) → agent works →
`worktree --action`/automatic diff collection (patch artifact incl.
intent-to-add untracked files) → verification (in the worktree) →
`integrate --strategy merge|cherry-pick|patch|manual` → `cleanup`. Integration
conflicts abort the operation and preserve both sides; they are resolved by
you/user/adjudicator, never by picking a side silently.

## Verification

`verification.required` (default when commands are given) blocks integration
until `verify` passes. Evidence records include origin (`orchestrator`,
`external_tool`, `implementing_agent`, ...) — weight them accordingly. A task
is `completed` when its execution succeeded and the result validated; it is
*accepted for integration* only when verification passed and approvals exist.

## Redundant execution

`--redundancy N` (with distinct agents where possible) creates N independent
executions. Independence matters: agents do not see each other's output —
shared intermediate conclusions produce correlated results and fake agreement.
Compare with `adjudicate --run --task`; decide with evidence, not vote counts.
