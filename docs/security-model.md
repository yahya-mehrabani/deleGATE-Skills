# Security model

**Protects against:** instructions planted in repositories or agent output changing policy; an untrusted repository widening access; unintended credential inheritance; overwriting your uncommitted work; blind re-runs of actions that may have happened; unapproved fan-out, verification commands, full permission or deletion.

**Does not protect against:** a malicious agent CLI; an agent reading anything your account can read (worktrees are not sandboxes); network exfiltration where the CLI allows network; secrets that match no redaction pattern; verification commands running agent-written code; an orchestrator that records an approval the user did not give.

For stronger isolation, run Delegate inside a container or VM.

| Permission | Claude | Codex | OpenCode | agy |
|---|---|---|---|---|
| read_only | only read tools | read-only sandbox | permission rules | plan mode |
| workspace_write | accept edits | workspace sandbox | permission rules | accept edits, sandbox |
| full | skips permission checks | bypasses sandbox and approvals | auto approve | skips permission checks |

`full` is off unless enabled in user config and approved per run.
