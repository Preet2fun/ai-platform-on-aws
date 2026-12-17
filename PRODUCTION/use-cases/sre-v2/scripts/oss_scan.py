#!/usr/bin/env python3
"""Open-source readiness scan of the whole repository (read only). Finds identifiers and secrets that must be replaced before publishing:
account ids, emails, local paths, deployment domains, key and token shapes, and the names in your private denylist (see oss_patterns.py).
  python3 scripts/oss_scan.py [--history] [--out release/oss-scan.json]
Scans every tracked file plus untracked files that are not ignored. --history also lists commit authors, scans commit messages and lists files
that were deleted at some point (they may still hold secrets in old commits; step 8 scans the full history with ggshield).
The JSON report holds the matched values and is git-ignored; never commit it. Exit code 1 when a high severity match exists."""
import argparse
import collections
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oss_patterns import load_denylist, redact, scan_text  # noqa: E402

MAX_BYTES = 2_000_000


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "release" / "oss-scan.json"))
    a = ap.parse_args()
    here = Path(__file__).resolve().parent
    root = Path(git("rev-parse", "--show-toplevel", cwd=here).strip())
    files = git("ls-files", "-z", cwd=root).split("\0") + git("ls-files", "-z", "-o", "--exclude-standard", cwd=root).split("\0")
    deny = load_denylist()
    print(f"repository: {root.name}   files: {len([f for f in files if f])}   private denylist entries: {len(deny)}" + ("" if deny else "  (none found: names are not checked; see oss_patterns.py)"))
    hits, skipped = [], []
    for rel in sorted({f for f in files if f}):
        p = root / rel
        try:
            if not p.is_file() or p.stat().st_size > MAX_BYTES:
                skipped.append(rel)
                continue
            raw = p.read_bytes()
        except OSError:
            continue
        if b"\0" in raw[:4096]:
            skipped.append(rel)
            continue
        for cat, sev, val, n in scan_text(raw.decode("utf-8", "replace"), deny):
            hits.append({"file": rel, "line": n, "category": cat, "severity": sev, "value": val})
    by_cat = collections.Counter((h["category"], h["severity"]) for h in hits)
    by_area = collections.defaultdict(collections.Counter)
    for h in hits:
        by_area["/".join(h["file"].split("/")[:3])][h["category"]] += 1
    print("\nmatches by category")
    for (c, s), n in sorted(by_cat.items(), key=lambda x: (x[0][1] != "high", -x[1])):
        print(f"  {s:<7}{c:<22}{n:>5}   in {len({h['file'] for h in hits if h['category'] == c})} files")
    print("\nmatches by area (first three path levels)")
    for area, cnt in sorted(by_area.items(), key=lambda x: -sum(x[1].values()))[:15]:
        print(f"  {sum(cnt.values()):>4}  {area}   {dict(cnt)}")
    per_file = collections.Counter(h["file"] for h in hits)
    print("\nfiles with the most matches")
    for f, n in per_file.most_common(12):
        print(f"  {n:>4}  {f}")
    highs = [h for h in hits if h["severity"] == "high"]
    if highs:
        print("\nHIGH severity (review first):")
        for h in highs[:15]:
            print(f"  {h['file']}:{h['line']}  {h['category']}  {redact(h['category'], h['value'])}")
    print(f"\nnot scanned (binary or over 2 MB): {len(skipped)}")
    binaries = [f for f in skipped if f.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".pdf", ".svg", ".ico", ".zip"))]
    for f in binaries[:12]:
        print(f"  needs a manual look for names in the image: {f}")
    report = {"hits": hits, "skipped": skipped}
    if a.history:
        authors = collections.Counter(git("log", "--all", "--format=%an <%ae>", cwd=root).splitlines())
        print("\nhistory: authors and committers")
        for k, n in authors.most_common():
            print(f"  {n:>4}  {k}")
        msgs = git("log", "--all", "--format=%H%x00%B%x01", cwd=root).split("\x01")
        mh = []
        for m in msgs:
            if "\0" in m:
                sha, body = m.split("\0", 1)
                for cat, sev, val, n in scan_text(body, deny):
                    mh.append({"commit": sha.strip()[:10], "category": cat, "value": val})
        print(f"history: {len(mh)} matches in commit messages")
        deleted = sorted(set(l for l in git("log", "--all", "--diff-filter=D", "--name-only", "--format=", cwd=root).splitlines() if l))
        print(f"history: {len(deleted)} files existed once and were deleted (review for secrets in old versions)")
        report.update(authors=dict(authors), message_hits=mh, deleted_files=deleted)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    print(f"\nreport (contains matched values, git-ignored): {out}")
    return 1 if highs else 0


if __name__ == "__main__":
    sys.exit(main())
