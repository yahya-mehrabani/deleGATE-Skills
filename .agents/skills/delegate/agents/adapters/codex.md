# OpenAI Codex adapter (`codex`)

Command: `codex exec --json --skip-git-repo-check [-m M] [-c model_reasoning_effort="E"] -`

- Prompt delivered on stdin (argv ends with `-`).
- JSON event stream parsed: `agent_message` → summary, `task_complete` →
  completed; failures classified into the canonical vocabulary.
- Effort mapping: `minimal→minimal`, `low→low`, `medium→medium`, `high→high`,
  `extra_high→xhigh`. Unmapped efforts are rejected, never downgraded.
- Model selection via `-m`; names unverified unless the CLI confirms them.

Status: implemented against documented CLI behavior; **not verified against an
installed Codex CLI** in the implementation environment.
