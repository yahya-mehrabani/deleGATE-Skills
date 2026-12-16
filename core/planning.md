# Planning

## Decompose
Split a request into tasks that one agent can finish and that can be checked on their own. Good boundaries: separate files/modules, separate concerns (implement vs test vs review), separate hypotheses (investigation). Bad boundaries: two tasks editing the same function, or a task whose acceptance depends on another's unfinished internals (make that a dependency).

Each task: `id`, `description`, `objective` (the outcome), `acceptance` (observable checks), `profile`, `role`, `agents` (eligible), `depends`, `isolation` (worktree | shared), `access` (write | read_only), expected artifacts, verification strategy.

Rules of thumb:
- Read-only work (review, research, investigation) can share the working tree; anything that writes gets a worktree.
- Independent verification is its own task with its own role (tester/reviewer), depending on the implementation task. Don't let the implementer grade itself.
- Prefer few well-specified tasks over many vague ones. Fan-out has a coordination cost: every extra task is another thing to verify and integrate.

## Pick a mode
- **single**: one clear task, one agent.
- **parallel**: independent tasks, run together up to `execution.max_parallel`.
- **redundant**: same task, several independent agents. Use for high-risk decisions, security review, architecture evaluation, alternative implementations, research validation. Do not share intermediate conclusions between redundant agents before they finish; shared reasoning produces correlated errors and fake consensus. Set `--mode redundant` on the task.
- **auto**: choose by risk and independence. Redundancy costs several times as much, so reserve it for decisions that are expensive to get wrong.

## Plan preview
Present this when approval is required (see SKILL.md step 3), as a compact table plus a few lines:

| Task | Role / profile | Agent · model · effort | Depends | Isolation | Verification |
|---|---|---|---|---|---|

Then: runtime, max concurrency, risk classification, approvals needed, expected artifacts, and any resource limit you can estimate (label estimates as estimates). Wait for an explicit yes. Revise on feedback instead of arguing.

## Risk classification
- **low**: read-only, single agent.
- **medium**: writes in isolated worktrees, parallelism <= 3.
- **high**: fan-out > 3, redundant execution, shared working tree writes, permission relaxations, integration into the user's branch, destructive cleanup.
High risk always needs approval.
