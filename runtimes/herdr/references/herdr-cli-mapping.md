# Herdr CLI Mapping Reference (`herdr 0.9.5`)

Verified against `herdr --help` and subcommand `--help` outputs:

- **Server/Session Check:** `herdr status --json`
- **Layout Inspection:** `herdr pane layout --pane "$HERDR_PANE_ID"`
- **Create Sibling Pane:** `herdr pane split --current --direction <right|down> --cwd <workdir> --no-focus` -> reads `.result.pane.pane_id`
- **Start Interactive Agent:** `herdr agent start <name> --kind <herdr_kind> --pane <pane_id>` (supported kinds include `claude`, `codex`, `opencode`, `agy`, `gemini`, `qwen`, `muse`, `devin`; `vibe` is not listed)
- **Submit Prompt:** `herdr agent prompt <name> <prompt>`
- **Inspect State:** `herdr agent get <name>`
- **Read Transcript:** `herdr agent read <name> --source recent-unwrapped --lines 200`
- **Cancel / Keys:** `herdr agent send-keys <name> ctrl+c` (or `esc`)
- **Close Created Pane:** `herdr pane close <pane_id>` (only when `delegate_created_pane: true`)

If driving Herdr manually from the host skill instead of letting `delegate execute --runtime herdr` spawn panes, register the pane with `delegate execute --runtime herdr --external --runtime-ref '{"pane_id":"...","agent_name":"..."}'` and update transitions via `delegate set-execution-status`.
