"""Stdlib-only JSON Schema validator for Delegate contracts."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from .common import SKILL_DIR, read_json

TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "object": dict,
    "array": list,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}


@lru_cache(maxsize=32)
def load_schema(name: str, schema_dir: Path | None = None) -> dict[str, Any]:
    base = schema_dir or (SKILL_DIR / "schemas")
    return read_json(base / f"{name}.schema.json")


def validate_schema(instance: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    errors: list[str] = []
    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if isinstance(expected_type, list) else [expected_type]
        matched = any(
            isinstance(instance, TYPE_MAP[t]) and not (t in ("integer", "number") and isinstance(instance, bool))
            for t in allowed
            if t in TYPE_MAP
        )
        if not matched:
            return [f"{path}: expected {allowed}, got {type(instance).__name__}"]

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: expected constant {schema['const']!r}, got {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: {instance!r} not in allowed values {schema['enum']}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: {instance} > maximum {schema['maximum']}")

    if isinstance(instance, dict):
        for req in schema.get("required", []):
            if req not in instance:
                errors.append(f"{path}: missing required field {req!r}")
        props = schema.get("properties", {})
        for key, sub_schema in props.items():
            if key in instance:
                errors.extend(validate_schema(instance[key], sub_schema, f"{path}.{key}"))
        addl = schema.get("additionalProperties")
        if isinstance(addl, dict):
            for key, val in instance.items():
                if key not in props:
                    errors.extend(validate_schema(val, addl, f"{path}.{key}"))
        elif addl is False:
            for key in instance:
                if key not in props:
                    errors.append(f"{path}: unexpected property {key!r}")

    if isinstance(instance, list) and "items" in schema:
        item_schema = schema["items"]
        for idx, val in enumerate(instance):
            errors.extend(validate_schema(val, item_schema, f"{path}[{idx}]"))

    return errors
