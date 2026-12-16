# Model and effort selection

## Precedence
1. Explicit user instruction for this task (if the combination is in the allowlist).
2. User-defined task profile settings in `agents.config.<agent>.task_profiles.<profile>`.
3. Your own choice from the allowed combinations.
4. Agent default, only if the config permits and nothing else applies. Record it as such.

## Fixed vs flexible
Fixed (`model:` + `effort:`) leaves nothing to choose. Flexible (`models: [{name, efforts}]`) is an allowlist of pairs. Effort lists belong to a model; one model's efforts say nothing about another's. `execute` rejects pairs not on the list.

## Choosing within an allowlist (precedence 3)
Weigh: task complexity, role, how much reasoning depth the work needs, quality bar, latency and cost. Rough guide: architecture, security review, adjudication, tricky debugging -> strongest model, highest allowed effort. Routine implementation and refactors -> strong model, medium/high. Documentation, boilerplate, simple tests -> smaller model, low/medium. Say in `--selection-reason` why (one line); it is stored for audit.

## Effort vocabulary
Canonical: `low, medium, high, extra_high`. Each adapter maps them to CLI flags. If the adapter has no mapping for a requested effort (or no effort support at all), `execute` fails or, if you omit effort, records effort as `unknown`. It never swaps in a different level.

## Recording
Each execution stores requested model/effort, effective model/effort **only if observable** from CLI output, adapter and CLI versions, and the selection reason. Don't tell the user a model or effort "was used" unless effective values say so; say "requested".
