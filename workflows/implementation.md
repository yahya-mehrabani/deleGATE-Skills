# Workflow: implementation

1. Read enough of the repository to name files, conventions and the real test command.
2. Plan: usually `implement` → `review` (different agent, `code_review`, read-only). Split implementation only where the parts do not touch the same code.
3. Give every modifying task `verify.commands` that fail when the feature is missing.
4. After `wait`: read the patch yourself and the review findings. Fix confirmed findings with `add-task` (profile `bug_fix`, `depends_on` the implementation).
5. `integrate` in dependency order once the user agrees.

Example: `examples/plan-implementation.json`.
