# Configuration Reference (`.agents/delegate.yaml`)

Configuration loads in three layers:
1. Built-in defaults (`scripts/delegate_lib/config.py`)
2. User-level trusted config (`~/.config/delegate/config.yaml` or `$DELEGATE_USER_CONFIG`)
3. Repository-level config (`.agents/delegate.yaml`)

Repository configuration cannot weaken user-level security policies (`environment_policy`, `repository_instructions`, `untrusted_agent_output`, `allow_permission_bypass`, `require_confirmation_for_destructive_actions`, `require_plan_approval`, `nested_delegation`, user `agents.allow` scope, or user `max_parallel`/`timeout_seconds` caps).

Validate anytime with `python3 <skill-dir>/scripts/delegate validate-config`.
See `docs/configuration.md` and `docs/advanced-configuration.md` for full field descriptions, and `examples/` for sample configs.
