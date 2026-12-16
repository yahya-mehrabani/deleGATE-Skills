# Workflow: code review

1. Decide what is under review. A read-only task runs in the user's directory, and so sees uncommitted work, when its agent enforces read-only access (`discover`) and nothing it depends on changes files. Otherwise it runs in a worktree holding committed state only: put the uncommitted diff in `untrusted_context`.
2. Use `code_review` / `reviewer`, or `security_review` / `security-auditor`. State the base commit or files.
3. High stakes: `redundancy` across two or three agents, then `results --group`.
4. Open the cited lines for every serious finding. Report confirmed, rejected and unverified findings separately.

Example: `examples/plan-redundant-review.json`.
