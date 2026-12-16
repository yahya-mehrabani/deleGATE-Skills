# Antigravity CLI (`agy`)
Built from the published documentation only; never run against an installed `agy`. Run one small read-only task first and confirm the result parses.
- `-p <prompt> --output-format json --json-schema`, `--model`, `--effort`, `--mode plan|accept-edits`, `--sandbox`.
- No documented sign-in check.
- Headless runs may soft-deny actions and still exit 0; look for that warning.
- The prompt travels on the command line, so it is visible in the local process list and limited to about 128 KB.
