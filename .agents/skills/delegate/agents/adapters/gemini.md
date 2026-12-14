# Gemini CLI adapter (id: `gemini`)

CLI interface relied upon (documented, non-interactive):
`gemini [-m <model>] -p "<prompt>"`.

**Live-validated against gemini 0.73.0 (2026-12-14):**

- `-m/--model <model>` and `-p/--prompt <string>` exist in `--help` and are
  accepted by the real binary (`-p` takes the prompt as its value).
- WITHOUT credentials the CLI exits **41** with stderr naming the auth env
  vars: `GEMINI_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_GENAI_USE_GCA`.
  Classification: `authentication_failure` (verified live).
- Structured output: version-dependent → conservative.
- Model selection: `-m`. Effort: no verified argument → unsupported.
- Cancellation: process-tree termination.
- Authenticated success path: unvalidated (no provider key).
