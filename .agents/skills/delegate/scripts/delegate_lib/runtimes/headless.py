"""Direct CLI execution Runtime."""
from __future__ import annotations
from pathlib import Path
from typing import Any
from .base import Runtime
from ..process import ProcessManager
from ..security import build_environment
from ..errors import RuntimeUnavailable
from ..adapters.registry import create_adapter

class HeadlessRuntime(Runtime):
    runtime_id = "headless"
    def __init__(self, config: dict[str, Any], store):
        self.config, self.store = config, store
        self.processes = ProcessManager(config, store)

    def discover(self) -> dict[str, Any]:
        return {"id": self.runtime_id, "available": True, "authorized": True, "compatible": True,
                "capabilities": {"start": "supported", "stdin": "supported", "output": "supported", "status": "supported", "cancel": "supported", "recovery": "partial"},
                "limitations": ["OS process identity is fully verified only on Linux /proc; on other platforms ambiguous process state is not killed automatically"]}

    def execute(self, run_id: str, execution: dict[str, Any], task: dict[str, Any], prompt: str, cwd: Path) -> dict[str, Any]:
        adapter = create_adapter(execution["agent"], self.config)
        capability = adapter.discover()
        if not capability.installed:
            raise RuntimeUnavailable(f"Agent executable for {execution['agent']} is not installed")
        if not capability.authorized:
            raise RuntimeUnavailable(f"Agent {execution['agent']} is not authorized by agents.allow")
        if not capability.supported:
            raise RuntimeUnavailable(f"Agent {execution['agent']} does not expose a validated headless prompt interface")
        # Modification permission is independent of Worktree isolation.
        if task.get("modifies_repository") and capability.permission_profile in {"unknown", "configurable_but_unset"} and not self.config.get("security", {}).get("allow_unverified_agent_permissions", False):
            raise RuntimeUnavailable(f"{execution['agent']} has no verified safe permission profile for repository writes; Worktree isolation is not a security sandbox")
        # A changing executable or CLI help may cause capability results to differ between plan and run.
        invocation = adapter.build_invocation(prompt, task, self.config, cwd)
        invocation.environment = build_environment(self.config)
        output = self.processes.run(run_id, execution, invocation, adapter, task)
        output["runtime"] = self.runtime_id
        output["adapter_capability"] = capability.to_dict()
        output["adapter"] = adapter
        return output

    def status(self, run_id: str, execution_id: str) -> dict[str, Any]:
        from ..process import inspect_process
        process = self.store.read_process(run_id, execution_id)
        if not process: return {"status": "unknown", "reason": "No process record"}
        return inspect_process(process)

    def cancel(self, run_id: str, execution_id: str) -> dict[str, Any]:
        return self.store.request_cancel(run_id, execution_id)
