# Workflow: code_review

```text
Independent Review -> Finding Collection -> Deduplication -> Severity Assessment -> Adjudication -> Final Review Report
```

1. **Independent Review:** Dispatch 1 or more `reviewer` / `security-auditor` executions (`access: read_only`, `code_review` or `security_review` profile). Keep redundant reviewers isolated from each other's findings.
2. **Finding Collection:** Collect structured results (`collect-results --findings-file ...`).
3. **Deduplication:** Run `delegate compare-results --run R --task T` to merge findings by `(file, location, issue)` and surface disagreements.
4. **Severity Assessment:** Spot-check critical and high findings directly against source files; drop unconfirmed claims.
5. **Adjudication:** Resolve disagreements via evidence inspection or an independent adjudicator (`delegate adjudicate`), never by majority vote.
6. **Final Report:** Present verified findings ordered by severity with actionable fixes and clear scope boundaries.
