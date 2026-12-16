# Runtime contract

Every runtime implements the same interface (`dgate/runtimes/base.py`):

| Method | Meaning |
|---|---|
| `id` | Canonical runtime ID (`headless`, `herdr`) |
| `is_available(config)` | `(bool, reason)` — availability check |
| `start(execution, task, prompt_file, config, store)` | Spawn/attach; returns status updates incl. process handle/argv |
| `poll(execution, config, store)` | `(updates, normalized_status, payload)`; normalized ∈ `running/completed/failed/timed_out/blocked/unknown` |
| `cancel(execution, config)` | Outcome dict with `outcome` ∈ `requested/accepted/termination_initiated/terminated/unknown` |
| `capabilities()` | Declared capability dict (unknowns stay explicit) |

Runtimes are interchangeable from the orchestrator's perspective: the
orchestrator never inspects provider-specific fields. A future runtime (or an
MCP-based one) implements the same contract and registers itself.

## Selection (`runtime: auto|headless|herdr`)

- `auto` (default): prefer `headless` when available; may fall back to an
  authorized alternative, recorded as `fallback_from` on the execution.
- `headless` / `herdr`: strict. If unavailable or unauthorized → error with an
  actionable message. **Never a silent fallback.**
- Herdr additionally requires `runtimes.herdr.authorized: true` (explicit
  opt-in) and, for controlling the current session, `HERDR_ENV=1` in the
  environment (`check_current_session_control`).
