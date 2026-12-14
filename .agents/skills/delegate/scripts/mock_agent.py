#!/usr/bin/env python3
"""Mock agent CLI — a deterministic test double for end-to-end runs.

This is NOT a real AI agent. It exists so the Delegate orchestration system
can be exercised (state, runtimes, results, worktrees, recovery) without any
real provider, in tests and demos. It must be explicitly authorized via
``agents.allow: [mock]``; default discovery does not select it.

Protocol:
  mock_agent.py --version
  mock_agent.py run [--model M] [--effort E] [--output-format json] -- "<prompt>"

Directives inside the prompt (test DSL):
  @mock: write <rel-path> = <text>     create/overwrite a file in cwd
  @mock: git-commit <message>          commit all changes in cwd (if repo)
  @mock: fail                          emit failure JSON, exit 3
  @mock: crash                         emit traceback to stderr, exit 101
  @mock: hang <seconds>                sleep before completing
  @mock: unauthenticated               exit 42 (authentication failure)
  @mock: blocked                       emit blocked status JSON, exit 0
"""

import argparse
import json
import os
import subprocess
import sys
import time


def do_run(args):
    prompt = args.prompt or ""
    directives = [line.strip() for line in prompt.splitlines() if line.strip().startswith("@mock:")]
    actions = []
    files_changed = []

    for directive in directives:
        body = directive[len("@mock:"):].strip()
        if body.startswith("write "):
            rest = body[len("write "):].strip()
            if "=" in rest:
                path, content = rest.split("=", 1)
                path = path.strip()
                content = content.strip()
                os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True) if os.path.dirname(path) else None
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(content + "\n")
                actions.append(f"write {path}")
                files_changed.append(path)
        elif body.startswith("git-commit "):
            message = body[len("git-commit "):].strip()
            try:
                subprocess.run(["git", "add", "-A"], cwd=os.getcwd(), capture_output=True, check=True)
                completed = subprocess.run(["git", "commit", "-m", message], cwd=os.getcwd(), capture_output=True, check=False)
                actions.append(f"git-commit exit={completed.returncode}")
            except Exception as exc:
                actions.append(f"git-commit error={exc}")
        elif body == "fail":
            print(json.dumps({"status": "failed", "summary": "mock directive: fail"}))
            return 3
        elif body == "crash":
            print("Traceback (most recent call last):", file=sys.stderr)
            print("RuntimeError: mock directive: crash", file=sys.stderr)
            return 101
        elif body.startswith("hang"):
            seconds = float(body.split()[1]) if len(body.split()) > 1 else 60
            time.sleep(seconds)
        elif body == "unauthenticated":
            print("mock agent is not authenticated", file=sys.stderr)
            return 42
        elif body == "blocked":
            print(json.dumps({"status": "blocked", "summary": "mock directive: blocked"}))
            return 0

    summary = (
        f"Mock run completed. Model={args.model or 'default'} Effort={args.effort or 'default'}. "
        f"Applied {len(actions)} directive(s): {', '.join(actions) if actions else 'none'}. "
        f"Files changed: {', '.join(files_changed) if files_changed else 'none'}."
    )
    print(json.dumps({
        "status": "completed",
        "summary": summary,
        "model": args.model,
        "effort": args.effort,
        "findings": actions,
        "artifacts": [{"type": "log", "path": "artifacts/mock.log"}] if actions else [],
    }))
    return 0


def main():
    parser = argparse.ArgumentParser(prog="mock-agent")
    parser.add_argument("--version", action="store_true")
    sub = parser.add_subparsers(dest="command")
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--model", default=None)
    run_parser.add_argument("--effort", default=None)
    run_parser.add_argument("--output-format", default="text")
    run_parser.add_argument("prompt", nargs="*", default=[])
    args = parser.parse_args()

    if args.version:
        print("mock-agent 1.0.0")
        return 0
    if args.command == "run":
        args.prompt = args.prompt[0] if args.prompt else ""
        if args.prompt.startswith("--"):
            # The runtime passes the prompt after "--"; argparse may mangle
            # prompt strings beginning with dashes, so recover them.
            args.prompt = " ".join(sys.argv[sys.argv.index("--") + 1:]) if "--" in sys.argv else args.prompt
        return do_run(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
