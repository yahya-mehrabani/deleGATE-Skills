"""Result collection, schema validation, and independent verification enforcement."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .adapters import classify_failure, parse_agent_output
from .artifacts import register_artifact, write_bounded_text_artifact
from .common import ACTIVE_EXEC, Refused, RepoPaths, SCHEMA_VERSION, now_iso, read_json
from .schemas import load_schema, validate_schema
from .security import redact_secrets
from .storage import StorageBackend
from .worktree import collect_worktree_diff


def _tail_text(path: Path, max_chars: int) -> tuple[str, bool]:
    if not path.is_file():
        return "", False
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text) > max_chars:
        return text[-max_chars:], True
    return text, False


def collect_execution_result(
    store: StorageBackend,
    paths: RepoPaths,
    run_id: str,
    execution_id: str,
    adapter: dict[str, Any] | None,
    cfg: dict[str, Any],
    *,
    summary_override: str | None = None,
    findings: list[dict[str, Any]] | None = None,
    open_questions: list[str] | None = None,
) -> dict[str, Any]:
    rdir = store.run_dir(run_id)
    e = store.load_execution(run_id, execution_id)
    if e["status"] in ACTIVE_EXEC:
        raise Refused(f"execution {execution_id} is still {e['status']}; reconcile or finish before collecting results")

    budgets = cfg.get("budgets") or {}
    max_art_bytes = int(budgets.get("max_artifact_bytes", 10 * 1024 * 1024))
    max_out_bytes = int(budgets.get("max_output_bytes", 1024 * 1024))
    max_sum_chars = int(budgets.get("max_summary_chars", 2000))
    retention = budgets.get("transcript_retention", "full")

    adir = rdir / "artifacts" / execution_id
    adir.mkdir(parents=True, exist_ok=True)
    artifacts: list[dict[str, Any]] = []

    raw_path_str = (e.get("process") or {}).get("raw_log") or ((e.get("runtime_ref") or {}).get("raw_log"))
    raw_text = ""
    if raw_path_str and Path(raw_path_str).is_file():
        raw_text = Path(raw_path_str).read_text(encoding="utf-8", errors="replace")
        log_path = adir / "execution.log"
        if retention == "none":
            red, trunc = write_bounded_text_artifact(log_path, "[TRANSCRIPT OMITTED BY RETENTION POLICY]\n", max_bytes=max_out_bytes)
        elif retention == "tail":
            tail_txt = raw_text[-min(len(raw_text), max_out_bytes) :]
            red, trunc = write_bounded_text_artifact(log_path, tail_txt, max_bytes=max_out_bytes)
            trunc = trunc or (len(raw_text) > len(tail_txt))
        else:
            red, trunc = write_bounded_text_artifact(log_path, raw_text, max_bytes=max_out_bytes)
        if Path(raw_path_str).resolve() != log_path.resolve():
            try:
                Path(raw_path_str).unlink()
            except OSError:
                pass
        artifacts.append(
            register_artifact(
                store, run_id, e, "log", log_path, source=e["agent_id"], trust="untrusted", redacted=red, truncated=trunc
            )
        )
    elif (adir / "execution.log").is_file():
        artifacts.append(
            register_artifact(store, run_id, e, "log", adir / "execution.log", source=e["agent_id"], trust="untrusted")
        )
        raw_text = (adir / "execution.log").read_text(encoding="utf-8", errors="replace")

    changed_paths: list[str] = []
    wt = e.get("worktree")
    if wt and Path(wt["path"]).is_dir():
        diff_info = collect_worktree_diff(paths, wt, adir, max_patch_bytes=max_art_bytes)
        if diff_info.get("patch_path"):
            artifacts.append(
                register_artifact(
                    store,
                    run_id,
                    e,
                    "patch",
                    diff_info["patch_path"],
                    source="orchestrator",
                    trust="untrusted",
                    redacted=bool(diff_info.get("redacted")),
                    truncated=bool(diff_info.get("truncated")),
                )
            )
        e["diff_stat"] = diff_info.get("diff_stat")
        changed_paths = diff_info.get("changed_paths") or []

    parsed_cli = parse_agent_output(adapter or {}, raw_text) if adapter else {}
    if parsed_cli.get("effective_model"):
        e.setdefault("model", {})["effective"] = parsed_cli["effective_model"]
    if parsed_cli.get("effective_effort"):
        e.setdefault("effort", {})["effective"] = parsed_cli["effective_effort"]
    if parsed_cli.get("usage"):
        e["usage"] = parsed_cli["usage"]

    if summary_override:
        summary_raw, sum_trunc = summary_override, False
    elif parsed_cli.get("summary"):
        s = parsed_cli["summary"]
        sum_trunc = len(s) > max_sum_chars
        summary_raw = s[:max_sum_chars]
    else:
        summary_raw, sum_trunc = _tail_text(adir / "execution.log", max_sum_chars)

    summary_clean, _ = redact_secrets(summary_raw)
    t = store.load_task(run_id, e["task_id"])
    empty_write_diff = e["status"] == "completed" and e.get("diff_stat") == "no changes" and t["access"] == "write"
    if empty_write_diff:
        summary_clean = "WARNING: write task finished with an empty diff. " + (summary_clean or "(no output captured)")

    failure_cat = classify_failure(
        raw_text=raw_text,
        exit_code=e.get("exit_code"),
        timed_out=e["status"] == "timed_out",
        cancelled=e["status"] == "cancelled",
        orphaned=e["status"] == "orphaned",
    )
    if failure_cat:
        e["failure_category"] = failure_cat

    res_status = {
        "completed": "completed",
        "failed": "failed",
        "timed_out": "timed_out",
        "cancelled": "cancelled",
        "orphaned": "orphaned",
    }[e["status"]]

    result = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "task_id": e["task_id"],
        "execution_id": execution_id,
        "agent": e["agent_id"],
        "runtime": e["runtime"],
        "role": e["role"],
        "profile": e["profile"],
        "status": res_status,
        "summary": summary_clean or "(no output captured)",
        "summary_truncated": sum_trunc,
        "findings": findings or [],
        "changes": changed_paths,
        "open_questions": [redact_secrets(q)[0] for q in (open_questions or [])],
        "artifacts": [
            {"artifact_id": m["artifact_id"], "type": m["type"], "path": m["path"], "trust": m["trust"]}
            for m in artifacts
        ],
        "evidence": [],
        "usage": e.get("usage"),
        "requires_human_review": (res_status != "completed") or empty_write_diff,
        "exit_code": e.get("exit_code"),
        "failure_category": failure_cat,
    }

    result_path = store.save_result(run_id, execution_id, result)
    e["result"] = f"results/{execution_id}.json"
    store.save_execution(run_id, e)

    t["artifacts"].extend(artifacts)
    store.save_task(run_id, t)
    store.emit_event(run_id, "result_validated", e["task_id"], execution_id, status=res_status, failure_category=failure_cat)
    return {"result": result, "result_file": str(result_path), "execution": e}


def validate_result_file(path: str | Path) -> tuple[bool, list[str]]:
    data = read_json(path)
    errs = validate_schema(data, load_schema("result"))
    return (not errs), errs


def record_verification(
    store: StorageBackend,
    run_id: str,
    task_id: str,
    *,
    ev_type: str | None = None,
    source: str = "orchestrator",
    description: str | None = None,
    passed: bool | None = None,
    artifact: str | None = None,
    reproducible_command: str | None = None,
    accept: bool = False,
    reject: bool = False,
    override: bool = False,
) -> dict[str, Any]:
    task = store.load_task(run_id, task_id)
    if ev_type:
        ev = {
            "schema_version": SCHEMA_VERSION,
            "evidence_id": f"ev-{uuid.uuid4().hex[:8]}",
            "type": ev_type,
            "description": description or "",
            "source": source,
            "passed": bool(passed),
            "artifact": artifact,
            "reproducible_command": reproducible_command,
            "recorded_at": now_iso(),
        }
        errs = validate_schema(ev, load_schema("evidence"))
        if errs:
            raise Refused("evidence invalid: " + "; ".join(errs))
        task["verification"]["evidence"].append(ev)
        store.emit_event(
            run_id,
            "evidence_recorded",
            task_id,
            None,
            evidence_id=ev["evidence_id"],
            type=ev_type,
            source=source,
            passed=bool(passed),
        )

    if accept or reject:
        if task["status"] != "completed":
            raise Refused(f"task {task_id} is {task['status']}; only completed tasks can be accepted or rejected")
        if accept:
            independent_ok = [
                item
                for item in task["verification"]["evidence"]
                if item.get("passed") and item.get("source") != "implementing_agent"
            ]
            independent_fail = [
                item
                for item in task["verification"]["evidence"]
                if (not item.get("passed")) and item.get("source") != "implementing_agent"
            ]
            if not independent_ok:
                raise Refused(
                    "cannot accept: at least one passed independent evidence item (source != implementing_agent) is required"
                )
            if independent_fail and not override:
                raise Refused(
                    f"cannot accept: {len(independent_fail)} independent evidence item(s) failed (pass --override only if explicitly justified)"
                )
            task["verification"]["status"] = "accepted"
        else:
            task["verification"]["status"] = "rejected"
        store.emit_event(
            run_id,
            "verification_completed",
            task_id,
            None,
            status=task["verification"]["status"],
            override=override,
        )

    store.save_task(run_id, task)
    return task
