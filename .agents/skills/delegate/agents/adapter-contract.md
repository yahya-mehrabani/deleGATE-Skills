# Agent Adapter Contract (v1)

Provider-specific behavior belongs in an Agent Adapter. The orchestration engine must use canonical IDs and normalized capability/invocation/output contracts.

## Interface

`delegate_lib.adapters.base.AgentAdapter` currently defines:

- `agent_id`, display identity, executable name, adapter version
- `discover() -> Capability`: executable/version/authentication/capabilities/limitations
- `build_invocation(prompt, task, config, cwd) -> Invocation`: argv, cwd, allowlisted env, stdin payload, metadata
- `parse_output(stdout, stderr, exit_code, config) -> ParsedOutput`: normalized summary, evidence, status, warnings, error

Adapters must not shell-expand arguments. Commands are argv arrays and must preserve working-directory and environment constraints. Authentication and unsupported capabilities must remain explicitly unknown rather than being guessed.

## Capability rules

Capability descriptors are version-aware and expose execution support for headless operation, structured output, model selection, effort selection, cancellation, permissions, and any continuation features. Use values `supported`, `unsupported`, or `unknown`. A `--help` flag is evidence for syntactic capability only, not necessarily safety or successful operation. Do not claim support without reliable evidence.

## Development steps

1. Add a provider module under `scripts/delegate_lib/adapters/` and register it in `registry.py`.
2. Implement executable discovery and safe `--version`/`--help` probes. Never invoke a bare TUI.
3. Parse only actual help output for command and flag support. Add fixture-driven tests for old/new CLI versions.
4. Construct a minimal safe command with no bypass flags. Use stdin for prompts where supported and never put credentials in argv.
5. Normalize JSON/JSONL/text output without assuming a provider's success claim proves correctness.
6. Classify authentication, permission, configuration, runtime, timeout, and process errors.
7. Implement cancellation only when the provider offers a safe documented mechanism; otherwise advertise `unknown`/`unsupported`.
8. Record effective model/effort only when the provider confirms them.

## Current adapters

Claude Code, Codex, OpenCode, Gemini CLI, and Antigravity adapters exist as help-driven adapters. Their local behavior is unverified until the actual executable is installed and tested. An installed CLI without a validated noninteractive prompt path is not eligible.
