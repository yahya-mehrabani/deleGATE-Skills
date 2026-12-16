# Agent, model, and effort selection

Discover registered adapters and inspect their installed CLI versions/help before planning. Installation only establishes availability; it does not authorize an agent. The absence of `agents.allow` means discovery of supported installed adapters, not automatic permission to execute one. Use the per-Run `authorize-agent` operation or a trusted allowlist.

Model and effort are optional. Only select a model when the adapter advertises a model-selection flag and configuration allows the model; only select effort when the installed CLI advertises the relevant option and accepted value or a trusted explicit mapping exists. Unknown stays unknown. Never substitute a different model or effort when a requested combination is unsupported. Record requested and effective values separately; effective values remain unknown unless provider output confirms them.

Current adapter probes use executable resolution, `--version`, and help output. Authentication remains unknown if no safe noninteractive provider status check exists. An adapter may be discovered but remain ineligible because its headless prompt interface or required security capabilities are unknown.
