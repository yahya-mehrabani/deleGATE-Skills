# Gap report — known limitations and unverified integrations

Honest accounting per the Definition of Done. The consolidation environment
has pytest 9 + Python 3.12 + git + POSIX flock, and **no agent CLIs** (claude,
codex, gemini, antigravity, herdr, opencode) and no provider credentials.
Test ledger: **197 tests (177 passed + 20 honest skips)** — see
[testing.md](testing.md).

## Validated in the consolidation environment

1. **Full deterministic layer under mock execution** — configuration layering
   with the repository security floor, fail-closed per-run authorization,
   hash-bound plan approvals (approval + modification-invalidation), risk
   classification, run budgets (`budget_exceeded`), persisted adjudication,
   state machines, locking (cross-process contention + release), event log
   (malformed-line tolerance), worktree lifecycle (isolation, user-change
   protection, conflicts, cleanup safety), results/verification, prompt
   composition, reporting (§17.2 fields), and canonical cancellation — all
   exercised with the deterministic mock agent, real files, and real git
   repositories (`tests/` — see the per-area table in testing.md).
2. **Consolidation regressions** — every Phase 0 verified defect has a
   named regression test (`tests/test_consolidation.py`): fail-open
   authorization (vibe-code/zed), unbound approvals, `auto` skipping the
   gate (zed A-02), flag-only adjudication, missing run budgets, and
   repo-config overriding trust-sensitive settings.

## Inherited from the vibe-code validation lineage (re-runnable where CLIs exist)

The consolidated runtime modules descend from validated implementations; the
following validations were performed in the source branch's environment and
can be re-run here by installing the CLIs (the live suites ship in
`tests/test_real_clis.py` and `tests/test_herdr_live.py` and skip honestly
without them):

1. **OpenCode adapter** — validated against the real `opencode` CLI 1.19.6:
   discovery, model enumeration, command construction, JSONL event parsing,
   in-band error handling, real E2E executions, a repo-modifying execution in
   a real worktree, and two **concurrent** real executions of one task in
   execution-scoped worktrees modifying the same file.
2. **Herdr LIVE session control** — validated against a real headless herdr
   0.9.5 session: guards (opt-in, `HERDR_ENV=1`, never bare `herdr`, never
   `herdr server stop`), real pane create/run/wait/read from real IDs,
   template-driven execution, a real opencode run inside a pane, and
   session-scoped teardown with an orphan check. The consolidated Herdr
   runtime is the **pane-API rewrite** (workspace create + pane run + pane
   read, argv-only); its live validation must be repeated against a real
   server before production use (the shipped live suite covers it).

## Implemented but not integration-tested (this environment)

1. **Agent adapters: claude, codex, gemini, antigravity** — command shapes
   follow each tool's documented CLI; none executed against an installed CLI
   here. Model lists unverified; several capabilities deliberately `unknown`.
2. **Provider credentials** — none available; authenticated-model execution
   unvalidated. (OpenCode free-tier validation used no key.)
3. **Herdr pane runtime against a live server** — the pane-API lifecycle
   (workspace create → pane run → pane read → workspace close) is
   contract-tested against a scripted fake CLI here; live-session validation
   is pending until a herdr installation is available. Cancel is honest
   `unknown` until a verified interrupt mechanism exists in the installed
   CLI surface.
4. **Cross-process exit-code observation** — a headless child's true exit
   code is observable only by its spawner; cross-process polls classify from
   captured output and process identity (documented in state-and-recovery).
5. **Host compatibility** — the matrix in host-compatibility.md remains
   "To validate — unknown"; no target host ran this skill.
6. **Cost accounting** — config + reporting hooks only; any cost figure is an
   estimate. No billing integration exists.

## Bugs found during consolidation (fixed, with regression tests)

1. **Strictest-wins enum clamp never tightened** — `config._strictest` had a
   branch bug that always returned `current`, silently ignoring legitimate
   tightening; fixed and covered by the repo-floor tests.
2. **Vacuous argv-array assertion** — a test-side escaping bug made the Herdr
   "no `sh -c`" assertion check the wrong container; fixed to assert the
   literal fragment is absent from the runtime source
   (`tests/test_runtimes.py::test_herdr_commands_use_argv_arrays_not_shell`).
3. **Push-transcription defects** — a PEM test fixture and a ghp redaction
   token were corrupted during remote pushes (caught by the failing suite:
   `test_jwt_and_private_key`); restored byte-exact to the verified source
   and re-verified green.

## Scope notes

- The YAML parser is a subset (maps, block sequences, inline lists, quoted
  strings, literal blocks). Anchors/aliases/duplicate keys are rejected; use
  `.agents/delegate.json` for anything the subset cannot express.
- Blocked-state detection in the headless runtime is `unsupported` (reported
  honestly in capabilities).
- `auto` runtime falls back only between authorized runtimes and records the
  fallback on the execution.
- Repository configuration is allowlisted to an operational subset; anything
  else is ignored with a warning (see configuration.md).
