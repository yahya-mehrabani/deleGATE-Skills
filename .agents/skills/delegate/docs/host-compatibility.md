# Host Compatibility Matrix

Honest status per spec §20: a host is "supported" only when the execution
path is actually tested on it. Documentation-compatibility is NOT support.

## Validated on 2026-12-14 with the following versions

| Component | Version |
|---|---|
| OS / kernel | Linux 5.10.134-013.15.kangaroo.al8 x86_64 (Alibaba Cloud Linux 8) |
| python | 3.12.16 (pip 26.3, PyYAML 6.0.3) |
| git | 2.47.3 (worktree lifecycle runs against this real git) |
| node / npm | v24.23.0 / 11.21.3 |
| jq | 1.7 |
| claude (Anthropic) | 2.1.346 (Claude Code) |
| codex (OpenAI) | codex-cli 0.177.4 |
| opencode (SST) | 1.19.6 (installed via official install script) |
| gemini (Google) | 0.73.0 |
| herdr | 0.9.5 (installed via official https://herdr.dev/install.sh) |
| agy (Antigravity) | not installable — no authoritative CLI exists (see below) |

Reproduce: install the CLIs above, run `cd skills/delegate && pytest -q`
(129 tests), then `tests/test_live_adapters.py` and `tests/test_live_herdr.py`
for the live integrations.

## Capability matrix (this host, after live validation)

| Capability | Status on this host |
|---|---|
| Skill discovery / invocation / reference loading | verified |
| Shell execution, permissions, env allowlist | verified (live subprocess paths) |
| Background processes, long runs, timeouts | verified (mock + REAL opencode executions) |
| Output collection / state persistence / recovery | verified |
| Worktree isolation & integration | **verified against real git 2.47.3**, incl. the iteration-1 redundant-worktree fix under real-CLI load |
| Real agent execution (headless runtime) | **verified LIVE with opencode 1.19.6** (free model, no key): discovery → authorization → worktree → execution → parsing → diff → integration (eval iteration 3, case 1 and case 2, 5/5 each) |
| claude adapter | **live-validated error path** (2.1.346): real JSON result shape parsed, real auth error (`Not logged in · Please run /login` in stdout JSON, exit 1) classified `authentication_failure`. Authenticated success path: unvalidated — no key |
| codex adapter | **live-validated error path** (0.177.4): `exec --json` + `-c model_reasoning_effort=xhigh` accepted (deprecated but functional); real auth error (`Not logged in … CODEX_API_KEY`) classified. Success path: unvalidated — no key |
| gemini adapter | **live-validated error path** (0.73.0): `-p` accepted; exit 41 naming `GEMINI_API_KEY` / `GOOGLE_GENAI_USE_VERTEXAI` / `GOOGLE_GENAI_USE_GCA` classified. Success path: unvalidated — no key |
| Herdr runtime | **live-validated against a real herdr 0.9.5 server**: all §6.4 guards exercised live; real pane lifecycle (create → submit → poll → wait-output → collect → cancel → close) driven via operator-validated templates derived from the actual `herdr --help`; cleanup verified, no orphans |
| agy adapter | discovery-only retained; no authoritative `agy` CLI exists to install (npm "antigravity" is an unrelated 2013 placeholder) — execution still refuses explicitly |

## Environment-quirk probe (2026-12-14)

The quirks recorded for the earlier bash implementation session are ALL FIXED
on the current host — it behaves as a normal Linux host: `$!` after `&` works,
background jobs are schedulable, `tail -f` / `coproc` / FIFOs / fractional
`sleep` work, `*[!0-9]*` does not match digits, and `jq -f` accepts a filter
file. The Python implementation was never affected by them (confirmed: the
whole suite passes with no workaround code).

## Agent CLI adapters

| Adapter | Tested here | Basis |
|---|---|---|
| mock | fully (all 129 tests + e2e + eval iterations 1-3) | bundled test double |
| opencode | **live end-to-end (real execution, worktree, verification, integration, adjudication)** | verified against 1.19.6 |
| claude | live error-path (real output shape + classification); success path unvalidated — no key | verified against 2.1.346 |
| codex | live error-path incl. effort override parsing; success path unvalidated — no key | verified against 0.177.4 |
| gemini | live error-path; success path unvalidated — no key | verified against 0.73.0 |
| herdr runtime | live pane lifecycle + guards (see above) | verified against 0.9.5 |
| agy | discovery only; execution refuses explicitly (unchanged — correct) | capability unknown |

First live use of claude/codex/gemini WITH provider credentials should still
be treated as integration testing: run one low-risk task, inspect
`agent-capability`, and record results in this matrix before production use.

## Known host limitations (still open)

- Herdr 0.9.5 binds its socket under `~/.config/herdr/herdr.sock` regardless
  of `HERDR_CONFIG_PATH` (verified live): a truly isolated socket for tests
  is not available via env var; tests start/stop their own server only when
  none is running, and never touch user-owned sessions.
- `codex exec -c model_reasoning_effort=…` is deprecated upstream (0.177.4
  still accepts it); a future codex release may drop it — the adapter
  surfaces the failure explicitly instead of guessing a replacement.
- opencode's default provider needs no key (free models); provider-bound
  models would need credentials — record them via env vars only, never in
  the repo.
