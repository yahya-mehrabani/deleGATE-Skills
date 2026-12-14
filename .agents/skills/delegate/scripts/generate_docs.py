#!/usr/bin/env python3
"""Generate per-adapter docs, workflow docs, and example configs."""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)

ADAPTER_DOCS = {
    "claude": """# Claude Code adapter (id: `claude`)

CLI interface relied upon (documented, non-interactive):
`claude -p "<prompt>" --output-format json [--model <model>]`.

- Headless: yes. Structured output: JSON result object (`type: result`).
- Model selection: `--model`. Reasoning effort: **no documented argument** —
  effort requests are rejected explicitly, never dropped silently.
- Cancellation: process-tree termination (SIGTERM → grace → SIGKILL).
- Auth: no reliable non-interactive status check → reported `unknown`.
- Never used: `--permission-mode` escalations, `--dangerously-skip-permissions`,
  or any flag that weakens security controls.
- Output parsing depends on the installed CLI version; parsing is defensive
  and falls back to exit-code + text-tail semantics.
""",
    "codex": """# OpenAI Codex CLI adapter (id: `codex`)

CLI interface relied upon (documented, non-interactive):
`codex exec --json "<prompt>" [-m <model>] [-c model_reasoning_effort=<value>]`.

- Headless: yes (`exec` subcommand). Structured output: JSONL event stream,
  parsed defensively (final agent_message becomes the summary).
- Model selection: `-m/--model`. Effort: canonical → `model_reasoning_effort`
  config override (`extra_high → xhigh`); older CLIs may reject the override —
  surfaced as an error, not retried weakened.
- Auth heuristic: presence of `~/.codex/auth.json` → reported as a heuristic
  signal, clearly labeled; absence → `unknown`.
- Never used: approval-bypass / sandbox-disable flags.
""",
    "opencode": """# OpenCode adapter (id: `opencode`)

CLI interface relied upon (documented, non-interactive):
`opencode run "<prompt>" [--model provider/model]`.

- Headless: yes. Structured output: not established → plain-text summary.
- Model selection: `--model`. Effort: no verified argument → unsupported.
- Cancellation: process-tree termination.
""",
    "gemini": """# Gemini CLI adapter (id: `gemini`)

CLI interface relied upon (documented, non-interactive):
`gemini [-m <model>] -p "<prompt>"`.

- Headless: yes. Structured output: version-dependent → conservative.
- Model selection: `-m`. Effort: no verified argument → unsupported.
- Cancellation: process-tree termination.
""",
    "agy": """# Antigravity adapter (id: `agy`)

Status: discovery-only. No stable documented non-interactive CLI interface
was available when this adapter was written, so every execution capability is
`unknown` and `build_command` refuses with an explicit limitation report
instead of guessing arguments (spec §7.5: unknown ≠ supported).

To enable: validate the installed CLI's actual headless interface, then
implement `build_command`/`parse_output` and flip capabilities with evidence.
Until then Delegate will discover Antigravity and honestly report it as
not executable through this adapter.
""",
    "mock": """# Mock adapter (id: `mock`) — TEST DOUBLE

`scripts/mock_agent.py` simulates an agent CLI deterministically:
`mock_agent.py run --output-format json [--model M] [--effort E] -- "<prompt>"`.

Prompt directives drive behavior: `@mock: write <path> = <text>`,
`@mock: git-commit <msg>`, `@mock: fail`, `@mock: crash`, `@mock: hang <sec>`,
`@mock: unauthenticated`, `@mock: blocked`.

The mock exists so the full orchestration path (state, runtimes, worktrees,
recovery, verification) is testable without real providers. It requires
explicit authorization (`agents.allow: [mock, ...]`) and default discovery
never selects it. Never present mock runs as real agent integrations.
""",
}

