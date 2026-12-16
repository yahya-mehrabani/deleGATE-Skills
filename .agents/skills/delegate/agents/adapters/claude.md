# Claude Code adapter

Canonical ID: `claude`. Executable resolution is based on `claude` in PATH. The adapter probes version and help information and only enables flags it observes. It does not assume that a CLI installation implies authentication or permission to write a repository. Headless prompting and output parsing are eligible only when supported by the installed version's observed interface. No local Claude Code executable was available during this implementation's build validation; real integration remains untested.
