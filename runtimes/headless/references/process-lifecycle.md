# Headless Process Lifecycle Reference

1. **`created` -> `starting`:** Execution JSON persisted, worktree created if `write` + `worktree`.
2. **`starting` -> `submitted`:** Child process spawned (`sh -c '"$@"; echo $? > "$DELEGATE_EXIT_FILE"'`) and stdin/arg/file prompt delivered.
3. **`submitted` -> `running`:** `pid`, `pgid`, `start_time` recorded.
4. **Reconciliation (`delegate status`):**
   - If `exit_code` file exists -> `completed` (`0`) or `failed` (`!= 0`).
   - Else if `pid` alive and `start_time` matches (and not zombie) -> stays `running` (or transitions to `timed_out` after `timeout_seconds` -> SIGTERM -> grace -> SIGKILL).
   - Else (`gone` or `mismatch` without exit file) -> `orphaned` (ambiguous; never auto-retried).
