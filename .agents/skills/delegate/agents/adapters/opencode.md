# OpenCode adapter (id: `opencode`)

CLI interface relied upon (documented, non-interactive):
`opencode run "<prompt>" [--model provider/model]`.

**Live-validated end-to-end against opencode 1.19.6 (2026-12-14):**

- `opencode run` takes the prompt as a positional `message`; `--model`
  provider/model accepted (long form of `-m`).
- The default provider needs NO credentials: opencode ships free models
  (default `opencode/big-pickle`; 11 free `opencode/*` models listed by
  `opencode models`). This made the FULL delegate stack live-validated with
  real execution: discovery → authorization → worktree isolation → prompt
  composition → real model run → output parsing → result validation →
  worktree diff collection → patch integration (eval iteration 3: 5/5 on
  both benchmark cases).
- `run` also supports `--format json` (raw JSON events) — recorded as
  available; the adapter still treats output as plain text until a parsed
  event schema is pinned with evidence.
- Headless: yes. Structured output: not established → plain-text summary.
- Model selection: `--model`. Effort: no verified argument → unsupported.
- Cancellation: process-tree termination.
