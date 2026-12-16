"""Shared Runtime Contract."""
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any

class Runtime(ABC):
    runtime_id: str
    @abstractmethod
    def discover(self) -> dict[str, Any]: ...
    @abstractmethod
    def execute(self, *args, **kwargs) -> dict[str, Any]: ...
    @abstractmethod
    def status(self, *args, **kwargs) -> dict[str, Any]: ...
    @abstractmethod
    def cancel(self, *args, **kwargs) -> dict[str, Any]: ...
