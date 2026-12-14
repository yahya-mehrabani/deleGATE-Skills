# Agent Adapters

Contract: `../agents/adapter-contract.md`. Per-agent notes and limitations:
`../agents/adapters/<id>.md`.

Included: `claude`, `codex`, `opencode`, `gemini`, `agy` (discovery-only,
execution refuses with explicit limitation), `mock` (test double; requires
explicit authorization).

Adding one: create `scripts/delegatelib/adapters/<id>.py` exposing
`AdapterClass` (subclass of `BaseAdapter`), register it in
`adapters/__init__.py`, document the CLI interface relied upon in
`agents/adapters/<id>.md`. Capability-first: descriptor starts conservative;
flip a capability only with evidence (installed CLI probe, documented flag,
successful parse). Unknown stays unknown.
