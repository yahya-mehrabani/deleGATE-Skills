# Host compatibility

A host is "supported" only when the whole path works, not because it can read SKILL.md. Unknown stays unknown. Update this table from real test runs.

| Capability | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Skill discovery | to validate | to validate | to validate |
| Invocation (`/delegate`) | to validate | to validate | to validate |
| Reference loading (nested paths) | to validate | to validate | to validate |
| Relative path resolution | to validate | to validate | to validate |
| Shell execution | to validate | to validate | to validate |
| Script permissions (exec bit) | to validate | to validate | to validate |
| Background / long-running processes | to validate | to validate | to validate |
| Output collection | to validate | to validate | to validate |
| Runtime integration (Herdr) | to validate | to validate | to validate |

## Smoke test (per host)
1. Skill loads; `/delegate` or equivalent triggers it.
2. `python3 scripts/delegate validate-config` runs and returns JSON.
3. `discover-agents` runs.
4. With a harmless adapter (see `scripts/selftest.py`), create a run, add a task, execute, poll `status` across separate shell calls (checks that background processes survive between calls), `collect-results`, `verify-result`.
5. Kill the host session mid-run, restart, `list-runs` and `resume --inspect` find the run.
6. Environment: confirm agents did not inherit a secret that was set in the parent environment.

If step 4 fails because the host kills background processes when a command returns, record it and note that Headless runs need a host-supported background mechanism.
