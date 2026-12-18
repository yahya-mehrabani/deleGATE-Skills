# Mock adapter (`mock`) — test fixture

A deterministic fake agent used exclusively by the automated test suite and
E2E demonstrations. It is **not** a real integration and must never be reported
as one.

- Compiled in only when `DELEGATE_ENABLE_MOCK=1`; without it the mock agent is
  invisible to discovery and authorization.
- The executable (`dgate/adapters/mock_agent.py`) supports directives inside
  the task description: `@@MOCK_HANG_SECONDS=n` (simulate long run),
  `@@MOCK_FAIL` (exit non-zero), `@@MOCK_CRASH` (die abruptly),
  `@@MOCK_WRITE:<relpath>` (write a file), and echoes the effective model and
  effort.
