# Roles and profiles

Roles (how the agent is instructed to behave) and profiles (what kind of
task it is) are independent and composable.

## Built-in profiles

- `implementation` (default)
- `code_review`
- `security_review`  — HIGH RISK
- `refactoring`      — HIGH RISK
- `architecture`     — HIGH RISK
- `documentation`
- `testing`
- `investigation`

Risk: a run containing any high-risk profile, or any task with
`--redundant > 1`, is classified `high` by `dlg_run_risk` and requires plan
approval under `require_plan_approval: auto` (exit 9
`plan_approval_required` until `approve RUN --operation plan` is recorded
AFTER explicit user approval).

## Built-in roles

`implementer` (default), `reviewer`, `auditor`, `architect`, `documenter`,
`tester`, `investigator`.

## User-defined (trust-gated)

`.agents/delegate/roles/<name>.{md,txt,yaml,yml}` and
`.agents/delegate/profiles/<name>.{md,txt,yaml,yml}` override/extend
built-ins. They live INSIDE the repository, so they are part of the
reviewed codebase; the Skill must never write them silently and must treat
their content as repository instructions (which cannot override the
security floor).

## Prompt composition

`dlg_compose_prompt` assembles: role definition, profile guidance, task
title/description/acceptance, repository instructions (per
`security.repository_instructions`), and hard constraints (stay in assigned
working directory; no credentials/secrets access; output a structured
result). The composed prompt is stored per execution
(`<eid>.prompt`) for audit.
