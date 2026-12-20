# Testing

Run the full suite from the skill directory:

```bash
cd .agents/skills/delegate
python3 -m pytest tests/ -q
```

**197 tests: 177 passed + 20 honest skips** in the consolidation
environment (pytest 9, Python 3.12, git available; no agent CLIs installed).
The suite is stdlib-only (`unittest` + pytest as runner); live-CLI classes
skip with an explicit message when their CLI is absent — a skip is reported
as skipped, never as passing.

## Coverage by area

| Area | File | Notes |
|---|---|---|
| Configuration & YAML subset | `tests/test_config.py` | layering, security floor, model/effort validation |
| State & persistence | `tests/test_state.py` | atomic writes, concurrency (threads), transitions, duplicate prevention, events |
| Locking & event log | `tests/test_locking_events.py` | atomic writes (no temp residue), cross-process flock contention + release proof, JSONL roundtrip, malformed-line tolerance (consolidation split modules) |
| Security | `tests/test_security.py` | env allowlist/denylist, redaction (incl. PEM), path containment, trust labels |
| Adapters | `tests/test_adapters.py` | registry, command construction, parsing, classification, antigravity refusal, instances |
| Runtimes | `tests/test_runtimes.py` | strict selection, Herdr fake-CLI contract (real-ID parsing, refusal to invent, submission uncertainty, conservative cancel, cleanup scoping), headless lifecycle |
| Orchestration | `tests/test_orchestration.py` | dependencies, parallel/per-agent limits, redundant execution-scoped worktrees, approvals, nested, recovery, canonical cancellation outcomes (§16.2) |
| Reporting | `tests/test_reporting.py` | full §17.2 Run-report field set, verification records, integration outcome/conflict events |
| Worktree | `tests/test_worktree.py` | lifecycle, user-change protection, patch/merge, conflicts, cleanup safety |
| Results, roles, prompts | `tests/test_results_roles.py` | result contract, verification recording, prompt order, overrides |
| **Consolidation regressions** | `tests/test_consolidation.py` | plan-hash stability/invalidation, risk levels, fail-closed per-run authorization, hash-bound approvals (denial outranks policy), run-budget enforcement, persisted adjudication, repository-config security floor |
| Real CLIs (integration) | `tests/test_real_clis.py` | real `opencode` discovery/parsing/E2E, real worktree execution, real concurrent redundant same-file execution; **8 skips** when CLIs absent |
| Live herdr session (integration) | `tests/test_herdr_live.py` | real headless herdr session: §6.4 guards, real pane lifecycle, agent in pane, teardown + orphan check; **12 skips** when herdr is absent |

## Real vs mocked — explicit ledger

- **Real**: all state, config, security, locking, worktree, orchestration,
  recovery, and consolidation-regression tests run against real files, real
  git repositories, and real OS processes (the `mock` agent is a
  deterministic local Python process, not a stubbed function).
- **Real provider integration** (from the vibe-code validation lineage,
  re-runnable here with the CLIs installed): `tests/test_real_clis.py` runs
  against the installed `opencode` CLI and its live provider — end-to-end
  execution, a repo-modifying execution inside a real git worktree, and two
  concurrent real executions of one task in execution-scoped worktrees
  modifying the same file. All classes skip honestly without the CLI.
- **Real herdr session integration**: `tests/test_herdr_live.py` starts a
  real headless herdr session (isolated test-owned config; never touches a
  user session, never runs bare `herdr`, never issues `herdr server stop`)
  and drives real panes. Skips honestly without herdr.
- **Mocked (fixtures only)**: Herdr runtime fake-CLI contract tests (scripted
  `herdr` executable emitting JSON) and adapter output parsing for claude,
  codex, gemini, antigravity (captured-output fixtures).
- **Implemented but not integration-tested**: claude/codex/gemini command
  construction against installed CLIs (no provider credentials in this
  environment); the Herdr pane runtime against a live server (fake-CLI
  contract tests only in this tree; the live-session suite is shipped and
  runs wherever herdr exists).
