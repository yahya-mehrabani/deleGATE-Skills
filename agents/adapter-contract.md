# Agent adapter contract

One class per CLI in `scripts/delegate_lib/adapters/`, subclassing `base.Adapter`:

| Area | Members |
|---|---|
| Identity | `id`, `display_name`, `executable`, `adapter_version` |
| Discovery | `resolve`, `version`, `auth_status` (True / False / None = unknown) |
| Capabilities | `capabilities`, `effort_map`, `read_only_enforcement`, `limitations` |
| Execution | `command` → (argv, stdin, env), `parse`, `classify`, `herdr_args`, `herdr_kind` |

To add an agent: write the class from its real `--help` and docs, register it in `adapters/__init__.py`, add a note under `agents/adapters/`, and add a stand-in plus a round-trip test. Mark anything you could not establish as unknown; never assume a flag exists. `read_only_enforcement` may claim `sandbox` or `tool_restriction` only if the CLI really blocks writes, because those levels allow read-only tasks to run in the user's tree.
