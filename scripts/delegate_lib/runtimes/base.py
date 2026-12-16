"""Shared Runtime Contract and deterministic runtime selector (`auto`, `headless`, `herdr`)."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from ..common import Refused, SCHEMA_VERSION
from ..schemas import load_schema, validate_schema


class RuntimeContract(ABC):
    """Common interface implemented independently by Headless and Herdr runtimes."""

    runtime_id: str = ""
    display_name: str = ""

    @abstractmethod
    def discover(self, cfg: dict[str, Any], env: dict[str, str] | None = None) -> dict[str, Any]:
        """Return a Runtime Capability Descriptor matching runtime-capability.schema.json."""
        raise NotImplementedError

    @abstractmethod
    def submit(
        self,
        execution: dict[str, Any],
        adapter: dict[str, Any],
        argv: list[str],
        prompt_text: str,
        prompt_file: Path,
        workdir: Path,
        env: dict[str, str],
        artifacts_dir: Path,
    ) -> dict[str, Any]:
        """Initialize and submit execution to this runtime, returning updated process/runtime metadata."""
        raise NotImplementedError

    @abstractmethod
    def reconcile_status(self, execution: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
        """Inspect real process/session state and return normalized update {status, exit_code, cancel, note, warning, error}."""
        raise NotImplementedError

    @abstractmethod
    def read_output(self, execution: dict[str, Any], tail_bytes: int = 8192) -> tuple[str, bool]:
        """Read available execution output without altering execution state."""
        raise NotImplementedError

    @abstractmethod
    def cancel(self, execution: dict[str, Any], grace_seconds: int, reason: str) -> dict[str, Any]:
        """Request cancellation and report explicit cancellation stage."""
        raise NotImplementedError

    @abstractmethod
    def cleanup_runtime_resources(self, execution: dict[str, Any], *, approved: str | None = None) -> dict[str, Any]:
        """Clean up runtime-owned sessions/panes if applicable, preserving user-owned resources."""
        raise NotImplementedError

    def validate_descriptor(self, descriptor: dict[str, Any]) -> dict[str, Any]:
        descriptor.setdefault("schema_version", SCHEMA_VERSION)
        errs = validate_schema(descriptor, load_schema("runtime-capability"))
        if errs:
            raise Refused("invalid runtime descriptor: " + "; ".join(errs))
        return descriptor


class RuntimeSelector:
    """Selects Headless or Herdr under strict vs auto policies without silent strict fallback."""

    @staticmethod
    def select(
        cfg: dict[str, Any],
        adapter: dict[str, Any],
        runtimes: dict[str, RuntimeContract],
        *,
        requested_runtime: str | None = None,
        env: dict[str, str] | None = None,
    ) -> tuple[RuntimeContract, dict[str, Any] | None]:
        src_env = env if env is not None else dict(os.environ)
        mode = requested_runtime or cfg.get("runtime", "auto")
        if mode not in ("auto", "headless", "herdr"):
            raise Refused(f"invalid runtime selection: {mode!r}")

        sup = set(adapter.get("supported_runtimes") or [])
        caps = adapter.get("capabilities") or {}

        headless_rt = runtimes["headless"]
        herdr_rt = runtimes["herdr"]
        headless_desc = headless_rt.discover(cfg, src_env)
        herdr_desc = herdr_rt.discover(cfg, src_env)

        if mode == "headless":
            if not headless_desc["available"] or caps.get("headless") is not True:
                raise Refused(
                    f"headless runtime requested strictly, but adapter {adapter['id']} does not support headless execution"
                )
            return headless_rt, None

        if mode == "herdr":
            if not herdr_desc["authorized"]:
                raise Refused(
                    "herdr runtime requires explicit opt-in (set herdr.enabled: true, runtime: herdr, or --runtime herdr)"
                )
            if not herdr_desc["env_ready"]:
                raise Refused(
                    "HERDR_ENV=1 is required to control the current Herdr session; strict herdr mode will not fall back to headless"
                )
            if not herdr_desc["available"]:
                raise Refused(
                    "herdr runtime requested strictly, but herdr CLI or running server is unavailable: "
                    + "; ".join(herdr_desc.get("limitations") or [])
                )
            if "herdr" not in sup or caps.get("herdr") is False or not adapter.get("herdr_kind"):
                raise Refused(
                    f"herdr runtime requested strictly, but adapter {adapter['id']} does not support Herdr"
                )
            return herdr_rt, None

        # mode == "auto"
        prefer_herdr = bool((cfg.get("herdr") or {}).get("enabled")) and bool((cfg.get("herdr") or {}).get("prefer_in_session"))
        if prefer_herdr:
            if (
                herdr_desc["authorized"]
                and herdr_desc["env_ready"]
                and herdr_desc["available"]
                and "herdr" in sup
                and caps.get("herdr") is not False
                and adapter.get("herdr_kind")
            ):
                return herdr_rt, None
            # Record explicit fallback from preferred herdr to headless if headless works
            if headless_desc["available"] and caps.get("headless") is True:
                return headless_rt, {
                    "from": "herdr",
                    "to": "headless",
                    "reason": "herdr preferred in auto mode but unavailable/incompatible in current environment",
                }
            raise Refused("auto runtime selection found no compatible runtime (neither herdr nor headless)")

        if headless_desc["available"] and caps.get("headless") is True:
            return headless_rt, None

        if (
            herdr_desc["authorized"]
            and herdr_desc["env_ready"]
            and herdr_desc["available"]
            and "herdr" in sup
            and adapter.get("herdr_kind")
        ):
            return herdr_rt, {
                "from": "headless",
                "to": "herdr",
                "reason": "headless unsupported by adapter; selected authorized Herdr runtime",
            }

        raise Refused(
            f"auto runtime selection found no eligible runtime for agent {adapter['id']}; "
            f"headless_caps={caps.get('headless')!r}, herdr_ready={herdr_desc['available'] and herdr_desc['authorized'] and herdr_desc['env_ready']}"
        )
