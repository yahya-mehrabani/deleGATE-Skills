# Runtime Contract v1.0

Every runtime exposes `discover()`, `execute(...)`, `status(...)`, and `cancel(...)` and returns normalized capability/lifecycle data. Runtime IDs are `auto`, `headless`, and `herdr`; `auto` is a selector, not an execution backend.

Required normalized execution states: `created`, `starting`, `submitted`, `running`, `blocked`, `completed`, `failed`, `timed_out`, `cancelled`, `unknown`. A process start is not proof of prompt submission; successful exit is not proof of correctness.

Runtime selection considers authorization, availability, adapter/runtime compatibility, task requirements, and security. Strict selection fails without fallback. Auto fallback is allowed only before an ambiguous submission and only to another authorized compatible runtime; all fallback decisions must be recorded. Cancellation reports requested/accepted/termination-initiated/terminated/outcome-unknown separately.
