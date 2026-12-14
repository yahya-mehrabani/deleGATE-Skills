# OpenAI Codex CLI adapter (id: `codex`)

CLI interface relied upon (documented, non-interactive):
`codex exec --json "<prompt>" [-m <model>] [-c model_reasoning_effort=<value>]`.

**Live-validated against codex-cli 0.177.4 (2026-12-14):**

- `codex exec [OPTIONS] [PROMPT]` with `-m/--model <MODEL>` and `--json`
  accepted; the prompt is a trailing positional (or stdin when `-`).
- `-c/--config <key=value>` is **deprecated upstream** ("prefer a dedicated
  flag") but still parses: `exec --json -c model_reasoning_effort=xhigh …`
  reached the auth check with no config error. The effort mapping
  (`extra_high → xhigh`) therefore remains valid on 0.177.4; if a future
  release drops `-c`, the adapter surfaces the failure explicitly instead of
  guessing a replacement.
- `exec` refuses directories outside a git repo
  ("Not inside a trusted directory and --skip-git-repo-check was not
  specified") — delegate always runs agents inside the repo/worktree, so this
  does not block normal operation.
- WITHOUT credentials the real error is on **stderr**:
  `Error: Not logged in. Run \`codex login\` or set CODEX_API_KEY.` (exit 1).
  Classification: `authentication_failure` (base classifier updated to
  recognize "not logged in" / `CODEX_API_KEY` — verified live).
- Key-auth env var per the CLI's own message: `CODEX_API_KEY`.

- Headless: yes (`exec` subcommand). Structured output: JSONL event stream,
  parsed defensively (final agent_message becomes the summary).
- Model selection: `-m/--model`. Effort: canonical → `model_reasoning_effort`
  config override (`extra_high → xhigh`).
- Auth heuristic: presence of `~/.codex/auth.json` → reported as a heuristic
  signal, clearly labeled; absence → `unknown`.
- Never used: approval-bypass / sandbox-disable flags
  (`--dangerously-bypass-approvals-and-sandbox` et al.).
- Authenticated success path: unvalidated (no provider key).
