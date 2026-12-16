# Installation

The package is stored with a `.txt` suffix on executable sources (a
constraint of the hosting environment's file sync). The installer
materializes real executable scripts.

## From the source tree

```sh
sh install.sh.txt /target/dir     # materializes scripts + tests, chmod +x
cd /target/dir/tests && sh e2e.sh && sh suite2.sh
```

## From the self-extracting archive (dist/)

The verification host has no tar or zip, so the distributed artifact is a
POSIX shell archive:

```sh
sha256sum -c SHA256SUMS           # verify first
sh delegate-skill-2.0.0.shar /target/dir
```

The extractor writes every payload, strips the `.txt` suffix for scripts,
sets exec bits, and prints a per-file SHA256 verification table at the end.

## Requirements

- POSIX sh (the scripts avoid every host-specific construct documented in
  references/limitations.md, so any compliant shell should work)
- `jq` (the host's 1.7.1 subset is enough; standard jq also works)
- coreutils present on the host: cat, sed, awk, tr, head, sha256sum,
  mkdir, od, printf, ls, wc, date, dirname
- `git` only if you use `isolation: worktree` (otherwise tasks fail
  explicitly with `git_unavailable` — by design, never a silent downgrade)
- `herdr` only if you explicitly opt into the herdr runtime

## Uninstall

Delete the target directory. Nothing is installed outside it; runs store
state under `<repo>/.agents/delegate/state/`, which you can delete freely
(it is preserved by `cleanup`/`resume --mode abandon` by design).
