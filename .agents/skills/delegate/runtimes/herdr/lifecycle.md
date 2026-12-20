# Herdr lifecycle and reconciliation

## Start

1. Verify opt-in (`runtimes.herdr.authorized`) and, for current-session
   control, `HERDR_ENV=1`. Otherwise refuse with the exact missing step.
2. Resolve the user-configured start template. Refuse if absent — never
   invent a pane/workspace ID.
3. Execute via the template; record returned real IDs on the execution.

## Poll

1. Run the configured status command (template-driven).
2. Classify conservatively: only explicit evidence maps to a state;
   `idle`/unrecognized → `unknown` (never assumed finished).
3. Persist normalized state via the shared contract.

## Cancel

1. Without a configured cancel template, return outcome `unknown` — never
   signal arbitrary panes or stop the main server.
2. With a template, apply it and report
   `termination_initiated`/`terminated`/`unknown` honestly.

## Reconciliation

After an interruption, Herdr executions are reconciled by polling the runtime
(see `delegate resume --mode inspect`): runtime-reported terminal states are
finalizable; live sessions are left running; anything unclassifiable stays
`ambiguous` and is never retried automatically. User-owned panes are never
closed during reconciliation.
