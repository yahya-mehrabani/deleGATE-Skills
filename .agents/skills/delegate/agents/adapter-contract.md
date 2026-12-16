# Agent adapter contract

Adapters encapsulate all provider-specific behavior
(`dgate/adapters/base.py`). The orchestrator and runtimes only see the
contract below.

| Method / property | Meaning |
|---|---|
| `id` | Canonical agent ID (`claude`, `codex`, `opencode`, `gemini`, `antigravity`, `mock`) |
| `discover(config)` | Executable presence, version (if obtainable), capability descriptor |
| `capabilities()` | Version-aware capability dict; unverifiable entries are the literal string `unknown` |
| `known_models()` | Models the adapter can actually verify; empty when it cannot |
| `effort_mapping()` | Canonical effort → CLI value; unmapped canonical efforts are unsupported |
| `validate_request(execution, config)` | Model/effort/permission validation before spawn |
| `build_command(execution, prompt_file, config)` | argv construction; prompt via file or stdin (`-` last) |
| `parse_output(stdout, stderr, exit_code, execution)` | Status, summary, findings, effective model/effort, errors |
| `classify_error(exit_code, stderr)` | Canonical failure class |
| `limitations()` | Explicit, user-visible limitation strings |

## Rules

- **Capability honesty**: anything not verifiable against the installed CLI is
  `unknown`. Never assume model lists, effort levels, output formats,
  permission flags, cancellation, or headless behavior without evidence.
- **Version awareness**: when a version can be obtained, capability descriptors
  record it; behavior differences across versions belong in the adapter.
- **Installation ≠ authorization**: discovery reports installed agents;
  eligibility requires `agents.allow` (or Default Discovery) — enforced in the
  orchestrator, not the adapter.
- **Credentials**: never in argv; prompts go through files/stdin.
- **New agents**: subclass `BaseAdapter`, implement the contract, register in
  the registry, add tests. No orchestrator changes required.

Per-adapter notes: [adapters/](adapters/).
