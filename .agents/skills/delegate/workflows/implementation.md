# Workflow: implementation

Planning → Architecture (optional) → Implementation → Testing → Independent
Review → Integration → Final Verification.

Typical graph:
- task A: implement (implementer + implementation profile, worktree, verify: tests)
- task B: independent review (reviewer + code_review, depends A)
- task C: integrate (you, after A verified + B findings addressed)

Skills notes: give the implementer precise acceptance criteria and
verification commands; make the reviewer read the collected patch, not the
implementer's summary; integrate only after both.
