# Configuration

Detailed reference: `../references/configuration.md` (schema:
`../schemas/config.schema.json`). Sample configurations for every mode:
`../examples/` — single-agent, parallel, multiple instances of the same
agent, redundant, custom role/profile, explicit headless, explicit herdr,
recovery-friendly.

Key facts:
- File: `.agents/delegate.yaml` (repo) + optional trusted `~/.agents/delegate.yaml`.
- Absent file = conservative built-in defaults (Default Discovery).
- Validation is split into warnings and fatal errors (`validate-config`).
- Security floors are enforced at load time; repo-level weakening attempts
  are fatal errors, not warnings.