WORKFLOWS = {
    "implementation": """# Workflow: implementation

Planning → Architecture (optional) → Implementation → Testing → Independent
Review → Integration → Final Verification.

Typical graph:
- task A: implement (implementer + implementation profile, worktree, verify: tests)
- task B: independent review (reviewer + code_review, depends A)
- task C: integrate (you, after A verified + B findings addressed)

Skills notes: give the implementer precise acceptance criteria and
verification commands; make the reviewer read the collected patch, not the
implementer's summary; integrate only after both.
""",
    "bug-investigation": """# Workflow: bug investigation

Problem Analysis → Independent Investigation (redundant for hard bugs) →
Evidence Collection → Root-Cause Evaluation → Fix Proposal → Optional
Implementation → Verification.

Notes: investigations are read-only (shared isolation is fine); redundant
investigations must not see each other's output; adjudicate root-cause
hypotheses on evidence (reproduction), not eloquence.
""",
    "code-review": """# Workflow: code review

Independent Review (N reviewers, redundancy if high-stakes) → Finding
Collection → Deduplication → Severity Assessment → Adjudication → Final
Review Report.

Notes: reviewers work shared (read-only); deduplicate before adjudicating
(same finding from two agents is one finding with two witnesses, not two
findings); record the adjudication decision with rationale.
""",
    "redundant-research": """# Workflow: redundant research

Task Definition → Researcher A / B / C (independent) → Evidence Comparison →
Conflict Resolution → Synthesis.

Notes: distinct agents where possible; independence beats count; the
comparison structure from `adjudicate` lists per-execution evidence —
triangulate against primary sources before synthesizing.
""",
}

EXAMPLES = {
    "single-agent.yaml": """# Minimal single-agent execution
version: 1
runtime: auto
agents:
  allow: [claude]
execution:
  max_parallel: 1
  isolation: worktree
  timeout_seconds: 1800
""",
    "parallel.yaml": """# Parallel execution across agents with per-agent limits
version: 1
runtime: auto
agents:
  allow: [codex, claude, opencode]
  config:
    codex:
      models:
        - name: gpt-5.1-codex
          efforts: [medium, high]
      task_profiles:
        implementation: { model: gpt-5.1-codex, effort: high }
        code_review:    { model: gpt-5.1-codex, effort: high }
    claude:
      model: claude-opus-4-5
      effort: high
execution:
  max_parallel: 3
  per_agent_concurrency: { codex: 2, claude: 1 }
  isolation: worktree
  timeout_seconds: 1800
delegation:
  default_mode: parallel
""",
    "same-agent-instances.yaml": """# Multiple concurrent instances of the SAME agent
version: 1
agents:
  allow: [codex]
execution:
  max_parallel: 4          # four codex executions may run at once
  per_agent_concurrency: { codex: 4 }
""",
    "redundant.yaml": """# Redundant execution (independent second opinions)
version: 1
agents:
  allow: [codex, claude, opencode]
delegation:
  default_mode: auto       # per-task --redundancy N triggers redundant mode
execution:
  max_parallel: 6
""",
    "custom-role-profile.yaml": """# Custom role/profile are files, not config:
#   .agents/delegate/roles/my-role.md
#   .agents/delegate/profiles/my-profile.md
# They override built-ins of the same name and are treated as untrusted
# until reviewed (security.repository_instructions: require_trust).
version: 1
agents:
  allow: [claude]
security:
  repository_instructions: require_trust
""",
    "explicit-headless.yaml": """# Strict headless runtime (never falls back)
version: 1
runtime: headless
agents:
  allow: [claude]
""",
    "explicit-herdr.yaml": """# Strict Herdr runtime — REQUIRES user-level opt-in first:
#   ~/.agents/delegate.yaml:
#     runtimes:
#       herdr:
#         enabled: true
# Controlling the current session also requires HERDR_ENV=1.
version: 1
runtime: herdr
agents:
  allow: [claude]
""",
    "recovery.yaml": """# Recovery-friendly settings for long runs
version: 1
execution:
  timeout_seconds: 3600
  termination_grace_seconds: 15
resources:
  run_timeout_seconds: 0   # unlimited; rely on per-execution timeouts
  max_output_bytes: 2097152
""",
}


def write_all():
    for name, text in ADAPTER_DOCS.items():
        path = os.path.join(SKILL, "agents", "adapters", f"{name}.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w", encoding="utf-8").write(text)
    for name, text in WORKFLOWS.items():
        open(os.path.join(SKILL, "workflows", f"{name}.md"), "w", encoding="utf-8").write(text)
    ex_dir = os.path.join(SKILL, "examples")
    os.makedirs(ex_dir, exist_ok=True)
    for name, text in EXAMPLES.items():
        open(os.path.join(ex_dir, name), "w", encoding="utf-8").write(text)
    print(f"adapters: {len(ADAPTER_DOCS)}, workflows: {len(WORKFLOWS)}, examples: {len(EXAMPLES)}")


if __name__ == "__main__":
    write_all()
