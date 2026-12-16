# Workflow: implementation

```text
Planning -> (Architecture, optional) -> Implementation -> Testing -> Independent Review -> Integration -> Final Verification
```

1. **Planning:** Decompose independent modules into separate tasks; assign isolated `worktree` per write task.
2. **Architecture (optional):** Add an `architecture` task when changes span multiple modules or alter public contracts; gate implementation tasks on its acceptance.
3. **Implementation:** Assign `implementer` role with `implementation` profile.
4. **Testing:** Assign `tester` role (`testing` profile) or run orchestrator test checks independently against each worktree.
5. **Independent Review:** Assign `reviewer` (prefer a different agent/model from the implementer when multiple agents are authorized) using `code_review` profile.
6. **Integration:** Verify acceptance + approval gate, run `delegate integrate --dry-run` then `delegate integrate`.
7. **Final Verification:** Run the integrated test/build suite in the merged workspace before reporting completion.
