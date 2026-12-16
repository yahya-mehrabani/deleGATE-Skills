"""Redundant execution comparison, finding deduplication, disagreement analysis, and adjudication."""

from __future__ import annotations

import re
from typing import Any

from .common import Refused, SCHEMA_VERSION, new_id, now_iso
from .storage import StorageBackend

_SEV_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}


def _norm_issue(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text.lower())).strip()[:120]


def deduplicate_findings(candidate_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge review findings across independent candidates by (file, location, issue)."""
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for res in candidate_results:
        eid = res["execution_id"]
        agent = res["agent"]
        for f in res.get("findings") or []:
            if not isinstance(f, dict):
                continue
            fpath = str(f.get("file") or f.get("path") or "")
            loc = str(f.get("line") or f.get("location") or "")
            desc = str(f.get("issue") or f.get("description") or f.get("title") or "")
            key = (fpath, loc, _norm_issue(desc))
            sev = str(f.get("severity") or "medium").lower()
            if key not in merged:
                merged[key] = {
                    "file": fpath,
                    "location": loc,
                    "issue": desc,
                    "severity": sev,
                    "evidence": f.get("evidence"),
                    "suggested_fix": f.get("suggested_fix"),
                    "reported_by": [{"execution_id": eid, "agent": agent, "severity": sev}],
                }
            else:
                entry = merged[key]
                entry["reported_by"].append({"execution_id": eid, "agent": agent, "severity": sev})
                if _SEV_RANK.get(sev, 0) > _SEV_RANK.get(entry["severity"], 0):
                    entry["severity"] = sev
                if not entry.get("evidence") and f.get("evidence"):
                    entry["evidence"] = f.get("evidence")
    return sorted(
        merged.values(),
        key=lambda x: (-_SEV_RANK.get(x["severity"], 0), x["file"], x["location"]),
    )


def compare_redundant_results(store: StorageBackend, run_id: str, task_id: str) -> dict[str, Any]:
    task = store.load_task(run_id, task_id)
    execs = store.all_executions(run_id)
    candidates: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []

    for eid in task.get("executions", []):
        e = execs.get(eid)
        if not e:
            continue
        res = store.load_result(run_id, eid)
        if res:
            results.append(res)
        candidates.append(
            {
                "execution_id": eid,
                "agent": e["agent_id"],
                "model": (e.get("model") or {}).get("requested"),
                "effort": (e.get("effort") or {}).get("requested"),
                "status": e["status"],
                "exit_code": e.get("exit_code"),
                "diff_stat": e.get("diff_stat"),
                "changed_files": (res or {}).get("changes", []),
                "summary": (res or {}).get("summary", "(no result collected)"),
                "has_result": bool(res),
                "requires_human_review": (res or {}).get("requires_human_review", True),
            }
        )

    statuses = {c["status"] for c in candidates}
    file_sets = {tuple(sorted(c["changed_files"])) for c in candidates if c["changed_files"]}
    disagreements: list[dict[str, Any]] = []
    if len(statuses) > 1:
        disagreements.append({"kind": "execution_status", "values": sorted(statuses)})
    if len(file_sets) > 1:
        disagreements.append({"kind": "modified_files", "sets": [list(s) for s in sorted(file_sets)]})

    ev_list = task["verification"]["evidence"]
    ev_comp = {
        "total": len(ev_list),
        "independent_passed": sum(1 for v in ev_list if v.get("passed") and v.get("source") != "implementing_agent"),
        "independent_failed": sum(1 for v in ev_list if (not v.get("passed")) and v.get("source") != "implementing_agent"),
        "self_reported_only": sum(1 for v in ev_list if v.get("source") == "implementing_agent"),
    }

    return {
        "run_id": run_id,
        "task_id": task_id,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "disagreements": disagreements,
        "deduplicated_findings": deduplicate_findings(results),
        "evidence_comparison": ev_comp,
        "majority_vote_prohibited": True,
        "note": "Evaluate evidence quality, requirement coverage, correctness, and reproducibility; never decide by agent count alone.",
    }


def record_adjudication(
    store: StorageBackend,
    run_id: str,
    task_id: str,
    *,
    decision: str,
    rationale: str,
    selected_execution_id: str | None = None,
    adjudicator_execution_id: str | None = None,
) -> dict[str, Any]:
    comparison = compare_redundant_results(store, run_id, task_id)
    cand_ids = {c["execution_id"] for c in comparison["candidates"]}
    if decision == "selected":
        if not selected_execution_id or selected_execution_id not in cand_ids:
            raise Refused(f"decision='selected' requires --selected-execution from candidates {sorted(cand_ids)}")
    if adjudicator_execution_id:
        adj_exec = store.load_execution(run_id, adjudicator_execution_id)
        if adjudicator_execution_id in cand_ids:
            raise Refused("adjudicator execution must be independent from candidate executions being adjudicated")
        if adj_exec["role"] not in ("reviewer", "architect", "security-auditor"):
            raise Refused(
                f"adjudicator execution {adjudicator_execution_id} has role {adj_exec['role']!r}; expected reviewer, architect, or security-auditor"
            )

    record = {
        "schema_version": SCHEMA_VERSION,
        "adjudication_id": new_id("adj"),
        "run_id": run_id,
        "task_id": task_id,
        "candidates": comparison["candidates"],
        "disagreements": comparison["disagreements"],
        "deduplicated_findings": comparison["deduplicated_findings"],
        "evidence_comparison": comparison["evidence_comparison"],
        "majority_vote_prohibited": True,
        "adjudicator_execution_id": adjudicator_execution_id,
        "decision": decision,
        "selected_execution_id": selected_execution_id,
        "rationale": rationale,
        "recorded_at": now_iso(),
    }
    adj_path = store.save_adjudication(run_id, record)
    store.emit_event(
        run_id,
        "adjudication_recorded",
        task_id,
        selected_execution_id,
        adjudication_id=record["adjudication_id"],
        decision=decision,
    )
    return {"adjudication": record, "adjudication_file": str(adj_path)}
