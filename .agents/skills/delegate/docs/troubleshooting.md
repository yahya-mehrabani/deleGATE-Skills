# Troubleshooting

## `No installed, supported, authorized agent`

Run `delegate discover-agents`. Check `installed`, `supported`, and `authorized` independently. An executable must expose a recognized non-interactive prompt interface and must be authorized through trusted `agents.allow`, an explicitly trusted repository allowlist, or a one-Run `authorize-agent` approval.

## Agent installed but `supported: false`

The installed version's `--help` output did not prove a safe non-interactive prompt interface. Inspect the actual CLI documentation and add a versioned adapter fixture; do not guess flags.

## Requested model or effort rejected

The adapter could not prove the option or accepted value from installed help, or the configured per-model effort allowlist disallows it. Omit the unsupported request or install/configure a provider version that advertises the capability. Delegate does not silently downgrade.

## Repository-modifying task blocked by permission policy

The selected CLI does not expose a verified safe permission profile, or the trusted user-level permission mode is unset. Configure a documented safe mode only when advertised by the installed CLI help, or use another adapter/runtime. A Worktree is not a sandbox and does not justify bypassing the permission requirement.

## Worktree isolation unavailable

The project root is not inside a Git repository, or Git Worktree creation failed. The default is to stop. Shared isolation requires explicit task selection and a per-Task approval.

## Herdr unavailable

Check explicit opt-in, `HERDR_ENV=1` when controlling the current Herdr session, and the installed official Herdr Skill. This version does not yet execute through Herdr because it has no verified workspace/tab/pane command adapter. Strict Herdr mode intentionally fails; it does not fall back.

## Task not accepted after agent says completed

Inspect the separate Verification record. Missing or inconclusive independent evidence leaves the Task unaccepted. For redundant Tasks, compare independent outputs and evidence, then record an explicit adjudication reason.

## Run is `partial` or Task is `blocked`

Read `delegate report`, inspect Task dependencies and Execution errors, and distinguish failed prerequisites from completed-but-unaccepted prerequisites. Successful independent Tasks and artifacts are preserved.

## Execution state is `unknown`

Use `delegate inspect --run-id <id> --reconcile`. Do not retry until you establish whether the provider accepted the prompt and whether the process/session is still active. If process identity cannot be verified on the OS, Delegate intentionally avoids signaling it.
