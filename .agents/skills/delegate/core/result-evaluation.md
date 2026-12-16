# Result evaluation and independent verification

A Result is the normalized agent report: status, summary, artifacts, evidence, traceability, model/runtime metadata, and human-review flag. Verification is a distinct record describing evidence collected independently of the implementing agent where practical.

Configured `verification.commands` are executed by the local verifier as argv arrays with `shell=False` in the relevant working directory. A passing command set yields `passed`; nonzero commands yield `failed`; no configured independent checks yields `inconclusive`. This mechanism does not replace code review, requirement coverage assessment, or test adequacy review.

The Skill must inspect evidence and artifacts against acceptance criteria. A missing Result is not success. Agent self-reports are not independent proof. Do not mark accepted until independent evidence passes or a reasoned human/Skill adjudication explicitly accepts the result. Preserve inconclusive and failed evidence. Never claim a mocked verification run is a real provider integration.
