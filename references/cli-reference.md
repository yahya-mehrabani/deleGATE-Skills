# Deterministic CLI Reference (`scripts/delegate`)

Every command outputs one JSON object on stdout and diagnostics on stderr. Exit codes: `0` ok, `1` refused/failed, `2` CLI syntax error.

| Command | Purpose |
|---|---|
| `validate-config` | Load layered config, check schema + adapter mappings, separate errors/warnings |
| `discover-agents [--only a,b] [--runtime R]` | Probe installed CLIs, version-aware capabilities, auth status, and authorization |
| `discover-runtimes` | Report Headless and Herdr availability, opt-in, and `HERDR_ENV=1` status |
| `create-run --request "..."` | Initialize durable run directory, manifest, git baseline, and recursion check |
| `list-runs` | List all runs and highlight `active` incomplete runs |
| `add-task --run R --id T ...` | Add task to DAG, validate cycle-freedom and write isolation |
| `plan --run R [--mode M] [--runtime RT]` | Generate Plan Preview JSON, risk classification, and approval requirements |
| `schedule --run R` | Show available concurrency slots and schedulable tasks |
| `compose-context --run R --task-ids t1,t2` | Build bounded structured context handoff packet (no raw transcripts) |
| `compose-prompt --run R --task T` | Assemble layered prompt separating trusted instructions from untrusted data |
| `execute --run R --task T --agent A` | Validate gates/concurrency/model/effort and launch via selected runtime |
| `status --run R` | Reconcile real processes/Herdr panes, enforce timeouts, detect orphans |
| `read-output --run R --execution E` | Read redacted recent output without mutating execution state |
| `cancel --run R --execution E` | Verify process identity and request controlled cancellation |
| `collect-results --run R --execution E` | Redact logs, collect worktree diff/patch, parse usage, save validated Result |
| `validate-result <file>` | Validate a Result JSON payload against `schemas/result.schema.json` |
| `verify-result --run R --task T ...` | Record Evidence and accept/reject task (requires independent evidence) |
| `integrate --run R --task T --execution E` | Merge, cherry-pick, apply patch, or prepare manual integration safely |
| `compare-results --run R --task T` | Compare redundant candidates, deduplicate findings, detect disagreements |
| `adjudicate --run R --task T ...` | Record evidence-based ruling (never majority vote alone) |
| `resume --run R [--inspect|--abandon]` | Inspect incomplete run, reconcile processes, or mark abandoned |
| `restart-task --run R --task T --reason ...` | Reopen task for fresh execution ID (`--acknowledge-ambiguous` if orphaned) |
| `approve --run R --operation ... --decision granted\|denied` | Record operation-scoped user approval |
| `complete-run --run R` | Finalize terminal run state |
| `report --run R` | Build consolidated Run report from persisted state alone |
| `cleanup --run R [--approved "..."]` | Safely remove integrated/clean worktrees and delegate-created Herdr panes |

Standalone wrapper scripts (`config-validator`, `agent-discovery`, `execution-manager`, `state-manager`, `worktree-manager`, `artifact-manager`, `result-validator`) delegate to the same engine.
