# Configuration reference

Primary repository configuration: `.agents/delegate.yaml`. If absent, built-in defaults apply. Trusted user-level configuration: `~/.config/delegate/config.yaml`.

```yaml
version: 1
runtime: auto
agents:
  # Explicit allowlist is an authorization policy. If absent, adapters are
  # discovered, but still require per-Run authorization.
  allow: [codex, claude, opencode]
  config:
    codex:
      models:
        - name: gpt-6
          efforts: [medium, high, extra_high]
        - name: gpt-6-mini
          efforts: [low, medium, high]
      task_profiles:
        implementation: {model: gpt-6, effort: high}
execution:
  max_parallel: 3
  per_agent_parallel: {codex: 2}
  isolation: worktree
  timeout_seconds: 1800
  termination_grace_seconds: 5
  max_output_bytes: 1048576
  max_artifact_bytes: 52428800
  max_run_seconds: 14400
delegation:
  default_mode: auto
  require_plan_approval: auto
  require_confirmation_for_destructive_actions: true
  redundant_count: 2
security:
  environment_policy: allowlist
  environment_allowlist: [PATH, HOME, USER, LOGNAME, TMPDIR, TEMP, LANG, LC_ALL]
  repository_instructions: require_trust
  untrusted_agent_output: true
  require_worktree_for_modifications: true
  herdr_opt_in: false
context:
  max_summary_chars: 12000
  max_transfer_chars: 24000
  retain_transcripts: true
recursion:
  enabled: false
  max_depth: 0
```

The model names above are examples only. They are never assumed to exist. A task may request a model or effort only when the installed adapter help and configured model/effort allowlist establish that the combination is valid. An unsupported or unknown value fails instead of being silently downgraded.

## Runtime

`runtime` is `auto`, `headless`, or `herdr`. `auto` prefers a usable Headless runtime and considers Herdr only after user-level opt-in and capability proof. An explicit task/run selection of `headless` or `herdr` is strict. A project-level `runtime: herdr` does not itself authorize the user's session.

Herdr opt-in may be granted in trusted user config (`security.herdr_opt_in: true`) or explicitly for one Run with `create-run --runtime herdr`. If the current process is inside a Herdr session, `HERDR_ENV=1` is additionally required to control it.

## Agent authorization vs. configuration

- `agents.allow` is an allowlist of authorized canonical IDs.
- `agents.config` holds model/effort choices and provider options.
- No allowlist means default discovery of all registered adapters, not automatic permission to execute them.
- A one-Run approval from `delegate authorize-agent` grants only the selected agent for that Run.
- Repository-level allowlists are untrusted until the user calls discovery/planning with `--trust-repository`; they cannot override a trusted user allowlist.

For commands that modify the repository, configure a documented safe permission mode in trusted user-level `agents.config.<agent>.permission_mode` only if the installed CLI help advertises it. Do not set permissive flags merely to make a task run. `security.allow_unverified_agent_permissions` is a trusted user-level exception and should be avoided.

## Security and budget merge rules

Repository settings may tighten but cannot weaken the trusted user-level baseline. The repository cannot broaden the user-level environment allowlist, disable untrusted-output treatment, opt into Herdr, grant permission-control exceptions, relax destructive-action confirmation, reduce plan approval, raise concurrency/time/output/artifact budgets, shorten the trusted termination grace period, expand context limits, or re-enable transcript retention when the user has disabled it. It may add redaction patterns but cannot remove user-defined ones. Repository configuration may narrow per-agent concurrency and the global budgets. Invalid or contradictory values fail `validate-config`.

See `advanced-configuration.md` for resource and recursion controls.
