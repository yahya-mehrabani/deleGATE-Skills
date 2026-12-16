# Codex CLI (`codex`)
Checked against `codex exec --help` (0.177). `exec --json --output-schema -o -C -s read-only|workspace-write`, prompt on stdin, `-m` model, effort through `-c model_reasoning_effort` (Codex labels `-c` overrides of this kind legacy; re-check after upgrades).
- The sandbox is enforced by Codex; network is off in workspace-write by default.
- Effective model, effort and cost are not reported.
- Sign-in: `codex login status`. `OPENAI_API_KEY` / `CODEX_API_KEY` need `env_pass`.
