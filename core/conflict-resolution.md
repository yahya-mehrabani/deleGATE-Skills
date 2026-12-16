# Conflicting results and failed integrations

## Disagreement between agents
Compare evidence quality, requirement coverage, technical correctness, reproducibility, test results, assumptions and contradictions. Counting votes does not decide it: three agents can share one mistake, and the lone dissent may be the one that ran the code.

1. `results <run> --group <id>` to line findings up by location.
2. Settle what you can by looking at the code or running something.
3. Otherwise add an adjudicator task (`"adjudicates": "<id>"`, ideally a different agent) with the question stated precisely.
4. Report what remains disputed as disputed.

## Integration conflicts
`integrate` changes nothing when a patch does not apply or would touch the user's uncommitted work. Explain the conflict and let the user choose: commit or stash their work and integrate again, use `--strategy branch` and merge with Git, or add a task that redoes the change on the new base. Never discard their changes or pick a side without authority.
