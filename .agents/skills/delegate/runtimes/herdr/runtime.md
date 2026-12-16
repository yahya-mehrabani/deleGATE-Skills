# Herdr Runtime

Herdr is a separate runtime module implementing the Runtime Contract. Installation is not authorization. Strict `--runtime herdr` / run-level Herdr selection is explicit opt-in; Auto requires trusted user-level `security.herdr_opt_in: true`. If the process is inside a Herdr session (`HERDR_ENV` is present), controlling that session requires `HERDR_ENV=1`.

The only discovery probe is `herdr --help`; never invoke bare `herdr`. Read the installed official Herdr Skill instructions before operating. Use `--no-focus` for background work when the installed CLI supports it. Workspace, tab, pane, and session identifiers must be parsed from actual command output; never fabricate them. Do not close user-owned resources or stop the main Herdr server.

The installed CLI and official Skill were not available in the implementation environment. This release intentionally fails closed: it discovers `herdr --help` when available, but refuses to execute without a verified command/session contract. Strict Herdr never falls back to Headless.
