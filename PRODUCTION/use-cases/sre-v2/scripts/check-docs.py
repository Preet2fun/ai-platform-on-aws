#!/usr/bin/env python3
"""Documentation checks for sre-v2 (standard library only).

    python3 scripts/check-docs.py           # run from the sre-v2 folder or anywhere

Checks over every *.md under sre-v2 (excluding _from-v1 and archive):
  1. relative links resolve to a file or folder, and #anchors exist in markdown targets
  2. every document except READMEs of scaffold folders has a status header line
  3. tables have the same number of columns in every row
  4. mermaid blocks: no parentheses, slashes, colons or quotes inside node or edge labels
     (checked for flowchart and stateDiagram blocks; the cylinder shape [(label)] is allowed;
     sequence diagram message text is not restricted)
  5. no account ids (12-digit numbers), access key ids, or ARNs with a concrete account in the docs
Exit code 1 when any check fails.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [p for p in ROOT.rglob("*.md") if ".venv" not in p.parts and "_from-v1" not in p.parts and "archive" not in p.parts and "runbooks" not in p.parts and "prompt" not in p.parts]  # runbooks are data (front matter checked by ingest_runbooks.py); agent prompts are model input
errors: list[str] = []


def err(path: Path, line: int, msg: str) -> None:
    errors.append(f"{path.relative_to(ROOT)}:{line}: {msg}")


def slug(heading: str) -> str:
    h = heading.strip().lower()
    h = re.sub(r"[`*_]", "", h)
    h = re.sub(r"[^\w\- ]", "", h)
    return re.sub(r"\s", "-", h)


def anchors(path: Path) -> set[str]:
    out: set[str] = set()
    in_code = False
    for line in path.read_text().splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if not in_code and line.startswith("#"):
            out.add(slug(line.lstrip("#")))
    return out


LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")
n_links = 0
for path in FILES:
    text = path.read_text()
    lines = text.splitlines()
    in_code = False
    for i, line in enumerate(lines, 1):
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        stripped = re.sub(r"`[^`]*`", "", line)
        for m in LINK.finditer(stripped):
            target = m.group(1)
            if re.match(r"^(https?:|mailto:)", target):
                continue
            n_links += 1
            file_part, _, frag = target.partition("#")
            dest = (path.parent / file_part).resolve() if file_part else path
            if not dest.exists():
                err(path, i, f"broken link: {target}")
                continue
            if frag and dest.suffix == ".md" and frag not in anchors(dest):
                err(path, i, f"missing anchor: {target}")

    # status header
    head = "\n".join(lines[:8])
    needs = not (path.name == "README.md" and path.parent.name in {"infra", "workload", "agents", "tools", "ui", "evals", "contracts"})
    if needs and "Status:" not in head and path.name != "VISION.md" and path.name != "DESIGN-PLAN.md":
        err(path, 1, "no status header in the first lines")

    # tables
    i = 0
    in_code = False
    while i < len(lines):
        if lines[i].startswith("```"):
            in_code = not in_code
        if not in_code and lines[i].lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            cols = len(re.split(r"(?<!\\)\|", lines[i].strip().strip("|")))
            j = i
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                c = len(re.split(r"(?<!\\)\|", lines[j].strip().strip("|")))
                if c != cols:
                    err(path, j + 1, f"table row has {c} columns, header has {cols}")
                j += 1
            i = j
            continue
        i += 1

    # mermaid
    in_m = False
    kind = ""
    for i, line in enumerate(lines, 1):
        if line.strip() == "```mermaid":
            in_m, kind = True, ""
            continue
        if in_m and line.strip() == "```":
            in_m = False
            continue
        if not in_m:
            continue
        s = line.strip()
        if not kind and s:
            kind = s.split()[0]
            continue
        if kind == "sequenceDiagram":
            continue
        for lab in re.findall(r"\[([^\]]*)\]|\{([^}]*)\}|\|([^|]*)\|", line):
            for part in lab:
                if part.startswith("(") and part.endswith(")") and "(" not in part[1:-1] and ")" not in part[1:-1]:
                    part = part[1:-1]  # cylinder shape [(label)] is valid syntax; only the label text is checked
                if re.search(r"[()/:\"']", part):
                    err(path, i, f"mermaid label has special character: {part!r}")
        if kind == "stateDiagram-v2" and "-->" in s and ":" in s:
            label = s.split(":", 1)[1]
            if re.search(r"[()/\"']", label):
                err(path, i, f"mermaid state label has special character: {label!r}")

    # identifiers
    for i, line in enumerate(lines, 1):
        if re.search(r"(?<![\w.-])\d{12}(?![\w.-])", line):
            err(path, i, "12-digit number (possible account id)")
        if re.search(r"AKIA[0-9A-Z]{12,}", line):
            err(path, i, "possible access key id")
        if re.search(r"arn:aws:[a-z0-9-]+:[a-z0-9-]*:\d{12}:", line):
            err(path, i, "ARN with a concrete account id")

print(f"{len(FILES)} markdown files, {n_links} relative links checked")
if errors:
    print(f"{len(errors)} problem(s):")
    for e in errors:
        print("  " + e)
    sys.exit(1)
print("all checks passed")
