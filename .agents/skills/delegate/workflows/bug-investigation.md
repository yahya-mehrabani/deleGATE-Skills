# Workflow: bug investigation

Problem Analysis → Independent Investigation (redundant for hard bugs) →
Evidence Collection → Root-Cause Evaluation → Fix Proposal → Optional
Implementation → Verification.

Notes: investigations are read-only (shared isolation is fine); redundant
investigations must not see each other's output; adjudicate root-cause
hypotheses on evidence (reproduction), not eloquence.
