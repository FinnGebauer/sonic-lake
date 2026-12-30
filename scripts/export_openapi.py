#!/usr/bin/env python3
"""Generate strict TypeScript interfaces directly from Sonic Lake's FastAPI OpenAPI 3.1 schema.

Usage:
  .venv/bin/python scripts/export_openapi.py
  # writes frontend/src/types/api.generated.ts
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend" / "app"))

import main  # noqa: E402


def _schema_to_ts(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]

    if "const" in schema:
        return json.dumps(schema["const"])

    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"])

    if "anyOf" in schema:
        parts = [_schema_to_ts(sub) for sub in schema["anyOf"]]
        return " | ".join(dict.fromkeys(parts))

    if "oneOf" in schema:
        parts = [_schema_to_ts(sub) for sub in schema["oneOf"]]
        return " | ".join(dict.fromkeys(parts))

    t = schema.get("type")
    if isinstance(t, list):
        parts = [_schema_to_ts({**schema, "type": sub}) for sub in t]
        return " | ".join(dict.fromkeys(parts))

    if t == "null":
        return "null"
    if t == "string":
        return "string"
    if t in ("integer", "number"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "array":
        item_ts = _schema_to_ts(schema.get("items", {}))
        if " | " in item_ts:
            return f"({item_ts})[]"
        return f"{item_ts}[]"
    if t == "object":
        addl = schema.get("additionalProperties")
        if isinstance(addl, dict):
            return f"Record<string, {_schema_to_ts(addl)}>"
        props = schema.get("properties")
        if props:
            req = set(schema.get("required") or [])
            fields = [
                f"{k}{'' if k in req else '?'}: {_schema_to_ts(v)}"
                for k, v in props.items()
            ]
            return "{ " + "; ".join(fields) + " }"
        return "Record<string, unknown>"

    return "unknown"


def generate_ts(dest: Path) -> None:
    spec = main.app.openapi()
    schemas: dict[str, Any] = spec.get("components", {}).get("schemas", {})

    lines: list[str] = [
        "/*",
        " * AUTO-GENERATED from FastAPI OpenAPI 3.1 schema — DO NOT EDIT BY HAND.",
        " * Regenerate with: make gen-types",
        " */",
        "",
    ]

    for name in sorted(schemas.keys()):
        schema = schemas[name]
        props = schema.get("properties")
        if schema.get("type") == "object" and isinstance(props, dict):
            req = set(schema.get("required") or [])
            lines.append(f"export interface {name} {{")
            for prop_name, prop_schema in props.items():
                opt = "" if prop_name in req else "?"
                ts_type = _schema_to_ts(prop_schema)
                lines.append(f"  {prop_name}{opt}: {ts_type};")
            lines.append("}")
            lines.append("")
        else:
            lines.append(f"export type {name} = {_schema_to_ts(schema)};")
            lines.append("")

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated {len(schemas)} TypeScript schemas -> {dest}")


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "frontend" / "src" / "types" / "api.generated.ts"
    generate_ts(out)
