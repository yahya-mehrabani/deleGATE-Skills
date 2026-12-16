# CLI reference — `scripts/delegate`

Deterministic execution layer for the delegate Skill. POSIX sh, no
dependencies beyond `jq` (subset) and coreutils present on the host.

## Commands

| Command | Purpose |
| --- | --- |
| `validate-config` | Validate the merged configuration; prints warnings, never silently weakens the security floor. |
| `discover-agents` | List known agents with `installed` / `authorized` / `eligible` flags. |
| `agent-descriptor AGENT` | Capability descriptor for one agent (JSON). |
| `create-run --request TEXT` | Create a run; returns `{ok, run_id}`. |
| `add-task RUN --title T [--description D]` | Register a task (defaults: profile `implementation`, role `implementer`). |
| `task-set RUN TASK [--profile P] [--role R] [--acceptance A] [--depends-on a,b] [--isolation worktree\|shared] [--agent A] [--model M] [--effort E]` | Set task attributes. Repeatable; each CLI call takes at most 9 arguments (host argv limitation). |
| `create-execution RUN TASK AGENT [RUNTIME] [MODEL] [EFFORT]` | Create one execution; duplicate-checked (one ACTIVE execution per task). |
| `plan RUN` | Plan preview: tasks, dependencies, selection, isolation, risk. |
| `approve RUN --operation plan` | Record a plan approval (only after explicit user approval). |
| `run RUN [--redundant N]` | Execute the run to quiescence; optional redundant execution + adjudication. |
| `status RUN` | `{run_status, updated_at, tasks:{id:{status}}, executions:[...]}`. |
| `inspect RUN EXEC` | Read-only execution view incl. `process_alive_now`. |
| `cancel RUN EXEC` | Request cancellation (pid TERM -> KILL); terminal executions are rejected `invalid_state` (7). |
| `verify RUN TASK --description D [--source S]` | Record INDEPENDENT verification evidence (distinct from agent self-report). |
| `adjudicate RUN TASK` | Adjudicate redundant results: agreement -> accepted (review still required); disagreement -> task blocked. |
| `report RUN` | Consolidated run report (results, verifications, artifacts). |
| `resume RUN --mode inspect\|resume\|cancel\|abandon` | Recovery entry points; `abandon` preserves all state and artifacts. |
| `cleanup RUN [--force]` | Remove worktrees (state preserved); `--force` required when dirty. |
| `herdr-check` | Safe Herdr availability probe; never executes `herdr`. |
| `version` / `help` | Version JSON / usage text. |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | success |
| 1 | runtime/operational failure (e.g. `git_unavailable`, `herdr_unavailable`) |
| 2 | usage error |
| 5 | `duplicate_execution` |
| 6 | `not_found` |
| 7 | `invalid_state` (terminal-state violation, dependency cycle) |
| 9 | `plan_approval_required` |

All errors are single-line JSON on stdout:
`{"ok":false,"error":{"code":"...","message":"...","detail":null}}`.

## Host argv limitation

Top-level script arguments beyond the 9th arrive as empty strings on the
verification host. The CLI therefore caps every subcommand at 9 arguments and
splits attribute mutation into the repeatable `task-set` form. Functions are
unaffected; only top-level argv is.
