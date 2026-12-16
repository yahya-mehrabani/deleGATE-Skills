# delegate — multi-agent orchestration package (TECH.V2)

Deterministic execution layer + Skill instructions for orchestrating multiple
AI coding agents (Claude Code, Codex, OpenCode, Antigravity) with planning,
approval gates, dependency-aware scheduling, redundant execution,
adjudication, durable state, and independent verification.

## Layout

```
SKILL.md                  Skill entry point (reasoning workflow + hard constraints)
scripts/delegate.txt      CLI entry point (materialized to scripts/delegate)
scripts/lib/*.sh.txt      Libraries: common, config, state, adapters, compose,
                          execute, results, redundant, worktree, herdr, yaml2json.awk
tests/*.txt               Test harness + two suites (63 automated checks)
references/*.md           10 reference docs, incl. honest limitations.md
install.sh.txt            Installer: materializes .txt -> executable scripts
dist/                     Self-extracting package + SHA256SUMS
```

## Quick start

```sh
./install.sh ~/delegate            # materialize executable scripts
cd ~/delegate
sh scripts/delegate version        # {"ok":true,"version":"2.0.0"}

# in any repository you want to delegate work in:
cat > .agents/delegate.yaml <<'YAML'
version: 1
agents:
  allow: [codex]          # authorization is explicit, never implied
execution:
  isolation: shared       # 'worktree' requires git
YAML

sh scripts/delegate validate-config
RUN=$(sh scripts/delegate create-run --request "add feature X" | jq -r .run_id)
sh scripts/delegate add-task "$RUN" --title "implement feature X"
sh scripts/delegate plan "$RUN"
sh scripts/delegate run "$RUN"          # exits 9 on high-risk plans until approved
sh scripts/delegate report "$RUN"
```

## Honest status (2026-12-14)

- TESTED: the full orchestration machinery, 63/63 automated checks green
  against bundled mock agents (see `references/testing.md`).
- IMPLEMENTED BUT UNVERIFIED: real agent CLIs (codex, claude, opencode,
  agy — not installable on the verification host; descriptors marked
  `documented-only`), herdr runtime (no authoritative install source +
  no network; strict opt-in failure path tested), git worktree isolation
  (no git on host; explicit `git_unavailable` failure path tested).
- No silent fallbacks anywhere: a missing component is a hard, explicit
  error with actionable detail.

Read `references/limitations.md` before trusting any capability claim.
