# Runtime Configuration

- `runtime: auto` (default): headless is selected; herdr is NEVER
  auto-selected — opt-in is a user decision.
- `runtime: headless`: strict; direct subprocess execution (see
  `../runtimes/headless/runtime.md`).
- `runtime: herdr`: strict; requires `runtimes.herdr.enabled: true` in the
  user-level config; current-session control additionally requires
  `HERDR_ENV=1`; see `../runtimes/herdr/runtime.md` for the enforced safety
  contract and its documented integration gap.
- Strict selection never silently falls back. Auto-mode fallback is only
  permitted when authorized, compatible, and unambiguous — and is recorded in
  execution metadata (`selection_reason`).
