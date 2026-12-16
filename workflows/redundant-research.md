# Workflow: redundant_research

```text
Task Definition -> Independent Researchers (A, B, C) -> Evidence Comparison -> Conflict Resolution -> Synthesis
```

1. **Task Definition:** Register a `research` task with `--mode redundant` and observable acceptance criteria.
2. **Independent Researchers:** Start N independent executions (different agents/models when available) using identical objective and untrusted context without sharing intermediate outputs.
3. **Evidence Comparison:** Collect results and run `delegate compare-results` to compare citations, confidence, and contradictions.
4. **Conflict Resolution:** Check primary sources directly on factual disputes; assign an independent adjudicator or document competing trade-offs on architectural judgment calls. Never pick by majority vote alone.
5. **Synthesis:** Consolidate verified facts, confidence levels, explicit disagreements, and artifact paths.
