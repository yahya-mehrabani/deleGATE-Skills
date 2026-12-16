# Testing

Run the full suite from the repository root:

```bash
python3 -m unittest discover -s tests -t .
```

143 tests, stdlib `unittest` only (no external dependencies).

**Validated on 2026-12-14 with: opencode 1.19.6, herdr 0.9.5, git 2.47.3,
Python 3.12.14.** With the CLIs installed: 143 tests, 0 failures, 0 skips.
With no agent CLIs installed (CI mode): 132 run + 11 honest skips. A
requirement-by-requirement conformance audit (task brief §1–§27, TECH.V2
§23/§24) is maintained in [conformance-audit.md](conformance-audit.md).

## Coverage by area

| Area | File | Notes |
|---|---|---|
| Configuration & YAML subset | `tests/test_config.py` | layering, security floor, model/effort validation |
| State & persistence | `tests/test_state.py` | atomic writes, concurrency (threads), transitions, duplicate prevention, events |
| Security | `tests/test_security.py` | env allowlist, redaction, path containment, trust labels |
| Adapters | `tests/test_adapters.py` | registry, command construction, parsing, classification, antigravity refusal, instances |
| Runtimes | `tests/test_runtimes.py` | selection (incl. strict modes), herdr opt-in/session safety, headless lifecycle with real mock processes |
| Orchestration | `tests/test_orchestration.py` | dependencies, parallel, per-agent limits, redundant, approvals, nested, recovery, canonical cancellation outcomes (§16.2), interrupted-run resume |
| Reporting | `tests/test_reporting.py` | full §17.2 Run-report field set, verification records, integration outcome/conflict events, failed-task listing |
| Worktree | `tests/test_worktree.py` | lifecycle, user-change protection, patch/merge, conflicts, cleanup safety |
| Results, roles, prompts | `tests/test_results_roles.py` | result contract, verification recording, prompt order, overrides |
| Real CLIs (integration) | `tests/test_real_clis.py` | real `opencode` 1.19.6 discovery/parsing/E2E, real worktree execution, real concurrent redundant same-file execution, real `herdr --help`; each class skips honestly when its CLI is absent |
| Live herdr session (integration) | `tests/test_herdr_live.py` | real headless herdr 0.9.5 session: §6.4 guards (opt-in, HERDR_ENV=1, no bare herdr, no server stop), real pane create/run/wait/read, template start+poll against a live pane, a real opencode run inside a pane, teardown + orphan check; skips honestly when herdr is absent or a session cannot start |

## Real vs mocked — explicit ledger

- **Real**: all state, config, security, worktree, orchestration, and recovery
  tests run against real files, real git repositories, and real OS processes
  (the `mock` agent is a deterministic local Python process, not a stubbed
  function).
- **Real provider integration**: `tests/test_real_clis.py` runs against the
  installed `opencode` CLI 1.19.6 and its live provider: end-to-end execution,
  a repo-modifying execution inside a real git worktree (diff → patch
  integration → cleanup), and two **concurrent real executions of one task in
  execution-scoped worktrees modifying the same file** (the iteration-1
  defect surface). `TestRealHerdr` verifies `herdr --help` (0.9.5, official
  installer). All classes skip with an explicit message when the CLI is
  absent — a skip is reported as skipped, never as passing.
- **Conformance-audit additions**: `tests/test_reporting.py` exercises the
  report command end to end (mock agent, real git worktree, real files) and
  asserts every §17.2 Run-report field plus verification records and
  integration outcome/conflict events;
  `tests/test_orchestration.py::TestCancellationOutcomes` cancels a real
  hanging execution and asserts the canonical §16.2 outcome vocabulary and
  the `cancellation_accepted` event, and resumes a real `kill -9`-interrupted
  run asserting the orphan is finalized/marked-failed, never auto-retried.
- **Real herdr session integration**: `tests/test_herdr_live.py` starts a real
  headless herdr session (isolated `HERDR_CONFIG_PATH`, test-owned session;
  never touches a user session, never runs bare `herdr`, never issues
  `herdr server stop`): guards, pane lifecycle, template execution, a real
  opencode run inside a pane, teardown, and an explicit orphan check.
- **Mocked (fixtures only)**: adapter output parsing for claude, codex,
  gemini, and antigravity uses captured-output fixtures; Herdr runtime
  start/poll/cancel unit tests use mocked command output (no provider
  credentials were available in the implementation environment).
- **Implemented but not integration-tested**: claude/codex/gemini command
  construction against installed CLIs (no provider credentials); Herdr
  session control in a user-owned session (live coverage uses a test-owned
  session by design); cross-process exit-code observation.
- **E2E demonstration**: `tests` plus the documented E2E scenario in
  docs/testing run a complete request→result→integration cycle using the mock
  agent. This is a **mock E2E**, clearly labeled — it proves the execution
  layer end to end, not any provider integration.
