#!/usr/bin/env python3
"""Validate every example in contracts/examples against the JSON Schemas in this folder.

Usage (needs the `jsonschema` package, 4.18 or newer, which pulls in `referencing`):

    python3 -m venv /tmp/sre2-venv && /tmp/sre2-venv/bin/pip install jsonschema
    /tmp/sre2-venv/bin/python contracts/validate_examples.py

`examples/manifest.json` lists each example, the schema file, the definition inside it
(or null when the whole file is the schema) and whether it must be valid. Files under
`examples/invalid/` MUST fail validation; a pass there is reported as an error because it
means the contract is too loose.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

HERE = Path(__file__).resolve().parent


def load_registry() -> tuple[Registry, dict[str, dict]]:
    schemas: dict[str, dict] = {}
    registry = Registry()
    for path in sorted(HERE.glob("*.schema.json")):
        doc = json.loads(path.read_text())
        schemas[path.name] = doc
        registry = registry.with_resource(doc["$id"], Resource.from_contents(doc, DRAFT202012))
    return registry, schemas


def validator_for(schemas: dict[str, dict], registry: Registry, file: str, def_name: str | None):
    doc = schemas[file]
    if def_name:
        schema = {"$ref": f"{doc['$id']}#/$defs/{def_name}"}
    else:
        schema = {"$ref": doc["$id"]}
    return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())


def main() -> int:
    registry, schemas = load_registry()
    # Every schema must itself be a valid 2020-12 schema.
    for name, doc in schemas.items():
        Draft202012Validator.check_schema(doc)
    manifest = json.loads((HERE / "examples" / "manifest.json").read_text())
    failures = 0
    for item in manifest:
        instance = json.loads((HERE / item["file"]).read_text())
        v = validator_for(schemas, registry, item["schema"], item["def"])
        errors = sorted(v.iter_errors(instance), key=lambda e: list(e.path))
        ok = not errors
        expected = item["valid"]
        status = "ok" if ok == expected else "FAIL"
        if ok != expected:
            failures += 1
        note = "" if ok else f" ({errors[0].message[:90]})"
        print(f"{status:4s} {'valid  ' if expected else 'invalid'} {item['file']}{note if not expected or not ok else ''}")
        if ok != expected and errors:
            for e in errors[:3]:
                print(f"       at {list(e.path)}: {e.message[:140]}")
    print(f"\n{len(manifest)} examples checked, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
