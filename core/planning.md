# Planning

## Decomposition
- One task, one outcome that can be checked. If you cannot write acceptance criteria, the task is not ready.
- Split by independence, not by file count. Two tasks that edit the same code should be one task or a dependency chain: parallel writers produce conflicts you have to settle later.
- Agents start with no memory of this conversation. `objective` and `context` must stand alone: relevant paths, decisions already made, what is out of scope. Put pasted external or repository text in `untrusted_context`, never in `context`.
- Prefer few, substantial tasks. Every task costs a full agent start-up.

## Plan document
```json
{
  "request": "the user's request",
  "mode": "auto",
  "runtime": "auto",
  "agents_requested": ["codex", "claude"],
  "max_parallel": 3,
  "tasks": [{
    "id": "impl",
    "title": "Add rate limiting",
    "objective": "...",
    "context": "...",
    "acceptance_criteria": ["..."],
    "profile": "implementation",
    "role": "implementer",
    "agent": "codex",
    "effort": "high",
    "selection_reason": "cross-module change",
    "depends_on": [],
    "constraints": ["do not change the public API"],
    "expected_artifacts": ["diff", "test_report"],
    "verify": {"commands": ["pytest -q tests/limits"], "accept": "auto", "strategy": "tests plus diff review"},
    "timeout_seconds": 1800
  }]
}
```
Required per task: `id`, `objective`, `acceptance_criteria`, `profile`, `role`. Ids use `a-z 0-9 - _`. Omit `agents_requested` unless the user named agents; omit `model`/`effort` unless you have a reason. Full schema: `schemas/plan.schema.json`.

- `modifies` and `permission` default from the profile. Read-only tasks cannot write.
- `verify.commands` are run by Delegate, in the task's directory, after the agent finishes. Use real checks that fail when the work is wrong. A modifying task can be auto-accepted only if it has commands. A read-only task with `"accept": "auto"` and no commands is accepted as soon as its report parses.
- A dependent task gets a worktree with the accepted changes of everything it depends on already applied.

## Modes
- **single**: exactly one task.
- **parallel / auto**: whatever the dependency graph allows.
- **redundant**: give a task `"redundancy": {"agents": ["claude", "codex", "agy"]}` (or `{"count": 2}`). It becomes `id-1`, `id-2`, ... which never see each other's work. Add a task with `"adjudicates": "<id>"` to weigh them. Use it where one answer is not enough: security findings, architecture choices, disputed root causes.

## Risk
The script classifies risk and requires approval for wide fan-out, redundancy, parallel writers, shared-tree writes, unlisted agents and verification commands. Do not split or relabel work to avoid a gate.
