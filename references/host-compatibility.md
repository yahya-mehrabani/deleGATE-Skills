# Host Compatibility Matrix

A host is marked **Verified** only after running end-to-end compatibility checks (`scripts/selftest.py` plus host skill discovery/invocation tests). Unknown behaviors remain explicitly `unknown`.

| Capability | Claude Code | OpenAI Codex | Google Antigravity |
|---|---|---|---|
| Skill discovery (`.agents/skills/delegate/SKILL.md`) | unknown (see `.claude/skills` note) | Verified by spec / to test live | Verified (active host environment) |
| Invocation (`/delegate`) | to validate | to validate | Verified (Skill tool / slash loading) |
| Nested reference loading (`core/`, `roles/`, `docs/`) | to validate | to validate | Verified (`read_file` across subdirs) |
| Relative script resolution (`scripts/delegate`) | to validate | to validate | Verified (`python3 ...` execution) |
| Stdlib-only Python (`3.9+`) | Verified (`python3` 3.14.4 here) | Verified (stdlib fallback tested) | Verified (`python3` 3.14.4) |
| Shell execution & exit codes | to validate | to validate | Verified (`run_command`) |
| Script permissions (`+x`) | to validate | to validate | Verified (`chmod +x`) |
| Detached background processes (`start_new_session=True`) | to validate | to validate | Verified (`selftest.py` persistent PID across calls) |
| Output collection & secret redaction | to validate | to validate | Verified |
| Herdr integration (`HERDR_ENV=1`) | unknown | unknown | Verified CLI contract (`herdr 0.9.5`); live server `not_running` here (mocked in tests) |

Real-agent CLI check (2026-12-13): `codex-cli 0.174.0` completed a full headless read-only end-to-end run (`status: completed`, JSONL parsed, token usage reported); `claude 2.1.339` executed and reported organization subscription disabled (`exit_code: 1`, classified as `authentication_failure`).

See `docs/host-compatibility.md` for full compatibility test protocol and host-specific installation notes (`.claude/skills/` vs `.agents/skills/`).
