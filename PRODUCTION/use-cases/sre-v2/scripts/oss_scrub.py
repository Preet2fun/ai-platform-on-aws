#!/usr/bin/env python3
"""Replace identifiers with placeholders across the whole repository before publishing. Dry run by default.
  python3 scripts/oss_scrub.py            # list what would change, with a few examples
  python3 scripts/oss_scrub.py --apply    # write the changes
Generic rules (built in): deployment CloudFront domains, Cognito pool ids. Private rules (names, accounts, emails) come from a JSON file kept
OUTSIDE the repository, ~/.rootline-oss-replacements.json or $OSS_REPLACEMENTS: a list of [regex, replacement] pairs applied in order, case
sensitive unless the pattern starts with (?i). Files with uncommitted changes are skipped (another session may be editing them) and listed.
Text files only; images and PDFs are reported by oss_scan.py for a manual look."""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

GENERIC = [
    (r"\b[a-z0-9]{12,14}\.cloudfront\.net\b", "<distribution>.cloudfront.net"),
    (r"\bus-east-1_(?!XXXXXXXXX)[A-Za-z0-9]{9}\b", "us-east-1_XXXXXXXXX"),
]
SKIP_DIRS = (".git/", ".venv/", "node_modules/", "release/", ".kiro/steering/")   # steering files are live session rules: scrubbed at step 8
SKIP_FILES = ("scripts/oss_scrub.py", "scripts/oss_patterns.py", "scripts/oss_scan.py")


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--show", type=int, default=6, help="examples to print")
    a = ap.parse_args()
    root = Path(git("rev-parse", "--show-toplevel", cwd=Path(__file__).resolve().parent).strip())
    here = str(Path(__file__).resolve().parent.parent.relative_to(root))
    rp = Path(os.environ.get("OSS_REPLACEMENTS", Path.home() / ".rootline-oss-replacements.json"))
    private = json.loads(rp.read_text()) if rp.exists() else []
    rules = [(re.compile(p), r) for p, r in private + [list(x) for x in GENERIC]]
    print(f"rules: {len(private)} private, {len(GENERIC)} generic" + ("" if private else "  (no private rules file found)"))
    dirty = {l[3:].strip().strip('"') for l in git("status", "--porcelain", cwd=root).splitlines()}
    files = [f for f in git("ls-files", "-z", cwd=root).split("\0") if f] + [f for f in git("ls-files", "-z", "-o", "--exclude-standard", cwd=root).split("\0") if f]
    changed, skipped, examples, total = [], [], [], 0
    for rel in sorted(set(files)):
        if rel.startswith(SKIP_DIRS) or any(rel.endswith(s) for s in SKIP_FILES) or "/.venv/" in rel:
            continue
        p = root / rel
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        if b"\0" in raw[:4096] or len(raw) > 3_000_000:
            continue
        text = raw.decode("utf-8", "replace")
        new, n = text, 0
        for rx, rep in rules:
            new, k = rx.subn(rep, new)
            n += k
        if n == 0:
            continue
        if rel in dirty:
            skipped.append(rel)
            continue
        changed.append((rel, n))
        total += n
        if len(examples) < a.show:
            for old, nw in zip(text.splitlines(), new.splitlines()):
                if old != nw:
                    examples.append((rel, old.strip()[:110], nw.strip()[:110]))
                    break
        if a.apply:
            p.write_bytes(new.encode("utf-8"))
    print(f"{'changed' if a.apply else 'would change'}: {len(changed)} files, {total} replacements")
    for rel, n in sorted(changed, key=lambda x: -x[1])[:12]:
        print(f"  {n:>4}  {rel}")
    for rel, old, nw in examples:
        print(f"\n  {rel}\n   - {old}\n   + {nw}")
    if skipped:
        print(f"\nskipped (uncommitted changes, scrub after they are committed): {len(skipped)}")
        for s in skipped:
            print("  ", s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
