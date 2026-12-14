# Antigravity adapter (id: `agy`)

Status: discovery-only. No stable documented non-interactive CLI interface
was available when this adapter was written, so every execution capability is
`unknown` and `build_command` refuses with an explicit limitation report
instead of guessing arguments (spec §7.5: unknown ≠ supported).

Re-checked 2026-12-14: no authoritative `agy`/Antigravity CLI exists to
install (npm's "antigravity" is an unrelated 2013 placeholder package). The
discovery-only contract is therefore unchanged and remains correct.

To enable: validate the installed CLI's actual headless interface, then
implement `build_command`/`parse_output` and flip capabilities with evidence.
Until then Delegate will discover Antigravity and honestly report it as
not executable through this adapter.
