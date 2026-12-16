"""Build per-tool argument validators from contracts/tool-contract.schema.json (needs the jsonschema package, 4.18 or newer)."""
from __future__ import annotations
import json
import os
from pathlib import Path

DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))
TOOLS = ("metrics", "logs", "traces", "changes", "events", "runbooks", "alarm_context")


def _registry():
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
    reg, docs = Registry(), {}
    for p in DIR.glob("*.schema.json"):
        d = json.loads(p.read_text())
        docs[p.name] = d
        reg = reg.with_resource(d["$id"], Resource.from_contents(d, DRAFT202012))
    return reg, docs


def argument_validators() -> dict:
    from jsonschema import Draft202012Validator
    reg, docs = _registry()
    base = docs["tool-contract.schema.json"]["$id"]
    out = {}
    for tool in TOOLS:
        v = Draft202012Validator({"$ref": f"{base}#/$defs/{tool}_request"}, registry=reg)
        out[tool] = (lambda vv: (lambda args: [e.message for e in vv.iter_errors(args)]))(v)
    return out


def schema_validator(file: str, definition: str):
    from jsonschema import Draft202012Validator
    reg, docs = _registry()
    return Draft202012Validator({"$ref": f"{docs[file]['$id']}#/$defs/{definition}"}, registry=reg)
