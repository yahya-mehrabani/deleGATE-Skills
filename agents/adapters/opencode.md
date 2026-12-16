# OpenCode (`opencode`)
Checked against `opencode run --help` and the installed binary. `run --format json --dir`, prompt on stdin, `-m provider/model`, `--variant` for effort (provider specific; unverifiable).
- Access is set with `OPENCODE_PERMISSION`; this is policy, not a sandbox, so read-only tasks use a worktree.
- For untrusted repositories, project config is disabled.
- No structured-output flag: the result is read from the marker block.
- Sign-in can only be confirmed when `auth list` shows credentials.
