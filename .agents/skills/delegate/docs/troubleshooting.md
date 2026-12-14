# Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| `exit 2: no git repository found` | ran outside a repo | pass `--repo-root` |
| `unsupported agent in agents.allow` | typo or adapter missing | `discover-agents`; ids: claude/codex/opencode/gemini/agy/mock |
| `agent authorized but executable not discovered` (warning) | CLI not on PATH | install CLI or drop from allowlist |
| `invalid task transition` (exit 4) | state conflict; two actors racing | `inspect --run`; the store rejected an illegal change |
| `no eligible agent (authorized ∩ installed ∩ eligible)` | allowlist vs. `--agent` mismatch | fix allowlist or task `--agent` |
| `plan approval is required ... no matching approval` | policy true, approval missing/plan changed | `plan` → user approves → `approve --operation plan` |
| `integration refused to protect user work` | tracked uncommitted changes at root | commit/stash, or record approval + `--force` |
| `merge requested but no commits beyond base` | agent worked uncommitted | `--strategy patch` (uses collected diff) |
| execution `timed_out` but you expected success | per-task/run timeout too low | raise `timeout_seconds`; reconcile before retry |
| execution `blocked` after `resume` | ambiguous termination (dead process, no result) | decide: `restart` (new exec id) or `cancel`; never auto-retried |
| secrets in logs | redaction disabled | keep `security.redaction: true`; report pattern gaps |
| herdr error `requires explicit opt-in` | `runtimes.herdr.enabled` false | opt in at USER level; `HERDR_ENV=1` for current session |
| mock agent selected unexpectedly | mock requires explicit `allow`; if it ran, allowlist contains it | remove from allowlist |
| JSON parse of stdout fails | mixed diagnostics? | diagnostics go to stderr only; file a bug if stdout is polluted |

State locations: `<repo>/.agents/delegate/state/runs/<run-id>/`. A run's
truth is on disk — the conversation is never needed to inspect or recover.
