"""Conservative Git Worktree lifecycle; preserves dirty user work and never force-cleans."""
from __future__ import annotations
import subprocess
from pathlib import Path
from typing import Any
from .errors import IntegrationConflict, SecurityError, StateError
from .util import safe_slug, utc_now, write_json_file

class WorktreeManager:
    def __init__(self, project_root: Path, store):
        self.project_root = project_root.resolve()
        self.store = store

    def _git(self, args: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
        result = subprocess.run(["git", *args], cwd=str(cwd or self.project_root), capture_output=True, text=True, check=False)
        if check and result.returncode != 0:
            raise StateError(f"git {' '.join(args[:3])} failed ({result.returncode}): {(result.stderr or result.stdout).strip()}")
        return result

    def inspect(self) -> dict[str, Any]:
        top = self._git(["rev-parse", "--show-toplevel"], check=False)
        if top.returncode != 0:
            return {"is_git_repository": False, "root": str(self.project_root), "branch": None, "head": None, "dirty": None, "changes": [], "warnings": ["Project root is not inside a Git repository"]}
        repo_root = Path(top.stdout.strip()).resolve()
        branch = self._git(["branch", "--show-current"], cwd=repo_root).stdout.strip()
        head = self._git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
        status = self._git(["status", "--porcelain=v2", "--untracked-files=all"], cwd=repo_root).stdout.splitlines()
        return {"is_git_repository": True, "root": str(repo_root), "branch": branch, "head": head,
                "dirty": bool(status), "changes": status, "warnings": ["Existing changes remain in the original working tree and are not automatically copied into a new worktree"] if status else []}

    def create(self, run_id: str, task_id: str, execution_id: str, base_ref: str | None = None) -> dict[str, Any]:
        repo = self.inspect()
        if not repo["is_git_repository"]:
            raise StateError("Worktree isolation requires a Git repository; choose shared mode explicitly for this task")
        baseline = base_ref or repo["head"]
        target = self.store.run_dir(run_id) / "worktrees" / safe_slug(task_id) / safe_slug(execution_id)
        if target.exists():
            raise StateError(f"Worktree path already exists; refusing to reuse it: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        branch = f"delegate/{safe_slug(run_id)}/{safe_slug(task_id)}/{safe_slug(execution_id)}"
        # No force, reset, prune, or checkout of the user's current branch.
        self._git(["worktree", "add", "-b", branch, str(target), baseline], cwd=Path(repo["root"]))
        record = {
            "run_id": run_id, "task_id": task_id, "execution_id": execution_id,
            "repository_root": repo["root"], "baseline": baseline,
            "original_branch": repo["branch"], "branch": branch,
            "path": str(target), "created_at": utc_now(),
            "original_tree_was_dirty": repo["dirty"],
            "original_changes_preserved": True,
            "warning": "Git Worktree is repository isolation, not an OS security sandbox.",
        }
        write_json_file(self.store.run_dir(run_id) / "worktrees" / f"{execution_id}.json", record)
        self.store.append_event(run_id, "worktree.created", {"task_id": task_id, "execution_id": execution_id, "branch": branch, "path": str(target)})
        return record

    def get(self, run_id: str, execution_id: str) -> dict[str, Any]:
        self.store._validate_id(execution_id, "execution ID")
        path = self.store.run_dir(run_id) / "worktrees" / f"{execution_id}.json"
        if not path.is_file(): raise StateError(f"No Worktree record for execution {execution_id}")
        import json
        return json.loads(path.read_text(encoding="utf-8"))

    def collect_diff(self, run_id: str, execution_id: str) -> dict[str, Any]:
        record = self.get(run_id, execution_id)
        repo = Path(record["repository_root"])
        worktree = Path(record["path"])
        if not worktree.is_dir(): raise StateError("Recorded Worktree path does not exist")
        # `git diff HEAD` already includes both staged and unstaged tracked changes.
        diff = self._git(["diff", "--binary", "HEAD"], cwd=worktree).stdout
        untracked = self._git(["ls-files", "--others", "--exclude-standard"], cwd=worktree).stdout.splitlines()
        changed = self._git(["status", "--porcelain=v1", "--untracked-files=all"], cwd=worktree).stdout.splitlines()
        artifact_dir = self.store.run_dir(run_id) / "artifacts" / execution_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        patch_path = artifact_dir / "changes.patch"
        patch_path.write_text(diff, encoding="utf-8")
        return {"diff_path": str(patch_path), "diff_empty": not bool(diff or untracked),
                "untracked_files": untracked, "changed_files_status": changed,
                "worktree": str(worktree), "branch": record["branch"], "baseline": record["baseline"]}

    def integrate(self, run_id: str, task_id: str, execution_id: str, strategy: str, store) -> dict[str, Any]:
        record = self.get(run_id, execution_id)
        if record.get("task_id") != task_id:
            raise StateError("Execution does not belong to the requested Task")
        task = store.get_task(run_id, task_id)
        if task.get("status") != "completed" or not task.get("accepted"):
            raise SecurityError("Integration is blocked until the Task is independently verified and explicitly accepted/adjudicated")
        accepted_execution_ids = list(task.get("accepted_execution_ids") or (task.get("adjudication") or {}).get("accepted_execution_ids") or [])
        if len(task.get("execution_ids", [])) > 1 and not accepted_execution_ids:
            raise SecurityError("Redundant Task integration requires an adjudication that selects the exact accepted Execution")
        if accepted_execution_ids and execution_id not in accepted_execution_ids:
            raise SecurityError("The selected Execution was not accepted by Task adjudication; refusing to integrate its Worktree")
        execution = store.get_execution(run_id, execution_id)
        result_path = store.run_dir(run_id) / "results" / f"{execution_id}.json"
        verification_path = store.run_dir(run_id) / "verifications" / f"{execution_id}.json"
        if not result_path.is_file():
            raise SecurityError("Integration requires a persisted Result for this Execution")
        explicit_acceptance = task.get("adjudication", {}).get("decision") == "accept"
        verification_passed = False
        if verification_path.is_file():
            try:
                import json
                verification_record = json.loads(verification_path.read_text(encoding="utf-8"))
                verification_passed = verification_record.get("status") == "passed"
            except (OSError, ValueError, AttributeError):
                verification_passed = False
        if not verification_passed and not explicit_acceptance:
            raise SecurityError("Integration requires a passed independent Verification or an explicit acceptance adjudication")
        if strategy not in {"merge", "cherry-pick", "patch"}:
            raise StateError("Integration strategy must be merge, cherry-pick, or patch")
        operation = f"integrate:{run_id}:{task_id}:{strategy}"
        if not store.has_approval(run_id, operation):
            raise SecurityError(f"Integration requires explicit approval for {operation}")
        repo = Path(record["repository_root"])
        status = self._git(["status", "--porcelain=v1", "--untracked-files=all"], cwd=repo).stdout.strip()
        if status:
            raise IntegrationConflict("Target working tree is dirty; preserving user changes and refusing integration")
        worktree = Path(record["path"])
        branch = record["branch"]
        source_status = self._git(["status", "--porcelain=v1", "--untracked-files=all"], cwd=worktree, check=False)
        if source_status.returncode != 0:
            raise IntegrationConflict("Cannot inspect source Worktree; preserving it")
        if strategy in {"merge", "cherry-pick"} and source_status.stdout.strip():
            raise IntegrationConflict("Source Worktree has uncommitted or untracked changes; commit or apply them explicitly before branch integration")
        if strategy == "merge":
            result = self._git(["merge", "--no-ff", "--no-edit", branch], cwd=repo, check=False)
        elif strategy == "cherry-pick":
            ahead = int(self._git(["rev-list", "--count", f"{record['baseline']}..{branch}"], cwd=repo).stdout.strip() or "0")
            if ahead < 1:
                raise IntegrationConflict("Worktree branch has no commits beyond its baseline; nothing can be cherry-picked")
            commit = self._git(["rev-parse", branch], cwd=repo).stdout.strip()
            result = self._git(["cherry-pick", commit], cwd=repo, check=False)
        else:
            untracked = self._git(["ls-files", "--others", "--exclude-standard"], cwd=worktree).stdout.splitlines()
            if untracked:
                raise IntegrationConflict("Patch integration does not include untracked files; preserve and review them explicitly or commit the Worktree branch")
            diff = self._git(["diff", "--binary", "HEAD"], cwd=worktree).stdout
            if not diff:
                raise IntegrationConflict("Worktree contains no tracked changes to patch")
            patch = self.store.run_dir(run_id) / "artifacts" / execution_id / "integration.patch"
            patch.parent.mkdir(parents=True, exist_ok=True)
            patch.write_text(diff, encoding="utf-8")
            result = self._git(["apply", "--3way", str(patch)], cwd=repo, check=False)
        if result.returncode != 0:
            self.store.append_event(run_id, "integration.conflict", {"task_id": task_id, "execution_id": execution_id, "strategy": strategy, "stderr": result.stderr[-2000:]})
            raise IntegrationConflict(f"Integration failed; worktree and branch preserved: {(result.stderr or result.stdout).strip()}")
        self.store.append_event(run_id, "integration.completed", {"task_id": task_id, "execution_id": execution_id, "strategy": strategy})
        return {"status": "integrated", "strategy": strategy, "branch": branch, "repository": str(repo)}

    def cleanup(self, run_id: str, execution_id: str, store) -> dict[str, Any]:
        record = self.get(run_id, execution_id)
        if not store.has_approval(run_id, f"cleanup-worktree:{run_id}:{execution_id}"):
            raise SecurityError("Worktree cleanup requires explicit approval for this exact execution")
        path = Path(record["path"])
        if path.exists():
            status = self._git(["status", "--porcelain=v1", "--untracked-files=all"], cwd=path, check=False)
            if status.returncode != 0 or status.stdout.strip():
                raise SecurityError("Worktree has uncommitted changes; preserving it rather than deleting user or agent work")
            repo = Path(record["repository_root"])
            ahead = self._git(["rev-list", "--count", f"{record['baseline']}..{record['branch']}"], cwd=repo).stdout.strip()
            merged = self._git(["branch", "--merged", record["original_branch"]], cwd=repo).stdout.splitlines()
            if int(ahead or "0") > 0 and not any(line.strip().endswith(record["branch"]) for line in merged):
                raise SecurityError("Worktree contains unmerged commits; preserving its branch and files")
            self._git(["worktree", "remove", str(path)], cwd=repo)
        self.store.append_event(run_id, "cleanup.completed", {"execution_id": execution_id, "worktree": str(path)})
        return {"status": "removed", "path": str(path)}
