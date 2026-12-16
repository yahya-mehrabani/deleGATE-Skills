# Usage examples

All examples assume the executable is invoked from the repository root and that the named agents are installed, supported, and explicitly authorized for the Run. They do not assert that a given provider or model is available. Replace verification commands with commands appropriate to the repository.

## Single-agent execution

```bash
python3 .agents/skills/delegate/scripts/delegate create-run --request "Inspect docs without changing files" --mode single
# Use the returned Run ID:
python3 .agents/skills/delegate/scripts/delegate authorize-agent --run-id <RUN_ID> --agent codex --reason "User selected Codex for this read-only review"
python3 .agents/skills/delegate/scripts/delegate add-task --run-id <RUN_ID> --task-file .agents/skills/delegate/examples/single-agent.yaml
python3 .agents/skills/delegate/scripts/delegate plan --run-id <RUN_ID>
python3 .agents/skills/delegate/scripts/delegate execute --run-id <RUN_ID>
python3 .agents/skills/delegate/scripts/delegate report --run-id <RUN_ID>
```

## Parallel tasks

```bash
python3 .agents/skills/delegate/scripts/delegate create-run --request "Inspect API and test coverage independently" --mode parallel
python3 .agents/skills/delegate/scripts/delegate authorize-agent --run-id <RUN_ID> --agent codex --reason "User approved Codex for two read-only tasks"
python3 .agents/skills/delegate/scripts/delegate add-task --run-id <RUN_ID> --task-file .agents/skills/delegate/examples/parallel-task-a.yaml
python3 .agents/skills/delegate/scripts/delegate add-task --run-id <RUN_ID> --task-file .agents/skills/delegate/examples/parallel-task-b.yaml
python3 .agents/skills/delegate/scripts/delegate plan --run-id <RUN_ID>
python3 .agents/skills/delegate/scripts/delegate execute --run-id <RUN_ID>
```

## Multiple instances of the same agent / redundant execution

Use `redundant-same-agent.yaml` and create the Run with `--mode redundant`. Repeated `codex` entries are two separate executions, not a single shared session. For different providers, use `redundant-multi-agent.yaml` and authorize both agents. The plan should be reviewed before running because redundant mode is high-risk and may request approval.

```bash
python3 .agents/skills/delegate/scripts/delegate create-run --request "Independently review this design" --mode redundant
python3 .agents/skills/delegate/scripts/delegate authorize-agent --run-id <RUN_ID> --agent codex --reason "User authorized first independent reviewer"
python3 .agents/skills/delegate/scripts/delegate add-task --run-id <RUN_ID> --task-file .agents/skills/delegate/examples/redundant-same-agent.yaml
python3 .agents/skills/delegate/scripts/delegate plan --run-id <RUN_ID>
```

Do not expose one result to another execution before both independent attempts finish. Compare evidence and record an adjudication; do not use majority voting.

## Custom Role and Profile

Copy `custom-role.md` to `.agents/delegate/roles/migration-analyst.md` and `custom-profile.md` to `.agents/delegate/profiles/release_readiness.md`. Review both as untrusted repository content, then explicitly trust repository definitions:

```bash
python3 .agents/skills/delegate/scripts/delegate plan --run-id <RUN_ID> --trust-repository
python3 .agents/skills/delegate/scripts/delegate execute --run-id <RUN_ID> --trust-repository
```

Use these definitions in a task file via `roles: [migration-analyst]` and `profiles: [release_readiness]`. Trust does not allow definitions to override core Delegate policy.

## Explicit Headless runtime

```bash
python3 .agents/skills/delegate/scripts/delegate create-run --request "Run a read-only analysis" --runtime headless --mode single
```

This selects Headless strictly. If the required compatible agent CLI is unavailable, the Run fails with a diagnostic; there is no fallback to another runtime.

## Explicit Herdr runtime

```bash
python3 .agents/skills/delegate/scripts/delegate create-run --request "Inspect current Herdr session" --runtime herdr --mode single
python3 .agents/skills/delegate/scripts/delegate runtime-info --runtime herdr
```

This is explicit opt-in, not proof the runtime can safely execute. When controlling the current Herdr session, `HERDR_ENV=1` is required. The implementation in this release only probes `herdr --help` and fails closed because it does not yet have a validated workspace/tab/pane lifecycle contract. It never falls back to Headless or runs bare `herdr`.

## Recover an interrupted Run

```bash
python3 .agents/skills/delegate/scripts/delegate inspect --run-id <RUN_ID> --reconcile
python3 .agents/skills/delegate/scripts/delegate resume --run-id <RUN_ID>
# Only after inspecting process/runtime reconciliation and resolving ambiguity:
python3 .agents/skills/delegate/scripts/delegate restart-task --run-id <RUN_ID> --task-id <TASK_ID> --reason "Confirmed prior execution is no longer active; authorizing a new attempt"
python3 .agents/skills/delegate/scripts/delegate plan --run-id <RUN_ID>
python3 .agents/skills/delegate/scripts/delegate execute --run-id <RUN_ID>
```

A communication timeout is not proof the prompt was never accepted. An `unknown` attempt must not be automatically repeated. Restart creates a new Execution ID and retains the old attempt and artifacts.
