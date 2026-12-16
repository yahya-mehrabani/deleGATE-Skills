# Herdr runtime

Built from Herdr's official skill, CLI source and docs (v0.9.x) and tested only against a stand-in, not a running Herdr. Verify the first real run by watching the pane.

## Before using it
1. The user has opted in (`herdr.enabled: true` in user config, or an approved `herdr` gate) and `HERDR_ENV=1`.
2. Read the installed official Herdr skill and follow it. `herdr <group> --help` is the authority on syntax. Never run bare `herdr`: it opens the interactive UI.

## What the runtime does
`pane split --no-focus` (or `tab create` with `herdr.layout: tab`) → `agent start --kind` → `agent prompt` with a pointer to a prompt file in `.delegate-exchange/` → polls `agent get` → reads the agent's `result.json` → saves the transcript.

## Lifecycle
| Herdr state | Meaning here |
|---|---|
| working | running |
| blocked | execution `blocked`; the user must answer in the pane |
| idle / done | complete only with a result file; without one after `settle_seconds` it is `lost` |
| unknown | proves nothing; keep waiting |

A new worktree often triggers a folder-trust dialog. That is expected: tell the user which pane, and let them decide. Delegate sends the task once the agent is ready and never presses keys into dialogs. The only keys it sends are Esc and Ctrl+C, on cancel or timeout.

## Ownership and limits
- IDs come from command output only. Delegate closes (at `cleanup`) only panes it created. Workspaces, tabs, panes and the server you did not create are left alone.
- Agents run in the Herdr server's environment, so the environment allowlist does not apply; this needs the `herdr-environment` approval.
- Read-only tasks get a disposable worktree, because the agent must be able to write its result file; any other change is flagged.
- OpenCode cannot set effort here.
