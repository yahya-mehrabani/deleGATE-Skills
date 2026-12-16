# Implementation decisions and assumptions

Significant decisions made while implementing the approved architecture, each
the smallest choice consistent with the spec.

| # | Decision | Rationale |
|---|---|---|
| 1 | Python 3 stdlib only; no PyYAML, no pytest | No third-party packages were available or approved; a stdlib YAML-subset parser (`yamlmini.py`) and `unittest` keep the layer portable. JSON config (`.agents/delegate.json`) is accepted for full JSON syntax. |
| 2 | Repo config accepted as `.agents/delegate.yaml` **or** `.agents/delegate.json` | Same semantics; JSON path avoids parser-subset limits for users who prefer JSON. |
| 3 | State excluded via `.git/info/exclude`, not a tracked `.gitignore` | A tracked `.gitignore` would itself dirty the tree and interfere with worktree integration checks. |
| 4 | `submitted → completed/failed` and `created → running` are legal execution transitions | Fast completions/startups observed between polls would otherwise be impossible to record honestly (spec 11.5 permits). |
| 5 | `cancelled → abandoned` is a legal run transition | Abandoning an already-cancelled run is meaningful (keep state, stop orchestrating); abandon never deletes anything. |
| 6 | Repo-modifying work is inferred from the task **profile** (implementation, bug_fix, refactoring, documentation, testing), overridable with `modifies_repo` | Isolation *preference* alone does not imply writes; read-only tasks must be able to share a directory. |
| 7 | Concurrent writers under `shared` isolation: second task **blocked** with `shared_directory_conflict` (scheduler survives) | Spec requires refusing co-writers without a coordination strategy; blocking keeps the run inspectable instead of crashing the scheduler. |
| 8 | Redundant mode exempts executions from the duplicate guard | Duplicate prevention targets accidental re-runs; redundant execution is an explicit, approval-gated fan-out. |
| 9 | Redundant fan-out requires plan approval under `auto` policy | Spec: approval before "substantial fan-out [and] redundant execution". |
| 10 | Reconciliation classification: no usable process record ⇒ `ambiguous` (not `orphaned`) | Without a process record we cannot know whether the prompt was submitted; conservative classification forbids auto-retry. |
| 11 | `resume` polls live executions once before leaving them running | Distinguishes "alive" from "exited while we watched" without violating inspect-before-modify (polling happens in resume, not inspect). |
| 12 | Cross-process headless polls cannot observe true exit codes | Only the spawning process holds the Popen handle; documented limitation, classified from captured output + process identity instead. |
| 13 | Zombie processes treated as exited | Zombies will never produce more output; `os.kill(pid, 0)` alone would misclassify them as alive. |
| 14 | Antigravity adapter is discovery-only and refuses to execute | No reliable public non-interactive CLI is documented; honest refusal beats invented flags. |
| 15 | Mock agent exists solely behind `DELEGATE_ENABLE_MOCK=1` | Enables real-process testing without a provider; invisible (and unauthorized) by default so it can never masquerade as an integration. |
| 16 | Herdr start/cancel behavior is strictly template-driven | No Herdr installation was available; inventing command syntax would violate "never invent IDs" and "use `herdr --help`". |
| 17 | Plan approval auto policy triggers on: high risk, redundant mode, >3 tasks, shared-write conflicts | Conservative, operation-specific reading of "substantial fan-out, redundant execution, or sensitive operations". |
| 18 (rev. 2026-12-14) | Worktrees are execution-scoped: `.agents/delegate/worktrees/<run>/<task>/<exec>` with branch `delegate/<run>/<task>/<exec>` (originally task-scoped; the revision fixes redundant executions of one task colliding on the same path/branch, proven under real concurrent opencode load) | Deterministic, traceable, keeps all delegate state out of the user's tree; execution scoping makes redundant execution safe. |
| 19 | Patch integration refuses when a target file changed since baseline | Preserves user modifications absolutely; conflicts surface, never auto-resolve. |
| 20 | No dedicated MCP server | Explicitly out of scope; runtime/adapter interfaces stay contract-shaped for a future MCP layer. |
