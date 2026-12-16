"""Strict and automatic runtime selection."""
from __future__ import annotations
from typing import Any
from .headless import HeadlessRuntime
from .herdr import HerdrRuntime
from ..errors import RuntimeUnavailable


def select_runtime(preference: str, config: dict[str, Any], store, explicit_selection: bool = False, required_capabilities: list[str] | None = None):
    # Every runtime must prove it can start a task; unknown is not sufficient.
    required = required_capabilities if required_capabilities is not None else ["start"]
    if preference not in {"auto", "headless", "herdr"}:
        raise RuntimeUnavailable(f"Unsupported runtime identifier: {preference}")
    headless = HeadlessRuntime(config, store)
    herdr = HerdrRuntime(config, store, explicit_selection=explicit_selection)
    if preference == "headless":
        state = headless.discover()
        if not state["available"] or any(state["capabilities"].get(cap) != "supported" for cap in required):
            raise RuntimeUnavailable("Headless Runtime unavailable or required capability is not proven: " + "; ".join(state.get("limitations", [])))
        return headless, {"selected": "headless", "reason": "strict runtime selection", "fallback": False}
    if preference == "herdr":
        state = herdr.discover()
        if not state["available"]:
            raise RuntimeUnavailable("Strict Herdr Runtime unavailable; automatic fallback is prohibited: " + "; ".join(state.get("limitations", [])))
        if any(state["capabilities"].get(cap) != "supported" for cap in required):
            raise RuntimeUnavailable("Strict Herdr Runtime has an unknown or unsupported required capability; strict selection fails without fallback")
        return herdr, {"selected": "herdr", "reason": "strict runtime selection and explicit opt-in", "fallback": False}
    # Auto: prefer headless unless the user has explicitly opted in to Herdr and
    # its actual capabilities satisfy requirements. No ambiguous fallback.
    if config.get("security", {}).get("herdr_opt_in", False):
        state = herdr.discover()
        if state["available"] and all(state["capabilities"].get(cap) == "supported" for cap in required):
            return herdr, {"selected": "herdr", "reason": "authorized Herdr satisfies required capabilities", "fallback": False}
    state = headless.discover()
    if not state["available"] or any(state["capabilities"].get(cap) != "supported" for cap in required):
        raise RuntimeUnavailable("Auto runtime selection found no authorized runtime that proves the required capabilities")
    herdr_candidate = herdr.discover() if config.get("security", {}).get("herdr_opt_in", False) else None
    fell_back = bool(herdr_candidate and herdr_candidate.get("available") and any(herdr_candidate.get("capabilities", {}).get(cap) != "supported" for cap in required))
    reason = "Headless selected because opted-in Herdr did not prove the required capabilities" if fell_back else "default eligible runtime; Herdr not opted in or not available"
    return headless, {"selected": "headless", "reason": reason, "fallback": fell_back}
