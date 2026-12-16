# OpenAI Codex adapter

Canonical ID: `codex`. Executable resolution is based on `codex` in PATH. The adapter examines `codex --help` and `codex exec --help` where supported, then builds only observed command flags. JSON output and model/effort selection are unknown until the installed help output confirms them. This project tests the adapter against a controlled fake Codex CLI fixture; no real Codex CLI was installed during build validation.
