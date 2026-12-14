# State and Recovery

Full reference: `../references/state-and-recovery.md`.

- Layout, atomicity, locking, event log, state machines: see reference.
- Recovery modes: resume (reconcile + report), selective restart (new
  execution id), cancel (staged), abandon (artifacts preserved), inspect.
- Rule zero: ambiguous executions are never retried automatically, and a
  timeout is never treated as proof that a prompt was never submitted.
- External run-level cancellation is honored at every point: `delegate cancel`
  during engine startup (before any execution record exists) marks the run
  cancelled, and the engine checks run status at the top of every loop
  iteration and immediately before each spawn — it stops, cancels unlaunched
  tasks, and never overwrites the cancelled status at finalize (regression
  tests: `test_external_run_cancellation_honored_during_launch`,
  `test_e2e_cancellation` polls for an active execution instead of a fixed
  sleep).
