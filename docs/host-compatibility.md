# Host compatibility

No host has passed an end-to-end invocation test with this skill. Reading `SKILL.md` is not support.

| Capability | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Skill discovery | To validate | To validate | To validate |
| Invocation (`/delegate`) | To validate | To validate | To validate |
| Reference loading | To validate | To validate | To validate |
| Relative paths | To validate | To validate | To validate |
| Shell execution | To validate | To validate | To validate |
| Script permissions | To validate | To validate | To validate |
| Background execution | To validate | To validate | To validate |
| Output collection | To validate | To validate | To validate |
| Runtime integration | To validate | To validate | To validate |

Things to check on each host: whether detached processes survive a tool call; whether the host's sandbox blocks starting agent CLIs or their network; shell timeouts shorter than `wait`; whether `HERDR_ENV` is inherited; whether scripts keep their executable bit (the documented `python3 …/scripts/delegate` form does not need it).

Test: install, invoke on a throwaway repository, run one read-only task per agent, then one modifying task with verification, end the session mid-run and resume. Record results here with host and version.

Tests of the scripts: `python3 -m unittest discover -s tests`.
