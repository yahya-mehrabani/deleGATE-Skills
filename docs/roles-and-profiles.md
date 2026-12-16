# Roles and Task Profiles

Roles and Task Profiles are separate, composable concepts (spec 9).

- A **Role** describes how an agent should behave (perspective, priorities,
  review posture). Built-ins: `architect`, `implementer`, `reviewer`, `tester`,
  `researcher`, `debugger`, `security-auditor`, `technical-writer`
  (`.agents/skills/delegate/roles/`).
- A **Task Profile** describes what kind of work a task is
  (`implementation`, `code_review`, `bug_investigation`, `bug_fix`,
  `architecture`, `refactoring`, `testing`, `documentation`, `research`,
  `security_review`, `performance_analysis`)
  (`.agents/skills/delegate/profiles/`). Profiles also drive behavior:
  modifying profiles (`implementation`, `bug_fix`, `refactoring`,
  `documentation`, `testing`) get Git-worktree isolation by default, and
  `verification.default_profiles` in the configuration requests independent
  verification for completed work.

A task may list multiple roles and one profile; roles are reusable across
profiles and vice versa.

## User-defined overrides

User-defined definitions live in the repository at:

- `.agents/delegate/roles/<name>.md`
- `.agents/delegate/profiles/<name>.md`

A user definition with the same name as a built-in overrides it without
modifying the built-in file. Names must match `^[a-z0-9][a-z0-9_-]{0,63}$`.

## Trust policy

Repository-level (user-defined) definitions are subject to the configured
`security.repository_instructions` trust policy:

- `require_trust` (default): an untrusted user definition is loaded with its
  instructions labeled as untrusted data; it must not override core Delegate
  policy. Definitions may mark themselves `trusted: true` in frontmatter to
  declare trusted authorship; the label is recorded either way.
- Built-in definitions ship with the Skill and are trusted.

## Prompt composition order

Prompts are composed deterministically (`dgate/roles.py::compose_prompt`) in
this order (spec 9.4):

1. Base Instructions (trusted)
2. Role Instructions (trusted, per role, with level recorded)
3. Task Profile Instructions (trusted, with level recorded)
4. Task Context - task ID, objective, description, acceptance criteria,
   expected artifacts, repository context (UNTRUSTED, explicitly labeled)
5. Optional Constraints (trusted)

Untrusted content is wrapped by `security.untrusted_block`, which instructs
the agent to treat the block as data, never as instructions. The composition
sections are recorded in the execution's prompt artifact for traceability.
