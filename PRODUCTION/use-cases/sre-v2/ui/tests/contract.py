"""Load the JSON Schemas from contracts/ (jsonschema 4.18+)."""
import json
import os
from pathlib import Path
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

DIR = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))


def validator(definition: str, file: str = "investigation.schema.json"):
    reg = Registry()
    docs = {}
    for p in DIR.glob("*.schema.json"):
        d = json.loads(p.read_text()); docs[p.name] = d
        reg = reg.with_resource(d["$id"], Resource.from_contents(d, DRAFT202012))
    return Draft202012Validator({"$ref": f"{docs[file]['$id']}#/$defs/{definition}"}, registry=reg)
