# Agent adapters

## Known agents

`codex`, `claude`, `opencode`, `agy` (Antigravity), `mock`, plus the
test-only `mock-agent-b` (disagreement fixture).

## INTEGRATION STATUS (honest)

Descriptors and argv templates for codex/claude/opencode/agy are compiled
from vendor documentation only. On the 2026-12-14 verification host NO real
agent CLI could be installed (no network, no package manager; see
limitations.md). Only the mock adapter has ever been executed. Real-agent
descriptor fields that could not be probed are `unknown`, and every
real-agent descriptor carries `"integration_status": "documented-only"`. The
mock adapters carry `"integration_status": "integration-tested"`.

## Authorization vs installation

`eligible = installed AND authorized`.

- `agents.allow` present: ONLY listed agents are authorized.
- `agents.allow` absent: default discovery authorizes supported+installed
  agents, EXCEPT the mock test adapters (`mock`, `mock-agent-b`), which
  require an explicit allowlist entry.

## Model / effort selection

Canonical efforts: `low | medium | high | extra_high`. Per-agent effort
mapping lives in the descriptor (`effort_mapping`); codex maps
`extra_high -> xhigh` per vendor docs (unverified). A requested
model/effort that the agent cannot represent is recorded as `unknown` in the
execution record — it is never silently dropped.

## Argv construction

`dlg_adapter_argv AGENT PROMPT MODEL EFFORT` builds the headless invocation
from the descriptor template. The prompt is passed via base64-encoded
tokens because the host shell mangles several quoting constructs; the
wrapper script decodes before exec. The mock adapter echoes
`model=` / `effort=` in its summary, which suite2 asserts to prove
forwarding.

## Output parsing

`dlg_agent_parse_output AGENT OUT_FILE EXIT_CODE` normalizes to
`{"status": "...", "summary": "..."}`:

- process exit 0 -> `completed`, else `failed` (base classification);
- a parseable structured self-report with canonical
  `status` (`completed|failed|blocked`) OVERRIDES the exit-code mapping:
  an agent that exits 0 but reports `status:"failed"` did not complete the
  task (this is what drives disagreement adjudication);
- summary prefers `.summary`, then `.result`, then the raw head (500 bytes).
