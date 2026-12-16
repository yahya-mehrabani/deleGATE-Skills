# Implementation assessment and decisions

## Workspace assessment

- The workspace was not a pre-existing Delegate repository and had no Git metadata at its root.
- The existing `cua/` component was left unchanged.
- No `claude`, `codex`, `opencode`, `antigravity`/`agy`, `gemini`, or `herdr` executable was installed in the execution environment.
- Python 3.13, Git, and PyYAML were available; the implementation uses the Python standard library plus PyYAML for YAML.

## Reusable capabilities

No existing Delegate/agent orchestration code or compatible reusable state, process, adapter, or Worktree manager was found in the workspace. The implementation therefore adds a cohesive local execution package under `scripts/delegate_lib/` and reuses only standard Python, Git and PyYAML facilities.

## Components implemented

- Skill entry point and progressive references.
- Versioned model classes and JSON schemas.
- Configuration loading, validation and security-policy merge.
- Capability-aware CLI adapters for Claude, Codex, OpenCode, Gemini CLI and Antigravity.
- Agent discovery separated from user authorization.
- Headless Runtime and shared Runtime contract.
- Herdr discovery/strict-selection safety scaffold.
- JSON/JSONL State Store, atomic writes, file locking, event logs, approval records and transition validation.
- Dependency graph planning and bounded parallel scheduling with global/per-agent concurrency.
- Same-agent multiple instances and redundant execution assignment.
- Result, independent Verification and artifact metadata.
- Worktree creation, diff capture, approval-gated integration and cleanup safety.
- Process timeout, per-Execution and Run-level cancellation (including suppression of queued/unsubmitted work), bounded output, redaction and recovery reconciliation.
- CLI for config, discovery, run/task lifecycle, planning, approvals, execution, status, recovery, adjudication, reporting and Worktree operations.
- Automated tests and practical examples.
- CLI-boundary validation for Result and Verification contracts, including artifact provenance/path checks. Task Context transfer limits fail explicitly rather than silently truncating requirements. Accepted dependency hand-offs validate Run/Task/Execution provenance and transfer only bounded structured summaries, verification evidence and artifact metadata; redundant integration is pinned to the adjudicated Execution.
- Restrictive configuration merge that prevents repository settings from weakening trusted execution budgets and approval policy; credential-like prompt content is redacted before submission, and config validation emits only a safe summary.

## Significant assumptions and decisions

1. Python is used for portability and cohesive process/state operations; Python 3.10+ is the target.
2. YAML is parsed with PyYAML `safe_load`; JSON remains available for task files and state.
3. Agent CLI command construction is evidence-driven from installed help rather than relying on flags from the sample config.
4. A missing agent allowlist means discover all registered adapters but authorize none automatically. One-Run authorization is explicit and durable.
5. Repository custom roles/profiles and repository agent allowlists require explicit trust.
6. A repository-modifying CLI requires a verified safe permission mode from trusted user settings, or an explicitly configured user-level exception; Worktree isolation is not a security sandbox.
7. Herdr is fail-closed until installed CLI help and official Skill instructions provide a tested command/session contract.
8. Cost is unknown because no provider billing/usage data is available.
9. Nested delegation is disabled by default and its cross-Run resource controller is not enabled in this implementation.

## Risks and open gaps

- No real agent CLI, Herdr CLI, or host Skill loader was available for integration testing. The 52-test suite and CLI round-trip use a controlled mock Codex executable and do not establish provider integration.
- Herdr workspace/tab/pane lifecycle is not implemented; strict Herdr selection returns a diagnostic.
- Host compatibility remains unknown until tested in Claude Code, Codex host, Antigravity, and any additional target environment.
- Authentication status is unknown when a provider lacks a safe non-interactive auth check.
- Provider-specific permission semantics are only as reliable as installed CLI help and trusted configuration; a local Worktree does not establish sandboxing.
- Cross-Run nested delegation budgets/cancellation propagation are not implemented; nested delegation should remain disabled.
- Model and effort effectiveness is recorded as unknown unless the provider reports it.
- Redaction is heuristic; review binary artifacts and exported data before sharing.
