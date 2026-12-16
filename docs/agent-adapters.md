# Agent adapters

| | Claude Code | Codex | OpenCode | agy |
|---|---|---|---|---|
| Read-only enforced by | tool restriction | sandbox | policy only | unverified |
| Efforts | low–max | minimal–extra_high | minimal–max, provider dependent | low–max |
| Structured output | yes | yes | no (marker block) | yes |
| Checked against | installed CLI help | installed CLI help | installed CLI help and binary | documentation only |

CLIs change. `delegate discover` shows the installed version and each adapter's limitations. Per-agent notes: `agents/adapters/`. Adding one: `agents/adapter-contract.md`.
