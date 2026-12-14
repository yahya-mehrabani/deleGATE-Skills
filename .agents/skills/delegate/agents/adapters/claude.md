# Claude Code adapter (id: `claude`)

CLI interface relied upon (documented, non-interactive):
`claude -p "<prompt>" --output-format json [--model <model>]`.

**Live-validated against claude 2.1.346 (2026-12-14):**

- `-p/--print`, `--output-format <format>`, `--model <model>` and a trailing
  positional prompt all exist in `claude --help` and are accepted by the real
  binary; the adapter's constructed argv runs without usage errors.
- WITHOUT credentials the CLI does not fail fast on stderr: it prints a JSON
  result object on **stdout** —
  `{type: "result", is_error: true, subtype: "success", result: "Not logged in · Please run /login", session_id: …, usage: …}`
  — and exits 1. The adapter parses this real shape (status failed, summary
  = result text) and `classify_error(..., stdout=...)` reports
  `authentication_failure` (the stderr-only classifier missed it — fixed).
- The real binary may spawn children that outlive the parent and hold
  inherited pipes open; the headless runtime's process-group termination and
  timeout policy are what reaps them (verified behavior).

- Headless: yes. Structured output: JSON result object (`type: result`).
- Model selection: `--model`. Reasoning effort: **no documented argument** —
  effort requests are rejected explicitly, never dropped silently.
- Cancellation: process-tree termination (SIGTERM → grace → SIGKILL).
- Auth: no reliable non-interactive status check → reported `unknown`.
- Never used: `--permission-mode` escalations, `--dangerously-skip-permissions`,
  or any flag that weakens security controls.
- Authenticated success path: unvalidated (no provider key on the validation
  host); treat the first credentialed run as integration testing.
