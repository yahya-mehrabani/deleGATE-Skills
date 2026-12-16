# Choosing agents, models and effort

Precedence, applied by the script:
1. The user's explicit instruction: set `model`/`effort` with `"model_source": "user"`. Use that value only for things the user really said.
2. The user's `task_profiles` entry for this agent.
3. Your choice (`model`, `effort`, and `selection_reason`).
4. The agent's fixed configuration, the first allowed combination, or the CLI's default.

Configured `model`/`models` form an allowlist. Unsupported combinations are errors, never silently swapped.

Canonical effort: `minimal, low, medium, high, extra_high, max`. Not every agent supports every value; `discover` shows each mapping.

When you choose, weigh the task's difficulty and cost of being wrong against latency and price: mechanical edits and docs need little; design, debugging and security review justify more. For review, prefer a different agent from the author, because a second model is less likely to share the same blind spot. Check `limitations` in `discover` before relying on a capability (for example, `agy` is untested against a real install).

Executions record requested and effective model/effort. `null` means not observable: report it as unknown, not as applied.
