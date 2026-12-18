#!/usr/bin/env python3
"""mock_agent.py — deterministic fake coding agent used by delegate tests.

Behavior contract (test fixture only):
- Reads the prompt from --prompt-file or stdin.
- Emits one JSON line on stdout:
  {"status": "completed"|"failed", "summary": ..., "findings": [...],
   "effective_model": ..., "effective_effort": ...}
- --model / --effort are echoed back as effective_* (capability validation).
- Unsupported effort -> exit 3 with status failed.
- Behavior directives inside the prompt (used by tests):
    @@MOCK_HANG_SECONDS=<n>   sleep n seconds then complete (timeout tests)
    @@MOCK_FAIL               exit 7 after writing output
    @@MOCK_CRASH              exit before writing output
    @@MOCK_WRITE:<relpath>    create a small file (worktree/artifact tests)
- If the task asks to "write file <relpath>" the mock creates it under cwd
  so worktree diff collection has something to find.
"""

import argparse
import json
import os
import re
import sys
import time

KNOWN_EFFORTS = ["minimal", "low", "medium", "high", "extra_high"]
KNOWN_MODELS = ["mock-fast", "mock-deep"]


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--prompt-file")
    parser.add_argument("--model")
    parser.add_argument("--effort")
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args(argv)

    if args.version:
        print("mock_agent.py 1.0")
        return 0

    if args.prompt_file:
        with open(args.prompt_file, "r", encoding="utf-8") as fh:
            prompt = fh.read()
    else:
        prompt = sys.stdin.read()

    model = args.model
    effort = args.effort
    if effort and effort not in KNOWN_EFFORTS:
        print(json.dumps({"status": "failed", "summary": None, "findings": [],
                          "effective_model": model, "effective_effort": None,
                          "error": "unsupported effort %r" % effort}))
        return 3

    hang = re.search(r"@@MOCK_HANG_SECONDS=(\d+)", prompt)
    if hang:
        time.sleep(int(hang.group(1)))

    write_match = re.search(r"@@MOCK_WRITE:([^\s\\]+)", prompt)
    if write_match:
        rel = write_match.group(1)
        target = os.path.join(os.getcwd(), rel)
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("mock output for %s\n" % rel)

    if "@@MOCK_CRASH" in prompt:
        sys.stderr.write("mock agent crashed on purpose\n")
        return 9

    payload = {
        "status": "completed",
        "summary": "mock completed: %s" % (prompt.strip().splitlines() or ["<empty>"])[0][:120],
        "findings": ["mock finding 1", "mock finding 2"],
        "effective_model": model,
        "effective_effort": effort,
    }
    print(json.dumps(payload))

    if "@@MOCK_FAIL" in prompt:
        sys.stderr.write("mock agent failed on purpose\n")
        return 7
    return 0


if __name__ == "__main__":
    sys.exit(main())
