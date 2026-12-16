# Installation and setup

## Requirements

- Python 3.10 or newer.
- Git when using the default Worktree isolation for repository-modifying tasks.
- At least one supported coding-agent CLI, installed and authenticated according to its provider documentation.
- PyYAML 6.x to read YAML configuration and task files. JSON task files need no YAML dependency.

Delegate itself does not install agents, change global agent configuration, or install global Python packages.

## Project-local setup

Copy the `.agents/skills/delegate/` directory into the host's supported Skill location and place `.agents/delegate.yaml` at the project root. Keep both paths together if the host supports `.agents/skills` discovery. Make the launcher executable on POSIX systems:

```bash
chmod +x .agents/skills/delegate/scripts/delegate
python3 .agents/skills/delegate/scripts/delegate validate-config
python3 .agents/skills/delegate/scripts/delegate discover-agents
python3 .agents/skills/delegate/scripts/delegate runtime-info
```

The launcher uses the Python standard library plus PyYAML for YAML. Install PyYAML into the Skill's local vendor directory (not globally) when needed:

```bash
python3 -m pip install --target .agents/skills/delegate/scripts/vendor -r .agents/skills/delegate/requirements.txt
```

The launcher automatically adds that directory to its import path. Alternatively, JSON syntax is supported without PyYAML for configuration and task files. No global packages or system configuration are changed.

## User-level configuration

Trusted user-wide settings may be placed in `~/.config/delegate/config.yaml`. This location is intentionally separate from repository configuration. Only trusted user-level settings can grant the agent allowlist, configure a permission profile, opt in to Herdr, or supply trusted Herdr command metadata. Repository configuration may narrow security settings but cannot broaden the inherited environment allowlist or opt the user's session into Herdr.

## State location

Durable Run data is stored under `.agents/delegate/state/runs/<run-id>/`. The project-level `.agents/delegate/.gitignore` excludes state and temporary execution data. Do not commit Run state, process records, transcripts, or artifacts unless explicitly exporting a sanitized report.

## Host-specific placement

The checked-in path is the architecture's `.agents/skills/delegate` layout. Claude Code commonly uses `.claude/skills/<skill-name>`, and Antigravity has its own discovery conventions; the exact copy/symlink arrangement depends on the installed host version. See [Host compatibility](host-compatibility.md). Host support is not claimed until the actual host's Skill loader and execution path have been tested.
