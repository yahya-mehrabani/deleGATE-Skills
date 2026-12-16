# Claude Code (`claude`)
Checked against `claude --help`. Headless: `-p --output-format json --json-schema`, prompt on stdin, `--model`, `--effort` (low, medium, high, xhigh, max).
- read_only: `--tools Read,Glob,Grep --strict-mcp-config --permission-mode dontAsk`.
- workspace_write: `--permission-mode acceptEdits`. Commands needing approval are denied; let Delegate run tests through `verify`, or the user adds `--allowedTools` via `extra_args`.
- Reports effective model and cost. Sign-in: `claude auth status`. Credential variables such as `ANTHROPIC_API_KEY` must be listed in `env_pass`.
