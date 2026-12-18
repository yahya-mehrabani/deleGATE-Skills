# Claude Code adapter (`claude`)

Command: `claude --print --output-format json [--model M] <prompt-file>`

- Prompt passed as file argument; stdin prompt capability declared.
- Structured JSON output parsed for result text (`result` field) and errors.
- Effort selection: **not supported** by this adapter (canonical efforts have
  no verified Claude Code mapping); a requested effort is a validation error.
- Model selection supported; model names are passed through and marked
  unverified unless verified against the installed CLI.
- Cancellation / authentication check: `unknown` (no verified non-interactive
  flags at implementation time).

Status: implemented against documented CLI behavior; **not verified against an
installed Claude Code CLI** in the implementation environment.
