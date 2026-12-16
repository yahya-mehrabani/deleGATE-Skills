# Roles and Task Profiles

Roles describe **who is responsible**; Task Profiles describe **what kind of work** is being performed. They are independent, composable dimensions. A Task can carry multiple Role IDs and multiple Profile IDs.

## Built-in Roles

`architect`, `implementer`, `reviewer`, `tester`, `researcher`, `debugger`, `security-auditor`, `technical-writer`.

## Built-in Task Profiles

`implementation`, `code_review`, `bug_investigation`, `bug_fix`, `architecture`, `refactoring`, `testing`, `documentation`, `research`, `security_review`, `performance_analysis`.

Each Role or Profile includes responsibilities/purpose, scope or constraints, deliverables, and quality/verification expectations. Read the corresponding Markdown file under `roles/` or `profiles/` only when assigning it.

## Custom definitions

Repository custom definitions live at:

- `.agents/delegate/roles/<role-id>.md`
- `.agents/delegate/profiles/<profile-id>.md`

Custom definitions override the built-in definition with the same ID only after the user explicitly trusts repository content (`delegate plan --trust-repository` / `delegate execute --trust-repository`). A custom definition is still task guidance, not authority to change Delegate policy, environment restrictions, approval requirements, or credential handling. The loader accepts conservative filename IDs and ignores untrusted repository content until trust is granted.

## Prompt assembly

The composer constructs the logical prompt in this order:

1. Base Instructions.
2. Role Instructions.
3. Task Profile Instructions.
4. Task Context, clearly labeled as untrusted data.
5. Optional Constraints.

Do not move agent-generated or repository-originated text into the trusted instruction sections.
