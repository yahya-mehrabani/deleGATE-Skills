# Profile: bug_investigation

- **Purpose:** Reproduce a reported defect and determine its demonstrated root cause before making edits.
- **Expected Deliverables:** Reproduction steps, root-cause proof (`file:line`), explanation of symptoms, and recommended fix strategy.
- **Relevant Constraints:** Read-only (`access: read_only`). Any temporary instrumentation must not persist in repository state.
- **Quality Criteria:** Root cause experimentally reproduced and accounts for all symptoms; competing hypotheses addressed.
- **Suitable Roles:** `debugger`, `researcher`.
- **Verification Requirements:** Orchestrator confirms reproduction command/evidence independently before spawning a `bug_fix` task.
- **Expected Artifact Types:** `research_report`, `log`.
