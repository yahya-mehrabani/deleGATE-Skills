# Architecture

```
SKILL.md (judgement) → scripts/delegate (deterministic layer) → runtime (headless | herdr) → adapter → agent CLI
                              └ state, worktrees, artifacts, verification
```

`execute` starts a detached **scheduler** that launches one detached **supervisor** per execution. Each supervisor prepares the directory, composes the prompt (base + role + profile + task + context + constraints + report format), runs the runtime, parses the result, saves the diff, runs verification and finalizes state.

Code: `scripts/delegate_lib/` (`planner`, `scheduler`, `supervisor`, `actions`, `store`, `config`, `worktree`, `runtimes/`, `adapters/`). Standard library only.

## Where this differs from the v2.0 design
- One `delegate` command with a Python package, instead of separate validator, discovery and manager scripts.
- `runtimes/*.md` are single files. Role, profile and schema layout follow the design.
- State `lost` is added for executions whose outcome is unknown.
- Plan and agent-output schemas are added to the listed schemas.

## Known limits
- Not exercised against real agent sessions; tests use stand-in CLIs.
- The Herdr runtime has never run against real Herdr; the `agy` adapter never against real `agy`.
- No host (Claude Code, Codex, Antigravity) has been validated: see `host-compatibility.md`.
- Linux only (`/proc`, `flock`).
- Approval records are an audit trail; a script cannot prove a human agreed.
- Verification runs agent-written code on the host.
- Nested delegation is off by default, and most sandboxed agents could not run it anyway.
- One machine, one local filesystem; no distributed execution.
