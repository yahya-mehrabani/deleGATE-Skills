# Runtime Contract

Both `HeadlessRuntime` and `HerdrRuntime` implement the `RuntimeContract` interface (`scripts/delegate_lib/runtimes/base.py`), keeping orchestration completely independent of execution backend details.

## Required Operations
- `discover(cfg, env)` -> validated `RuntimeCapability` descriptor (`schemas/runtime-capability.schema.json`) reporting `available`, `authorized`, `env_ready`, `capabilities`, and `limitations`.
- `submit(execution, adapter, argv, prompt_text, prompt_file, workdir, env, artifacts_dir)` -> starts execution and captures runtime process/pane identifiers.
- `reconcile_status(execution, cfg)` -> inspects real process/session state, applies timeouts, and produces normalized execution state transitions.
- `read_output(execution, tail_bytes)` -> non-mutating output read.
- `cancel(execution, grace_seconds, reason)` -> requests cancellation and distinguishes `terminated`, `termination_initiated`, and `unknown`.
- `cleanup_runtime_resources(execution, approved)` -> cleans up runtime-owned resources without harming user-owned sessions.

## Selection Rules (`runtime:` in `.agents/delegate.yaml`)
- **`auto` (default):** Selects `headless` unless `herdr.enabled: true` + `herdr.prefer_in_session: true` + `HERDR_ENV=1` + running Herdr server + adapter Herdr support all hold (or if an adapter only supports Herdr and Herdr is ready). Fallback is recorded in `execution.fallback`.
- **`headless` (strict):** Uses direct subprocess execution; fails cleanly if unavailable/incompatible without falling back.
- **`herdr` (strict):** Requires explicit opt-in (`herdr.enabled: true` or `runtime: herdr` or `--runtime herdr`), `HERDR_ENV=1`, running server, and adapter `herdr_kind`; NEVER silently falls back to Headless.
