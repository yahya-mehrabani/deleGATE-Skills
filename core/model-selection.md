# Model and Reasoning-Effort Selection

## Selection Precedence
1. Explicit user instruction for the task (validated against configured allowlist and adapter support).
2. Task-profile override in `agents.config.<agent>.task_profiles.<profile>`.
3. Intelligent selection from configured `models` allowlist based on complexity, role, latency, and cost.
4. Agent CLI default only when no fixed or flexible model restriction exists and policy permits.

## Per-Model Effort Constraints & Canonical Vocabulary
Canonical effort levels: `low`, `medium`, `high`, `extra_high`.
- In flexible `models:` lists, effort lists belong strictly to each model entry (`(model, effort)` pair validation).
- Adapters map canonical efforts to provider flags (`effort_mapping`). If an adapter lacks support or mapping for a requested effort, `delegate execute` refuses rather than silently substituting another level.

## Effective Configuration Recording
Every execution records: `requested` vs `effective` model/effort, `adapter_version`, `cli_version`, and `selection_reason`. Never state that a requested model or effort was applied unless `effective` contains observed CLI evidence; otherwise state `requested` and `effective: unknown`.
