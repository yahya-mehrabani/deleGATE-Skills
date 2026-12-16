#!/usr/bin/env python3
"""Portable end-to-end self-test for scripts/delegate using a harmless fake CLI agent.

Run from anywhere: python3 scripts/selftest.py
Creates and removes a temporary git repository; safe for host-compatibility smoke validation.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLI = str(Path(__file__).resolve().parent / "delegate")
fails: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if (extra and not cond) else ""))
    if not cond:
        fails.append(name)


def run_cli(*args: str, env: dict[str, str] | None = None, ok: bool | None = None) -> dict:
    merged_env = {**os.environ, **(env or {}), "DELEGATE_ADAPTER_DIRS": ADIR}
    proc = subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, cwd=REPO, env=merged_env)
    try:
        payload = json.loads(proc.stdout)
    except Exception:
        payload = {"_raw": proc.stdout, "_err": proc.stderr}
    if ok is not None:
        check(f"cli {' '.join(args[:2])} exit {'ok' if ok else 'refused'}", (proc.returncode == 0) == ok, json.dumps(payload)[:300])
    return payload


def wait_for(run_id: str, pred, timeout: float = 20.0) -> dict:
    end = time.time() + timeout
    last = {}
    while time.time() < end:
        last = run_cli("status", "--run", run_id)
        if pred(last):
            return last
        time.sleep(0.25)
    return last


tmp = Path(tempfile.mkdtemp(prefix="delegate-selftest-"))
REPO = tmp / "repo"
ADIR = str(tmp / "adapters")

try:
    REPO.mkdir()
    (tmp / "adapters").mkdir()
    sh = lambda *cmd: subprocess.run(cmd, cwd=REPO, check=True, capture_output=True)
    sh("git", "init", "-q")
    sh("git", "config", "user.email", "selftest@example.com")
    sh("git", "config", "user.name", "Delegate Selftest")
    (REPO / "README.md").write_text("baseline\n", encoding="utf-8")
    sh("git", "add", ".")
    sh("git", "commit", "-qm", "init")

    fake_adapter = {
        "schema_version": "1.0",
        "id": "fake",
        "display_name": "Fake Agent",
        "executable": "sh",
        "adapter_version": "2.0",
        "herdr_kind": "codex",
        "supported_runtimes": ["headless", "herdr"],
        "verified": True,
        "verified_against_version": "1.0.0",
        "version_args": ["-c", "echo fake 1.0.0"],
        "capabilities": {
            "headless": True,
            "herdr": True,
            "structured_output": False,
            "model_selection": True,
            "effort_selection": True,
            "cancellation": True,
            "permission_config": True,
            "session_continuation": False,
        },
        "headless": {
            "argv": [
                "sh",
                "-c",
                (
                    "cat > prompt_seen.txt; "
                    'echo "api_key=sk-abcdefghijklmnop12345"; '
                    'echo "SECRET_IN_ENV=${MY_SECRET:-absent}"; '
                    "echo work > produced.txt; "
                    "sleep ${FAKE_SLEEP:-0}; "
                    "exit ${FAKE_EXIT:-0}"
                ),
            ],
            "prompt_via": "stdin",
            "model_args": [],
            "effort_args": ["--unused-effort", "{effort}"],
            "permission_args": {"read_only": [], "write": []},
            "output_parser": "text",
        },
        "effort_mapping": {"low": "low", "high": "high"},
        "env_allow": [],
        "limitations": ["Harmless test adapter."],
    }
    (tmp / "adapters" / "fake.json").write_text(json.dumps(fake_adapter), encoding="utf-8")
    (REPO / ".agents").mkdir()
    cfg_path = REPO / ".agents" / "delegate.yaml"
    good_cfg = (
        "version: 1\n"
        "runtime: headless\n"
        "agents:\n"
        "  allow: [fake]\n"
        "execution:\n"
        "  max_parallel: 2\n"
        "  timeout_seconds: 60\n"
        "  kill_grace_seconds: 1\n"
        "security:\n"
        "  env_allow: [FAKE_SLEEP, FAKE_EXIT]\n"
    )
    cfg_path.write_text(good_cfg, encoding="utf-8")

    # 1. Config & discovery
    j = run_cli("validate-config", ok=True)
    check("config valid", j["ok"])
    cfg_path.write_text(
        good_cfg.replace("agents:\n  allow: [fake]\n", "agents:\n  allow: [fake]\n  config:\n    fake:\n      model: m\n      effort: turbo\n"),
        encoding="utf-8",
    )
    j = run_cli("validate-config", ok=False)
    check("bad effort rejected", any("turbo" in e for e in j["errors"]))
    cfg_path.write_text(good_cfg.replace("runtime: headless", "runtime: invalid_rt"), encoding="utf-8")
    j = run_cli("validate-config", ok=False)
    check("bad runtime rejected", any("runtime" in e for e in j["errors"]))
    cfg_path.write_text(good_cfg, encoding="utf-8")

    j = run_cli("discover-agents", "--no-auth-probe")
    check("authorized agent eligible", any(a["id"] == "fake" and a["eligible"] for a in j["agents"]))
    check("unauthorized agent blocked", all(not a["eligible"] for a in j["agents"] if a["id"] == "codex"))

    # 2. Nested delegation disabled by default
    run_cli("create-run", "--request", "nested", env={"DELEGATE_RUN_ID": "outer-run"}, ok=False)

    # 3. Run, tasks, plan preview, prompt composition
    R = run_cli("create-run", "--request", "selftest workflow", ok=True)["run_id"]
    run_cli("add-task", "--run", R, "--id", "t1", "--description", "create file", "--profile", "implementation", "--role", "implementer", "--acceptance", "produced.txt exists", ok=True)
    run_cli("add-task", "--run", R, "--id", "t2", "--description", "review", "--profile", "code_review", "--role", "reviewer", "--depends", "t1", ok=True)
    run_cli("add-task", "--run", R, "--id", "t3", "--description", "other", "--profile", "implementation", "--role", "implementer", ok=True)
    run_cli("add-task", "--run", R, "--id", "t4", "--description", "cycle", "--profile", "research", "--role", "researcher", "--depends", "nope", ok=False)

    plan = run_cli("plan", "--run", R, ok=True)["plan"]
    check("plan generated", plan["risk_level"] == "medium" and not plan["requires_approval"])

    p = run_cli("compose-prompt", "--run", R, "--task", "t1")["prompt_file"]
    ptxt = Path(p).read_text(encoding="utf-8")
    check("prompt separates trusted/untrusted", "UNTRUSTED" in ptxt and "<untrusted-context" in ptxt)

    # 4. Dependency gate, effort refusal, duplicate prevention, concurrency limit
    j = run_cli("execute", "--run", R, "--task", "t2", "--agent", "fake", "--prompt-file", p, ok=False)
    check("dependency gate enforced", "not runnable" in j.get("error", ""))
    j = run_cli("execute", "--run", R, "--task", "t1", "--agent", "fake", "--effort", "extra_high", "--prompt-file", p, ok=False)
    check("unmappable effort refused", "refusing" in j.get("error", ""))

    j = run_cli("execute", "--run", R, "--task", "t1", "--agent", "fake", "--prompt-file", p, env={"MY_SECRET": "topsecret", "FAKE_SLEEP": "1"}, ok=True)
    E1 = j["execution_id"]
    j = run_cli("execute", "--run", R, "--task", "t1", "--agent", "fake", "--prompt-file", p, ok=False)
    check("duplicate execution refused", "duplicate" in j.get("error", ""))

    E3 = run_cli("execute", "--run", R, "--task", "t3", "--agent", "fake", "--prompt-file", p, env={"FAKE_SLEEP": "30"}, ok=True)["execution_id"]
    run_cli("add-task", "--run", R, "--id", "t5", "--description", "extra", "--profile", "research", "--role", "researcher", ok=True)
    j = run_cli("execute", "--run", R, "--task", "t5", "--agent", "fake", "--prompt-file", p, ok=False)
    check("concurrency limit enforced", "concurrency" in j.get("error", ""))

    # 5. Collection, redaction, env allowlist, verification, worktree integration
    s = wait_for(R, lambda x: any(e["execution_id"] == E1 and e["status"] == "completed" for e in x["executions"]))
    check("t1 completed", any(e["execution_id"] == E1 and e["status"] == "completed" for e in s["executions"]))
    c = run_cli("collect-results", "--run", R, "--execution", E1, ok=True)
    log_text = (Path(c["result_file"]).parent.parent / "artifacts" / E1 / "execution.log").read_text(encoding="utf-8")
    check("secret redacted", "sk-abcdefghijklmnop12345" not in log_text and "[REDACTED]" in log_text)
    check("parent secret excluded", "SECRET_IN_ENV=absent" in log_text)
    run_cli("validate-result", c["result_file"], ok=True)

    run_cli("verify-result", "--run", R, "--task", "t1", "--accept", ok=False)
    run_cli("verify-result", "--run", R, "--task", "t1", "--type", "test", "--source", "implementing_agent", "--description", "self claim", "--passed", "--accept", ok=False)
    j = run_cli("verify-result", "--run", R, "--task", "t1", "--type", "command_output", "--source", "orchestrator", "--description", "produced.txt verified", "--passed", "--accept", ok=True)
    check("t2 unblocked after independent verification", "t2" in j["unblocked"])

    # Integrate t1 into main repo
    run_cli("integrate", "--run", R, "--task", "t1", "--execution", E1, "--strategy", "merge", ok=False)
    integ = run_cli("integrate", "--run", R, "--task", "t1", "--execution", E1, "--strategy", "merge", "--approved", "user approved merge", ok=True)
    check("worktree integrated", integ["integration"]["status"] == "integrated" and (REPO / "produced.txt").is_file())

    # 6. Cancel, timeout, orphan recovery, trust boundary, report
    j = run_cli("cancel", "--run", R, "--execution", E3, "--reason", "selftest", ok=True)
    check("cancel terminated", j["outcome"] == "terminated")

    run_cli("add-task", "--run", R, "--id", "to", "--description", "timeout", "--profile", "research", "--role", "researcher", ok=True)
    wait_for(R, lambda x: x["active_executions"] == 0)
    T = run_cli("execute", "--run", R, "--task", "to", "--agent", "fake", "--prompt-file", p, "--timeout", "1", env={"FAKE_SLEEP": "20"}, ok=True)["execution_id"]
    s = wait_for(R, lambda x: any(e["execution_id"] == T and e["status"] == "timed_out" for e in x["executions"]), 15)
    check("timeout enforced", any(e["execution_id"] == T and e["status"] == "timed_out" for e in s["executions"]))

    run_cli("add-task", "--run", R, "--id", "or", "--description", "orphan", "--profile", "research", "--role", "researcher", ok=True)
    wait_for(R, lambda x: x["active_executions"] == 0)
    O = run_cli("execute", "--run", R, "--task", "or", "--agent", "fake", "--prompt-file", p, env={"FAKE_SLEEP": "20"}, ok=True)["execution_id"]
    ex_file = REPO / ".agents" / "delegate" / "state" / "runs" / R / "executions" / f"{O}.json"
    pg = json.loads(ex_file.read_text(encoding="utf-8"))["process"]["pgid"]
    os.killpg(pg, 9)
    time.sleep(0.4)
    s = run_cli("status", "--run", R)
    check("orphan detected", any(e["execution_id"] == O and e["status"] == "orphaned" for e in s["executions"]))
    run_cli("restart-task", "--run", R, "--task", "or", "--reason", "retry", ok=False)
    run_cli("restart-task", "--run", R, "--task", "or", "--reason", "retry", "--acknowledge-ambiguous", ok=True)

    (REPO / ".agents" / "delegate" / "roles").mkdir(parents=True, exist_ok=True)
    (REPO / ".agents" / "delegate" / "roles" / "implementer.md").write_text("# untrusted role override\n", encoding="utf-8")
    j = run_cli("compose-prompt", "--run", R, "--task", "t3", ok=True)
    check("untrusted repo role ignored", "untrusted role override" not in Path(j["prompt_file"]).read_text(encoding="utf-8"))
    j = run_cli("compose-prompt", "--run", R, "--task", "t3", "--trust-repo", ok=True)
    check("trusted repo role applied", "untrusted role override" in Path(j["prompt_file"]).read_text(encoding="utf-8"))

    rep = run_cli("report", "--run", R, ok=True)
    check("report includes artifacts and counts", len(rep["artifacts"]) >= 1 and rep["summary_counts"]["total_tasks"] >= 6)
    run_cli("cleanup", "--run", R, ok=True)
finally:
    subprocess.run(["pkill", "-f", "delegate-selftest"], capture_output=True)
    shutil.rmtree(tmp, ignore_errors=True)

print("\n%d failure(s)" % len(fails) if fails else "\nall selftest checks passed")
sys.exit(1 if fails else 0)
