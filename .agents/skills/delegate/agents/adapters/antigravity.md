# Antigravity adapter (`antigravity`) — discovery-only

Discovery-only: no reliable public non-interactive CLI interface is
documented, so this adapter cannot execute tasks.

- `discover` reports installation and declares most capabilities `unknown`.
- `build_command` and `parse_output` raise a validation error explaining the
  limitation — tasks targeting antigravity are blocked with a clear message,
  never silently routed elsewhere.
- If Antigravity ships a headless CLI, implement it in this adapter; the rest
  of the system needs no changes.

Status: honest refusal by design.
