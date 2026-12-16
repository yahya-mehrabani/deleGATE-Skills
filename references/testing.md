# Testing

## Suites (in `tests/`, stored as `.txt` sources)

The verification environment's file-sync layer only accepts certain
extensions inside the Skill tree, so executable sources are stored with a
`.txt` suffix. The installer (see INSTALL.md) strips the suffix and marks
scripts executable.

- `lib.sh.txt` — harness: `t_setup` creates a fresh scratch repo with mock
  agents (`mock`, `mock-agent-b`) on PATH and an authorizing config;
  `t_ok` / `t_eq` / `t_rc` / `t_summary`.
- `e2e.sh.txt` — 41 checks: config validation, discovery/authorization,
  run/task lifecycle, dependency chain to quiescence, plan gate
  (exit 9 -> approve -> run), result contract + human-review flags,
  independent verification, duplicate prevention (5), dependency-cycle
  rejection (7), redundant execution + adjudication (agreement AND
  disagreement), herdr strictness (1) + honest probe, worktree
  `git_unavailable` (1), resume inspect/abandon, events audit trail.
- `suite2.sh.txt` — 22 checks: capability descriptors (incl. honest
  `documented-only` markers and version probing), usage/exit codes,
  model+effort argv forwarding, attribute validation, read-only `inspect`
  (sha256 before/after), cancel on terminal execution (7), cleanup no-op,
  report aggregation, plan risk classification.

## Running

```sh
./install.sh <target-dir>   # materialize scripts from .txt sources
cd <target-dir>/tests && sh e2e.sh && sh suite2.sh
```

Nothing outside the scratch tree is touched; suites are safe to run in any
checkout.

## Mock-only honesty

All 63 checks run against the bundled mock agents. Real agent CLIs (codex,
claude, opencode, agy) and herdr were NOT installable on the verification
host; git was absent. Anything not exercised by a real integration is
labeled `documented-only` / `unknown` in code, descriptors, and
limitations.md. The suites deliberately assert these honest labels (e.g.
codex descriptor `integration_status == documented-only`, herdr probe
`installed == false, operations_attempted == 0`).

## Verified

Last full green run: 2026-12-14 — e2e 41/41 (three consecutive runs),
suite2 22/22, on the verification host described in limitations.md.
