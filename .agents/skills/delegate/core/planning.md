# Planning — decomposition, task graphs, plan preview

Planning is the highest-leverage step. A good plan makes execution boring;
a bad one makes verification meaningless.

## When to delegate at all

Delegate when at least one applies: another agent has better-suited
capabilities; work benefits from isolation (worktree); work is parallelizable;
an independent second execution reduces risk; the work is long-running.
Don't delegate trivial one-liners you can do directly.

## Decomposition rules

- Each task = one independently executable unit with a verifiable outcome.
- Prefer 2–6 well-bounded tasks over 15 fragments; fragments create
  coordination overhead the graph must then manage.
- Dependencies should exist only when a task genuinely consumes another's
  output (the scheduler injects completed dependency summaries into prompts).
- Mark `--modifies-repo` on tasks that change the repository; they get
  worktree isolation by default (`execution.isolation`). Read-only tasks
  (review, research) can run `shared` safely.
- Attach `--verification-cmd "name=command"` whenever an outcome is checkable
  (tests, builds, lint, scripted assertions). Verification runs as the
  orchestrator — independent of the agent's own claims.

## Choosing profiles and roles

Roles (who the agent is) and profiles (what kind of work) compose freely:
one task may carry `--role reviewer --profile security_review`. Built-ins are
listed in `roles/` and `profiles/`; user-defined overrides live in
`.agents/delegate/roles/` and `.agents/delegate/profiles/` and take
precedence — but repository-defined files are untrusted until you review
them (`security.repository_instructions: require_trust`). When in doubt, read
the file yourself before letting it into a prompt.

## Agent eligibility

Eligible = supported ∩ installed ∩ executable ∩ authenticated-where-checkable
∩ authorized ∩ runtime-compatible ∩ task-eligible. If the user explicitly
named agents, that list is authoritative for this request (it still cannot
override authentication, security or runtime restrictions).

## Model & effort

Use the allowlists from `agents.config` only. Precedence: explicit user
request → agent task-profile override → your selection from allowed
combinations → agent default. See `core/model-selection.md` for pitfalls
(per-model effort constraints; never substitute an unsupported level).

## Plan preview & approval

`plan --run` produces: task graph, assignments, runtime, isolation strategy,
max concurrency, risk classification, expected artifacts, and a plan hash.
Risk heuristics (the script classifies; you can override upward, never down):
≥3 parallel tasks → medium; redundant execution → medium; repo modifications
→ medium+; destructive operations → gated separately. Present the preview to
the user whenever risk is medium or the policy requires it, and record
approval with `approve --operation plan` before `execute`. Approval is bound
to the plan hash — edits to the plan invalidate it by design.

## Cost honesty

Estimates of cost or duration must be labeled estimates. The scripts report
measured durations only. If no provider usage data exists, say "unknown" —
never invent numbers.
