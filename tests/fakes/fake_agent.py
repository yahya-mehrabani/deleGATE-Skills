"""Stand-ins for the agent CLIs: same argument and output shapes, scripted behaviour.

A task objective may carry directives, one per line:
  FAKE:write:<path>:<text>   FAKE:sleep:<seconds>      FAKE:exit:<code>:<stderr>
  FAKE:invalid               FAKE:status:<blocked|failed>
  FAKE:log:<file>            FAKE:env:<file>           FAKE:child:<pidfile>
  FAKE:say:<text>
"""
import json
import os
import subprocess
import sys
import time


def directives(prompt):
    task = prompt.split("# Task\n", 1)[-1].split("\nAcceptance criteria:", 1)[0]
    return [line[5:].split(":", 2) for line in task.splitlines() if line.startswith("FAKE:")]


def act(prompt, agent):
    """Carry out directives. Returns the report dict, or None for an unstructured answer."""
    summary, status, invalid = f"{agent} finished the task", "completed", False
    findings = []
    for parts in directives(prompt):
        name, args = parts[0], parts[1:]
        if name == "write":
            os.makedirs(os.path.dirname(args[0]) or ".", exist_ok=True)
            with open(args[0], "w") as handle:
                handle.write(args[1] + "\n")
        elif name == "log":
            with open(args[0], "a") as handle:
                handle.write(f"start {time.time()}\n")
        elif name == "sleep":
            sys.stderr.write("working\n")
            sys.stderr.flush()
            time.sleep(float(args[0]))
        elif name == "env":
            with open(args[0], "w") as handle:
                json.dump(sorted(os.environ), handle)
        elif name == "child":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
            with open(args[0], "w") as handle:
                handle.write(str(child.pid))
        elif name == "exit":
            sys.stderr.write((args[1] if len(args) > 1 else "boom") + "\n")
            sys.exit(int(args[0]))
        elif name == "invalid":
            invalid = True
        elif name == "status":
            status = args[0]
        elif name == "say":
            summary = ":".join(args)
            findings.append({"severity": "low", "title": summary, "detail": "", "location": "app.py:1"})
    for parts in directives(prompt):
        if parts[0] == "log":
            with open(parts[1], "a") as handle:
                handle.write(f"end {time.time()}\n")
    if invalid:
        return None
    return {"status": status, "summary": summary, "findings": findings,
            "evidence": [{"type": "command", "description": "stand-in claims it checked"}],
            "unresolved_questions": []}


def marked(report):
    if report is None:
        return "I am done, trust me."
    return f"Done.\nDELEGATE_RESULT_BEGIN\n{json.dumps(report)}\nDELEGATE_RESULT_END"


def option(args, name):
    return args[args.index(name) + 1] if name in args else None


def emit(value):
    print(json.dumps(value), flush=True)


def main(agent):
    args = sys.argv[1:]
    if args == ["--version"]:
        print(f"{agent} 9.9.9")
    elif agent == "claude" and args[:2] == ["auth", "status"]:
        emit({"loggedIn": True})
    elif agent == "codex" and args[:2] == ["login", "status"]:
        print("Logged in using ChatGPT")
    elif agent == "opencode" and args[:2] == ["auth", "list"]:
        print("1 credential")
    elif agent == "claude":
        report = act(sys.stdin.read(), agent)
        emit({"type": "result", "subtype": "success", "is_error": False, "result": marked(report),
              "structured_output": report, "session_id": "s-1", "total_cost_usd": 0.02,
              "modelUsage": {option(args, "--model") or "claude-default": {}}})
    elif agent == "codex":
        os.chdir(option(args, "-C"))
        report = act(sys.stdin.read(), agent)
        final = json.dumps(report) if report else "I am done, trust me."
        with open(option(args, "-o"), "w") as handle:
            handle.write(final)
        emit({"type": "thread.started", "thread_id": "t-1"})
        emit({"type": "item.completed", "item": {"type": "agent_message", "text": final}})
        emit({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}})
    elif agent == "opencode":
        os.chdir(option(args, "--dir"))
        report = act(sys.stdin.read(), agent)
        emit({"type": "text", "sessionID": "ses-1", "part": {"type": "text", "text": marked(report)}})
        emit({"type": "step_finish", "sessionID": "ses-1", "part": {"cost": 0.01, "tokens": {"input": 3}}})
    elif agent == "agy":
        report = act(option(args, "-p"), agent)
        emit({"status": "SUCCESS", "response": marked(report), "structured_output": report,
              "conversation_id": "c-1", "usage": {}})
