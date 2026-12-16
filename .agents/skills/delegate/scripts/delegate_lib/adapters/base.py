"""Provider-neutral Agent Adapter contract."""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from ..models import Capability

@dataclass
class Invocation:
    argv: list[str]
    prompt: str
    cwd: Path
    environment: dict[str, str]
    timeout_seconds: int
    output_format: str = "text"
    requested_model: str | None = None
    requested_effort: str | None = None
    effective_model: str | None = None
    effective_effort: str | None = None
    selection_reason: str = "adapter defaults; no explicit model or effort request"

@dataclass
class ParsedOutput:
    status: str
    summary: str
    raw_stdout: str
    raw_stderr: str
    structured: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    warnings: list[str] | None = None

class AgentAdapter(ABC):
    canonical_id: str
    display_name: str
    executable_names: tuple[str, ...]
    adapter_version = "1.0"

    @abstractmethod
    def discover(self) -> Capability: ...

    @abstractmethod
    def build_invocation(self, prompt: str, task: dict[str, Any], config: dict[str, Any], cwd: Path) -> Invocation: ...

    @abstractmethod
    def parse_output(self, stdout: str, stderr: str, exit_code: int, config: dict[str, Any]) -> ParsedOutput: ...

    @staticmethod
    def supports(capabilities: dict[str, str], capability: str) -> bool:
        return capabilities.get(capability, "unknown") == "supported"
