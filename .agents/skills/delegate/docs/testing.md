# Testing and validation

Run the unit and mocked integration suite from the project root:

```bash
python3 -m unittest discover -s .agents/skills/delegate/tests -v
python3 -m compileall -q .agents/skills/delegate/scripts/delegate_lib
python3 .agents/skills/delegate/scripts/delegate validate-config
python3 .agents/skills/delegate/scripts/delegate discover-agents
python3 .agents/skills/delegate/scripts/delegate runtime-info
```

The tests use only Python's standard `unittest` and temporary Git repositories. The vertical slice creates a controlled fake `codex` executable that advertises a test CLI help contract, accepts a prompt via stdin, emits JSON, and then runs an independent verification command. This is a mocked integration test, not a real Codex/provider test.

The current suite contains **52 automated tests**. It covers configuration validation, secret-safe CLI output and restrictive user/repository policy merging, allowlist authorization, environment filtering, secret redaction, artifact path and provenance validation, model/effort validation, version/help-driven adapter capabilities, strict Herdr opt-in and no-bare-TUI behavior, DAG cycles and dependency ordering and provenance-preserving structured dependency context, exact redundant Execution adjudication/integration selection, custom Role/Profile trust, per-Run approvals, state transitions and concurrent JSONL access, unique Execution IDs, ambiguous recovery, Worktree isolation/preservation/integration gates, including rejection of an unadjudicated redundant sibling, global/per-agent scheduling, redundant same-agent assignment, persisted run budgets, process timeout, per-Execution cancellation and Run-level cancellation (including pre-start suppression), complete single-agent execution, independent verification, and a CLI round-trip from Run creation through durable report generation.

## Test evidence categories

- **Executed in this workspace:** Python compile, the 52-test unittest suite, local CLI config/discovery/runtime-info commands, a CLI-level round-trip smoke test, and temporary local Git Worktree tests.
- **Mocked:** provider CLI behavior in the CLI round-trip and single-agent vertical slice, plus adapter capability fixtures. The scheduling test simulates agent execution at the scheduler boundary; it is not a real provider concurrency test.
- **Not integration-tested:** any real Claude Code, Codex, OpenCode, Antigravity or Gemini CLI; Herdr; host Skill loaders; multi-process cross-Run orchestration.

Record real-provider and host test results separately. Never label a mocked test as a real agent integration.
