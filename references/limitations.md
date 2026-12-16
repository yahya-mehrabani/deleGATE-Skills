# Limitations (honest gap report)

Validated on 2026-12-14 on a minimal sandbox host. Everything below is a
fact about that host or about what could NOT be verified, stated so nobody
mistakes documented behavior for tested behavior.

## Installations that are impossible on the verification host

- **herdr**: the governing spec defines no authoritative install source
  (no URL, package, or binary origin), and the host has no usable network
  (`/dev/tcp` connects but transfers zero bytes; no curl/wget/npm/pip/apt).
  herdr therefore CANNOT be installed or exercised here. The runtime layer
  implements the full opt-in contract and fails strictly
  (`herdr_unavailable`, rc 1) — that failure path IS tested; herdr itself
  is not.
- **Real agent CLIs (codex, claude, opencode, agy)**: same network/package
  facts. Not installable, not executed. Their capability descriptors are
  compiled from vendor documentation only and are marked
  `integration_status: "documented-only"` with unprobed fields `unknown`.
- **git**: absent from the host. Worktree isolation, diff review, and
  worktree cleanup are implemented but UNTESTABLE here; the tested behavior
  is the explicit `git_unavailable` failure (never a silent downgrade to
  shared isolation).

## Packaging note

No `tar` or `zip` binary exists on the host, so a conventional tar.gz/zip
archive cannot be produced in this environment. The distributed artifact is
a POSIX self-extracting shell archive (`install.sh` + embedded payloads)
with a SHA256SUMS manifest; checksums are computed with `sha256sum`.

## Verified host capabilities (bash/jq subset)

- `jq` is a 1.7.1 subset: works: `-n --arg --argjson -s -e -r //`, merge
  `.[0]*.[1]`, `.[$var]=`; FAILS: object construction `{($id):$st}`,
  unquoted access to hyphenated keys (use `.tasks["id"]`).
- Shell quirks worked around in code (each verified by a probe):
  - `"$@"` / `"${arr[@]}"` in COMMAND position join all parameters into one
    command string (argument position is fine).
  - `$!` is always 0 and `&` runs synchronously (no real backgrounding).
  - Top-level argv beyond the 9th argument arrives EMPTY (functions are
    unaffected) — hence the 9-argument CLI cap and the split `task-set`.
  - `$$` in a subshell equals the parent pid -> IDs come from a shared
    append-only counter file + sha256sum, not from pids.
  - Negated glob `[!0-9]` matches digits -> integer validation uses
    `tr -d '0123456789'` residue.
  - `command -v NAME` fails for PATH entries -> `dlg_have_cmd` uses `type`.
  - `awk -f` unavailable -> YAML parser passes program text as an argument.
  - awk: nested calls `f(g(x))` and `return f(x)` silently misbehave ->
    every call result is assigned to a temp var; `next` on the LAST record
    truncates END output -> never used; BEGIN initializes counters.
  - sed/awk `gsub` backslash replacement is a silent no-op -> shell
    pattern substitution or char-by-char escaping instead.
  - `tr` octal escapes are broken; `tr -d '\n'` / `tr -d '0-9'` work.
  - `chmod` appears as a silent no-op in listings but IS required and
    effective for exec bits (build step must chmod after every rewrite).
  - Arithmetic `$(( ))` containing quoted nested `$( )` misparses ->
    temp-var decomposition.
  - `for v in <literal containing ==>` is a parse error -> tokens are
    expanded from a variable.
  - `/dev/urandom` absent; `/dev/tcp` connects but transfers zero bytes.
  - `dlg_fail_json` inside `$( )` only exits the subshell -> callers must
    re-raise error JSON and exit codes at top level (done in
    `create-execution`, `run`, agent selection, and the plan gate).

## What this means for users

- Scheduling, state, adjudication, security-floor enforcement, recovery,
  and the CLI surface are TESTED (63 automated checks, all green).
- Everything involving a real agent CLI, herdr, or git worktrees is
  IMPLEMENTED BUT UNVERIFIED. Expect the strict, explicit failure paths
  (never silent fallbacks) when those components are absent.
