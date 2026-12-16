# deleGATE-Skill

**delegate** — a multi-agent orchestration Skill. One assistant plans and
coordinates several AI coding agents (Claude Code, OpenAI Codex, OpenCode,
Gemini CLI, Antigravity) with durable state, dependency-aware parallel and
redundant execution, independent verification, Git-worktree isolation, safe
integration, and full recovery — backed by a deterministic, stdlib-only local
execution layer.

## Layout

```
.agents/skills/delegate/
  SKILL.md            main skill instructions (progressive disclosure)
  core/               orchestration, planning, tasks, models, evaluation, security
  runtimes/           runtime contract + headless & herdr runtimes
  agents/             adapter contract + per-adapter notes
  workflows/          ready-made orchestration patterns
  roles/, profiles/   8 built-in roles, 11 built-in task profiles
  schemas/            versioned JSON schemas (config, plan, run, task, execution,
                      result, evidence, artifact, approval, event, capability)
  examples/           sample configurations for 8 scenarios
  scripts/            deterministic execution layer (Python 3, stdlib only)
docs/                 architecture, configuration, security, recovery, CLI,
                      roles/profiles, orchestration modes, host compatibility,
                      testing, decisions, conformance audit, gap report
tests/                automated tests (python3 -m unittest discover -s tests -t .)
                      run `python3 -m unittest discover -s tests -t .` for the
                      current count - the suite grows with each validation round
```

## Quick start

```bash
# validate configuration (defaults work with no config file)
.agents/skills/delegate/scripts/delegate validate-config

# discover installed agents and their capabilities
.agents/skills/delegate/scripts/delegate discover-agents

# run the automated test suite
python3 -m unittest discover -s tests -t .
```

Invoke the skill as `/delegate <request>` in a compatible host, or read
[.agents/skills/delegate/SKILL.md](.agents/skills/delegate/SKILL.md) and follow it.

## Status

Implemented per the approved v2.0 architecture; see
[docs/gap-report.md](docs/gap-report.md) for what is implemented but not yet
verified against real provider CLIs / Herdr, and
[docs/host-compatibility.md](docs/host-compatibility.md) for the honest
per-host matrix.
