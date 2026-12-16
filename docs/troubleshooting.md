# Troubleshooting

Start with `delegate doctor`, then `status <run>` and the execution's `artifacts/` logs.

| Symptom | Cause and remedy |
|---|---|
| `approval_required` (exit 3) | Show the listed gates to the user; `approve` what they agree to |
| Agent not signed in | Sign in with the agent's own login, or add its key variable to `security.env_pass` |
| Works in your terminal, fails here | Environment allowlist; same remedy |
| `not_a_git_repository` | Commit once, or use shared isolation knowingly |
| Agent did not see your changes | Worktrees hold committed state only |
| Result `valid: false` | Read the logs; `retry`, or verify yourself and `accept --override-invalid` |
| Tests fail only in the worktree | Untracked dependencies (venv, node_modules) are absent; make the verify command set them up |
| Permission denied inside the agent | Its access mode forbids it; change the task, do not bypass |
| `timed_out` | Raise `timeout_seconds` (user config caps it) or split the task |
| Stuck `waiting` | `status` → `needs_attention` |
| `--background check` fails | The host stops detached processes; use `execute --foreground` |
| Herdr refused | Opt in and run inside a Herdr pane (`HERDR_ENV=1`) |
