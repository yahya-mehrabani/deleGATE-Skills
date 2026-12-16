# Host compatibility matrix

A host is supported only after the complete Skill discovery, invocation, reference-loading, script execution, environment, process, output, state, and recovery path has passed on that host. Reading `SKILL.md` alone is not sufficient.

| Capability | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Skill discovery at the current `.agents/skills/delegate` path | Unknown; host-specific copy/symlink may be required | Unknown; must test the installed Codex Skill loader | Unknown; discovery convention not verified |
| `/delegate` invocation | Unknown | Unknown | Unknown |
| Relative reference loading | Unknown | Unknown | Unknown |
| Launcher execution / permissions | Unknown | Unknown | Unknown |
| Environment allowlist behavior | Deterministic CLI implements it; host interaction unknown | Deterministic CLI implements it; host interaction unknown | Deterministic CLI implements it; host interaction unknown |
| Long-running process behavior | Unknown | Unknown | Unknown |
| Structured output collection | CLI emits JSON; host collection unknown | CLI emits JSON; host collection unknown | CLI emits JSON; host collection unknown |
| Background process lifecycle | Unknown | Unknown | Unknown |
| Headless runtime integration | CLI layer tested with a mock executable only | CLI layer tested with a mock executable only | CLI layer tested with a mock executable only |
| Herdr integration | Not validated | Not validated | Not validated |

## Required host acceptance suite

For each host, install a copy in its documented Skill location and test:

1. Skill is discovered and invoked by `/delegate` or its supported equivalent.
2. Relative references under `core/`, `docs/`, `agents/`, `profiles/`, and `runtimes/` resolve.
3. The host can execute the launcher and preserve its exit code/stdout/stderr.
4. `--root` path resolution is stable even when the host working directory differs.
5. Long-running processes remain inspectable and cancellable.
6. Environment variables and credentials are not silently re-injected by the host.
7. Result/report JSON is collected without truncating required data.
8. State persists across turns and host restarts.
9. Recovery accurately distinguishes active, stopped, and ambiguous process states.

No host compatibility test could be run in the current workspace because the relevant host CLIs/loaders are not installed. Do not claim compatibility based on this code package alone.
