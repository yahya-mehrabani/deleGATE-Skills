# Mock adapter (id: `mock`) — TEST DOUBLE

`scripts/mock_agent.py` simulates an agent CLI deterministically:
`mock_agent.py run --output-format json [--model M] [--effort E] -- "<prompt>"`.

Prompt directives drive behavior: `@mock: write <path> = <text>`,
`@mock: git-commit <msg>`, `@mock: fail`, `@mock: crash`, `@mock: hang <sec>`,
`@mock: unauthenticated`, `@mock: blocked`.

The mock exists so the full orchestration path (state, runtimes, worktrees,
recovery, verification) is testable without real providers. It requires
explicit authorization (`agents.allow: [mock, ...]`) and default discovery
never selects it. Never present mock runs as real agent integrations.
