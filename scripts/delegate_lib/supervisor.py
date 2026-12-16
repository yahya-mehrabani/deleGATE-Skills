"""Runs exactly one execution from start to verified record. Outlives the orchestrator."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

from . import SCHEMA_VERSION, adapters, definitions, procs, schema, worktree
from .runtimes import RUNTIMES
from .runtimes.base import Context, StartupError
from .security import build_env
from .store import TERMINAL_EXEC, Store
from .util import DelegateError, looks_secret, now, redact, redact_obj, secret_values

REPORT_RE = re.compile(r"DELEGATE_RESULT_BEGIN(.*?)DELEGATE_RESULT_END", re.S)
EVIDENCE_SOURCE = {"reviewer": "reviewer", "security-auditor": "reviewer", "tester": "tester",
                   "researcher": "researcher"}


def topological_dependencies(tasks: dict, task_id: str) -> list:
    order, seen = [], set()

    def visit(current):
        for dep in tasks[current]["depends_on"]:
            if dep not in seen:
                seen.add(dep)
                visit(dep)
                order.append(dep)

    visit(task_id)
    return order


def extract_report(parsed: dict):
    """Return (report or None, problems). Only a schema-valid report counts."""
    text = parsed.get("final_text") or ""
    candidates = [parsed.get("structured")]
    candidates += [m for m in reversed(REPORT_RE.findall(text))]
    candidates += list(reversed(re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)))
    candidates.append(text)
    report_schema = schema.load_schema("agent-output")
    problems = []
    for candidate in candidates:
        if isinstance(candidate, str):
            try:
                candidate = json.loads(candidate.strip().strip("`"))
            except json.JSONDecodeError:
                continue
        if not isinstance(candidate, dict):
            continue
        for key in ("findings", "evidence", "unresolved_questions"):
            candidate.setdefault(key, [])
        for finding in candidate["findings"] if isinstance(candidate["findings"], list) else []:
            if isinstance(finding, dict):
                for key in ("title", "detail", "location"):
                    finding.setdefault(key, "")
        found = schema.errors(candidate, report_schema)
        if not found:
            return candidate, []
        problems = problems or found[:5]
    return None, problems or ["no result JSON found in the agent's output"]


class Supervisor:
    def __init__(self, store: Store, run_id: str, execution_id: str):
        self.store, self.run_id, self.execution_id = store, run_id, execution_id
        self.manifest = store.manifest(run_id)
        self.config = self.manifest["config"]
        self.root = Path(self.manifest["repo_root"])
        self.record = store.execution(run_id, execution_id)
        self.task = store.task(run_id, self.record["task_id"])
        self.spec = self.task["resolved"]
        self.log_dir = store.artifact_dir(run_id, execution_id)
        self.stop_requested = False
        self.warnings: list = []

    # -- runtime callbacks -------------------------------------------------
    def update(self, status=None, **fields):
        return self.store.update_execution(self.run_id, self.execution_id, status, **fields)

    def state(self, status=None, cancellation=None, **fields):
        if cancellation:
            fields["cancellation"] = {"state": cancellation, "reason": None}
        current = self.store.execution(self.run_id, self.execution_id)["status"]
        if status == current:
            status = None
        if status == "submitted" and current == "running":
            status = None
        if status or fields:
            self.update(status, **fields)

    def event(self, kind, **payload):
        self.store.event(self.run_id, kind, task_id=self.task["task_id"], execution_id=self.execution_id, **payload)

    def cancel_requested(self):
        directory = self.store.run_dir(self.run_id)
        return (self.stop_requested or (directory / "cancel").exists()
                or (directory / "executions" / f"{self.execution_id}.cancel").exists())

    # -- preparation -------------------------------------------------------
    def prepare_directory(self):
        if self.spec["isolation"] != "worktree":
            before = (worktree.fingerprint(self.root, self.manifest["is_git"])
                      if self.spec["permission"] == "read_only" else None)
            self.update(working_directory=str(self.root))
            return self.root, None, before
        path = worktree.path_for(self.root, self.run_id, self.execution_id)
        branch = f"delegate/{self.run_id}/{self.execution_id}"
        worktree.create(self.root, path, branch, self.manifest["base_commit"])
        self.update(worktree=str(path), working_directory=str(path), branch=branch)
        tasks = {t["task_id"]: t for t in self.store.tasks(self.run_id)}
        patches = [(dep, self.store.run_dir(self.run_id) / tasks[dep]["patch"])
                   for dep in topological_dependencies(tasks, self.task["task_id"]) if tasks[dep].get("patch")]
        base = worktree.apply_patches(path, patches)
        self.update(base_commit=base)
        return path, base, None

    def dependency_results(self):
        results = []
        for dep in self.task["depends_on"]:
            task = self.store.task(self.run_id, dep)
            for execution_id in reversed(task["executions"]):
                ref = self.store.execution(self.run_id, execution_id).get("result_ref")
                if ref:
                    results.append(json.loads((self.store.run_dir(self.run_id) / ref).read_text(encoding="utf-8")))
                    break
        return results

    def build_request(self, cwd: Path):
        root_for_defs = self.root if self.manifest.get("repo_trusted") else None
        trusted = self.manifest.get("repo_trusted", False)
        role = definitions.require(definitions.load("roles", root_for_defs, trusted), self.spec["role"], "role")
        profile = definitions.require(definitions.load("profiles", root_for_defs, trusted), self.spec["profile"],
                                      "profile")
        limits = self.config["limits"]
        prompt = definitions.compose(self.spec, role, profile, self.dependency_results(),
                                     limits["context_transfer_chars"], limits["summary_chars"])
        output_schema = schema.load_schema("agent-output")

        def strict(node):  # provider structured-output modes reject some keywords
            if isinstance(node, dict):
                return {k: strict(v) for k, v in node.items() if k not in ("$schema", "title", "minLength")
                        or isinstance(v, dict)}
            return [strict(v) for v in node] if isinstance(node, list) else node

        output_schema = strict(output_schema)
        schema_path = self.log_dir / "output-schema.json"
        schema_path.write_text(json.dumps(output_schema), encoding="utf-8")
        self.store.add_artifact(self.record, "prompt.md", "prompt", redact(prompt, secret_values()),
                                source="orchestrator", trust="trusted")
        return {"prompt": prompt, "model": self.record["requested_model"], "effort": self.record["requested_effort"],
                "permission": self.spec["permission"], "cwd": str(cwd), "schema": output_schema,
                "schema_path": str(schema_path), "output_path": str(self.log_dir / "final-message.txt"),
                "repo_trusted": trusted}

    # -- execution ---------------------------------------------------------
    def execute(self):
        self.update("starting", started_at=now(), supervisor=procs.identity(os.getpid()))
        cwd, base, before = self.prepare_directory()
        adapter = adapters.get(self.record["agent_id"],
                               self.config["agents"]["config"].get(self.record["agent_id"], {}))
        depth = int(os.environ.get("DELEGATE_DEPTH") or 0)
        ancestry = self.manifest.get("ancestry", []) + [self.manifest["plan_hash"]]
        markers = {"DELEGATE_DEPTH": str(depth + 1), "DELEGATE_RUN_ID": self.run_id,
                   "DELEGATE_ANCESTRY": ",".join(ancestry)}
        if self.config["delegation"]["nested"]["enabled"]:
            markers["DELEGATE_STATE_ROOT"] = str(self.store.root)
        env = build_env(self.config, adapter.settings, markers)
        self.update(cli_version=adapter.version(env))
        request = self.build_request(cwd)
        sibling = None
        for other in self.store.executions(self.run_id):
            pane = (other.get("herdr") or {}).get("pane_id")
            if pane and other["execution_id"] != self.execution_id:
                sibling = pane
        ctx = Context(adapter=adapter, request=request, env=env, markers=markers, cwd=cwd, log_dir=self.log_dir,
                      execution_id=self.execution_id, task_id=self.task["task_id"], sibling_pane=sibling,
                      timeout=self.spec["timeout_seconds"], grace=self.config["execution"]["grace_seconds"],
                      limits=self.config["limits"], herdr=self.config["herdr"], state=self.state,
                      record=self.update, event=self.event, cancel_requested=self.cancel_requested)
        runtime_id = self.record["runtime_id"]
        try:
            outcome = RUNTIMES[runtime_id]().run(ctx)
        except StartupError as exc:
            if runtime_id == "herdr" and self.manifest.get("runtime_requested") == "auto":
                fallback = {"from": "herdr", "to": "headless", "reason": str(exc), "at": now()}
                self.update(runtime_id="headless", fallback=fallback)
                self.event("runtime_fallback", **fallback)
                runtime_id = "headless"
                try:
                    outcome = RUNTIMES[runtime_id]().run(ctx)
                except StartupError as again:
                    return self.fail(str(again), again.category)
            else:
                return self.fail(str(exc), exc.category)
        self.finalize(adapter, request, outcome, runtime_id, cwd, base, before)

    def fail(self, message: str, category: str, status: str = "failed"):
        with self.store.lock(self.run_id):
            current = self.store.execution(self.run_id, self.execution_id)
            if current["status"] in TERMINAL_EXEC or current["status"] == "lost":
                return
            self.update(status, failure_category=category, errors=current["errors"] + [redact(message)])
            self.event("execution_failed", category=category)
            task = self.store.task(self.run_id, self.task["task_id"])
            if task["status"] == "running":
                state = "blocked" if category in ("permission_denied", "integration_conflict") or status == "lost" \
                    else "failed"
                self.store.move_task(task, state, reason=f"{category}: {redact(message)[:500]}")

    # -- completion --------------------------------------------------------
    def verify(self, cwd: Path):
        evidence = []
        commands = self.spec.get("verify", {}).get("commands", [])
        limit = self.config["verification"]["timeout_seconds"]
        for index, command in enumerate(commands, 1):
            code, output = run_command(command, cwd, build_env(self.config), limit, self.config["execution"]
                                       ["grace_seconds"])
            ref = self.store.add_artifact(self.record, f"verify-{index}.log", "test_report",
                                          redact(output, secret_values())[-self.config["limits"]["artifact_bytes"] :],
                                          source="orchestrator")
            evidence.append({"type": "command", "description": f"`{command}` exited {code}", "source": "orchestrator",
                             "passed": code == 0, "command": command, "exit_code": code, "artifact": ref,
                             "execution_id": self.execution_id, "created_at": now()})
        return evidence

    def finalize(self, adapter, request, outcome, runtime_id, cwd: Path, base, before):
        secrets = secret_values()
        limits = self.config["limits"]
        refs = []
        if runtime_id == "headless":
            for name in ("stdout", "stderr"):
                body = redact(outcome.get(name) or "", secrets)
                if body:
                    refs.append(self.store.add_artifact(self.record, f"{name}.log", "log", body))
            parsed = adapter.parse(outcome.get("stdout") or "", outcome.get("stderr") or "", outcome.get("exit_code"),
                                   request)
        else:
            if outcome.get("stdout"):
                refs.append(self.store.add_artifact(self.record, "transcript.log", "log",
                                                    redact(outcome["stdout"], secrets)))
            parsed = adapters.base.parsed(final_text=outcome.get("stdout") or "",
                                          structured=outcome.get("structured"))
        Path(request["output_path"]).unlink(missing_ok=True)  # raw, unredacted copy
        self.warnings += outcome.get("warnings", []) + parsed["warnings"]
        report, problems = extract_report(parsed)

        end, exit_code = outcome["end"], outcome.get("exit_code")
        category = None
        if end == "cancelled":
            status = "cancelled"
        elif end == "timeout":
            status, category = "timed_out", "timeout"
        elif end == "lost":
            status, category = "lost", "ambiguous"
        elif (exit_code not in (0, None)) or parsed["error"]:
            status = "failed"
            category = adapter.classify(f"{parsed['error']}\n{outcome.get('stderr', '')}", exit_code)
        else:
            status = "completed"

        # The patch is preserved whatever happened: failed work is still the user's to inspect.
        patch_ref, changed = None, []
        violation = False
        if base:
            patch, changed = worktree.collect_diff(cwd, base)
            if patch:
                patch_ref = self.store.add_artifact(self.record, "changes.patch", "patch", patch)
                refs.append(patch_ref)
                if len(patch) > limits["artifact_bytes"]:
                    self.warnings.append("Patch is larger than limits.artifact_bytes")
                added = "\n".join(x for x in patch.decode("utf-8", errors="replace").splitlines() if x[:1] == "+")
                if looks_secret(added):
                    self.warnings.append("The patch appears to contain a secret; review before integrating")
                if self.spec["permission"] == "read_only":
                    violation = True
                    self.warnings.append(f"Read-only task changed files: {', '.join(changed[:10])}")
        elif before is not None and worktree.fingerprint(self.root, True) != before:
            violation = True
            self.warnings.append("The shared working tree changed during a read-only execution")

        evidence = []
        if status == "completed" and (not report or report["status"] == "completed"):
            evidence = self.verify(cwd)  # independent of whether the agent reported properly
        verified = all(e["passed"] for e in evidence) if evidence else None
        if verified is False:
            self.warnings.append("Independent verification failed")

        source = EVIDENCE_SOURCE.get(self.spec["role"], "implementer")
        agent_evidence = [{"type": e["type"], "description": e["description"], "source": source, "passed": None}
                          for e in (report or {}).get("evidence", [])]
        errors = [redact(str(parsed["error"]), secrets)] if parsed["error"] and status != "completed" else []
        if not report:
            errors.append("Invalid or missing result: " + "; ".join(problems))
        summary = (report or {}).get("summary") or (parsed.get("final_text") or "")[-limits["summary_chars"] :]
        result = redact_obj({
            "schema_version": SCHEMA_VERSION, "run_id": self.run_id, "task_id": self.task["task_id"],
            "execution_id": self.execution_id, "agent": self.record["agent_id"], "runtime": runtime_id,
            "role": self.spec["role"], "profile": self.spec["profile"],
            "status": (report["status"] if report and status == "completed" else status),
            "valid": report is not None, "summary": summary[: limits["summary_chars"]],
            "findings": (report or {}).get("findings", []),
            "unresolved_questions": (report or {}).get("unresolved_questions", []),
            "artifacts": [{"type": Path(r).suffix.lstrip(".") or "file", "path": r} for r in refs],
            "evidence": agent_evidence + [{k: e[k] for k in ("type", "description", "source", "passed")}
                                          for e in evidence],
            "errors": errors, "warnings": self.warnings,
            "requires_human_review": bool(not report or violation or verified is False or self.warnings)},
            secrets)
        problems_found = schema.errors(result, schema.load_schema("result"))
        if problems_found:
            result["valid"] = False
            result["errors"] = result["errors"] + problems_found[:5]
        result_ref = self.store.add_artifact(self.record, "result.json", "result", json.dumps(result, indent=2),
                                             source="orchestrator")
        self.event("result_validated", valid=result["valid"])

        with self.store.lock(self.run_id):
            record = self.store.execution(self.run_id, self.execution_id)
            cancellation = record["cancellation"]
            if status == "cancelled":
                cancellation = {"state": "terminated" if outcome.get("cancellation") == "terminated" else "unknown",
                                "reason": "cancel requested"}
                if cancellation["state"] == "unknown":
                    status = "lost"  # never claim a cancellation that was not observed
            elif status == "timed_out":
                cancellation = {"state": outcome.get("cancellation") or "unknown", "reason": "timeout"}
            started = record.get("started_at")
            self.update(status, exit_code=exit_code, result_ref=result_ref, artifacts=refs + [result_ref],
                        failure_category=category, errors=record["errors"] + result["errors"],
                        warnings=result["warnings"], usage=parsed["usage"], cost_usd=parsed["cost_usd"],
                        session_id=parsed["session_id"], effective_model=parsed["effective_model"],
                        effective_effort=parsed["effective_effort"], cancellation=cancellation,
                        duration_seconds=round(_seconds_since(started), 2))
            task = self.store.task(self.run_id, self.task["task_id"])
            task["artifacts"] = task.get("artifacts", []) + refs + [result_ref]
            task["patch"] = patch_ref
            task["verification"]["evidence"] += evidence
            reason = None
            if status == "completed":
                reported = report["status"] if report else None
                if reported == "blocked":
                    target, reason = "blocked", "agent reported it is blocked: " + result["summary"][:500]
                elif reported == "failed":
                    target, reason = "failed", "agent reported failure: " + result["summary"][:500]
                else:
                    target = "completed"
                    if verified is not None:
                        task["verification"]["status"] = "passed" if verified else "failed"
                    if (self.spec["verify"]["accept"] == "auto" and report and verified is not False
                            and not violation):
                        task["verification"]["status"] = "accepted"
                        self.event("verification_completed", status="accepted", automatic=True)
            elif status == "cancelled":
                target = "cancelled"
            elif status == "lost":
                target, reason = "blocked", "ambiguous execution: inspect and reconcile before retrying"
            elif category == "permission_denied":
                target, reason = "blocked", "permission denied; see the execution's errors"
            else:
                target, reason = "failed", f"{category}: " + "; ".join(result["errors"])[:500]
            if status in ("failed", "timed_out"):
                self.event("execution_failed", category=category)
            self.store.move_task(task, target, reason=reason)


def run_command(command: str, cwd: Path, env: dict, timeout: float, grace: float):
    child = subprocess.Popen(command, shell=True, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        output, _ = child.communicate(timeout=timeout)
        return child.returncode, output.decode(errors="replace")
    except subprocess.TimeoutExpired:
        procs.terminate_group(child.pid, grace, reap=child.poll)
        output, _ = child.communicate(timeout=10)
        return 124, output.decode(errors="replace") + "\n[timed out]"


def _seconds_since(stamp: str) -> float:
    import datetime
    if not stamp:
        return 0.0
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(stamp)).total_seconds()


def main(state_root: str, run_id: str, execution_id: str) -> int:
    store = Store(Path(state_root))
    worker = Supervisor(store, run_id, execution_id)
    signal.signal(signal.SIGTERM, lambda *_: setattr(worker, "stop_requested", True))
    try:
        worker.execute()
    except DelegateError as exc:
        worker.fail(exc.message, exc.code)
    except Exception as exc:  # the record must never be left claiming to run
        import traceback
        traceback.print_exc()
        current = store.execution(run_id, execution_id)["status"]
        submitted = current in ("submitted", "running", "blocked")
        worker.fail(f"supervisor error: {exc}", "supervisor_error", "lost" if submitted else "failed")
    return 0
