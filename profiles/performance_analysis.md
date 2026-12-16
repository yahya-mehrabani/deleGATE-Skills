# Profile: performance_analysis

- **Purpose:** Measure latency, throughput, memory, or algorithmic bottlenecks and propose evidence-backed optimizations.
- **Expected Deliverables:** Benchmark methodology, reproducible measurements, hotspot ranking, and projected impact analysis.
- **Relevant Constraints:** Read-only (`access: read_only`; temporary benchmark output only in temp dirs). Do not guess hotspots without profiling/timing data.
- **Quality Criteria:** Reproducible benchmark commands, variance/noise noted, clear trade-offs of proposed optimizations.
- **Suitable Roles:** `researcher`, `debugger`, `architect`.
- **Verification Requirements:** Re-run benchmark commands independently to confirm measurements before implementing optimizations.
- **Expected Artifact Types:** `research_report`, `log`.
