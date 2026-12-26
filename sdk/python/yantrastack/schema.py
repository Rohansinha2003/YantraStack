"""Checks manifests against the JSON Schemas in packages/schemas, without another dependency.

Supports the parts of JSON Schema those files use.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

_KINDS: dict[str, tuple[type, ...]] = {
    "object": (dict,), "array": (list,), "string": (str,), "boolean": (bool,), "integer": (int,), "number": (int, float), "null": (type(None),),
}


@cache
def load(name: str) -> dict[str, Any]:
    return json.loads((Path(__file__).parent / "schemas" / f"{name}.schema.json").read_text())


def problems(name: str, value: Any) -> list[str]:
    """Everything wrong with ``value`` as a document of kind ``name`` (app, driver, ...)."""
    root = load(name)
    return _check(value, root, root, "")


def _check(value: Any, s: dict[str, Any], root: dict[str, Any], at: str) -> list[str]:
    if ref := s.get("$ref"):
        s = root["$defs"][ref.rsplit("/", 1)[1]]
    here = at or "the document"
    if "const" in s and value != s["const"]:
        return [f"{here} must be {s['const']}"]
    if "enum" in s and value not in s["enum"]:
        return [f"{here} must be one of: {', '.join(map(str, s['enum']))}"]
    if kind := s.get("type"):
        kinds = kind if isinstance(kind, list) else [kind]
        if not any(isinstance(value, _KINDS[k]) and not (isinstance(value, bool) and k in ("integer", "number")) for k in kinds):
            return [f"{here} must be of type {' or '.join(kinds)}"]
    out: list[str] = []
    if isinstance(value, str):
        if "pattern" in s and not re.search(s["pattern"], value):
            out.append(f"{here} is not valid: {value!r}" + (f" ({s['description']})" if "description" in s else ""))
        if not s.get("minLength", 0) <= len(value) <= s.get("maxLength", 10**6):
            out.append(f"{here} must be {s.get('minLength', 0)} to {s.get('maxLength', 10**6)} characters long")
    elif isinstance(value, int | float) and not isinstance(value, bool):
        if value < s.get("minimum", value) or value > s.get("maximum", value):
            out.append(f"{here} must be between {s.get('minimum', '-inf')} and {s.get('maximum', 'inf')}")
    elif isinstance(value, list):
        if len(value) < s.get("minItems", 0):
            out.append(f"{here} needs at least {s['minItems']} item")
        for i, item in enumerate(value):
            out += _check(item, s.get("items", {}), root, f"{at}[{i}]")
    elif isinstance(value, dict):
        known = s.get("properties", {})
        out += [f"{here} is missing {key}" for key in s.get("required", []) if key not in value]
        extra = s.get("additionalProperties", True)
        for key, item in value.items():
            path = f"{at}.{key}" if at else str(key)
            if key in known:
                out += _check(item, known[key], root, path)
            elif extra is False:
                out.append(f"{path} is not a known field")
            elif isinstance(extra, dict):
                out += _check(item, extra, root, path)
    return out
