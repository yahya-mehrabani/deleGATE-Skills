# Herdr lifecycle monitoring and reconciliation

## Normalized states and their (non-)guarantees

| State | Meaning | NOT a guarantee of |
|---|---|---|
| `working` | pane is busy | eventual completion (needs timeout policy) |
| `idle` | pane accepts input | finished background jobs / subagents |
| `blocked` | needs approval or user input | — (must be surfaced to the user) |
| `done` | last foreground turn completed | background completion |
| `unknown` | status unreadable / pane gone | anything |

## Monitoring loop

1. Poll status via the validated read template (read-only commands only).
2. On `blocked`: report to the user; a pane blocked on approval is the USER's
   decision, not the orchestrator's.
3. On timeout: record the event, inspect state, then terminate per policy —
   never assume a submission failed just because a command errored.
4. Reconciliation after interruption: list panes from real output, match them
   to execution records by recorded pane id only; unmatched panes are the
   user's property — observe, don't touch.

## Cancellation

Staged as everywhere else: requested → accepted → termination initiated →
terminated → outcome unknown. Killing a pane's process is allowed; removing
the pane/session is a destructive operation requiring explicit permission.
