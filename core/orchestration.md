# Orchestration

| Yours (judgement) | The scripts' (determinism) |
|---|---|
| Understand the request, decide whether to delegate | Validate configuration and plans |
| Decompose, pick profiles, roles, agents, models | Resolve choices against policy, compute approval gates |
| Ask the user for approval | Record it, refuse to run without it |
| Evaluate evidence, settle conflicts, synthesise | Schedule, isolate, run, time out, collect, verify, persist |

Flow: discover → plan → approve → execute → evaluate → (add tasks) → integrate → report → clean up.

A run can stop with status `waiting`. That is normal: something needs you (review a result) or the user (approve, answer a dialog, decide on a conflict). `status` lists each item under `needs_attention`. After acting, run `execute` again.

Keep your own context small. Work from `results`, open an artifact only when you need to settle a question, and do not paste transcripts into later tasks: dependencies already receive the earlier task's structured result, bounded by `limits.context_transfer_chars`.
