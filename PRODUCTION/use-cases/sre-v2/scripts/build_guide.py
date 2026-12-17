#!/usr/bin/env python3
"""Build the single-file guide: docs/guide/dist/rootline-guide.html from docs/guide/src/*.html, assets/ and a pinned Mermaid library.
  python3 scripts/build_guide.py [--open]
The Mermaid library (MIT) is not committed: it is downloaded once into docs/guide/vendor/, pinned by version and sha256 (see
docs/guide/VENDOR.md) and inlined, so the finished file works offline. The build fails on: unresolved [[TOKENS]], duplicate or missing anchors,
links to pages that do not exist, any reference that would load an outside resource, account ids, emails, keys, local paths, and names in the
private denylist (scripts/oss_patterns.py)."""
import argparse
import datetime
import hashlib
import html
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oss_patterns import load_denylist, scan_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
G = ROOT / "docs" / "guide"
MERMAID_VERSION = "12.4.1"
MERMAID_URL = f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.min.js"
MERMAID_SHA256 = "9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820"
GUIDE_VERSION = "0.1.0 (skeleton)"
PRODUCT, TAGLINE = "Rootline", "Follow the line from symptom to root cause"
# fictional companies, one per identity type; change here and every page follows
TOKENS = {
    "PRODUCT": PRODUCT,
    "T1": "Bluepeak Apparel", "T1ID": "tenant-a", "T1IDP": "Amazon Cognito users",
    "T2": "Cedarline Foods", "T2ID": "tenant-b", "T2IDP": "Okta (OIDC)",
    "T3": "Harborview Electronics", "T3ID": "tenant-c", "T3IDP": "Microsoft Entra (SAML)",
}
PAGES = [  # slug, tab label, file
    ("overview", "Overview", "01-overview.html"), ("architecture", "Architecture", "02-architecture.html"),
    ("design", "Low-level design", "03-design.html"), ("security", "Security", "04-security.html"),
    ("quality", "Quality", "05-quality.html"), ("aws", "AWS", "06-aws.html"), ("adopt", "Adoption", "07-adopt.html"),
]
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline' 'unsafe-eval'; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"


def mermaid_js() -> str:
    cache = G / "vendor" / f"mermaid-{MERMAID_VERSION}.min.js"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading mermaid {MERMAID_VERSION} ...")
        try:
            cache.write_bytes(urllib.request.urlopen(MERMAID_URL, timeout=60).read())
        except Exception:                      # some Python builds lack a certificate bundle; curl uses the system one
            subprocess.run(["curl", "-fsSL", MERMAID_URL, "-o", str(cache)], check=True)
    data = cache.read_bytes()
    if hashlib.sha256(data).hexdigest() != MERMAID_SHA256:
        cache.unlink()
        sys.exit("mermaid checksum mismatch: file removed; check docs/guide/VENDOR.md before updating the pinned hash")
    return data.decode("utf-8")


def fill(text: str, errors: list, where: str) -> str:
    def sub(m):
        k = m.group(1)
        if k not in TOKENS:
            errors.append(f"{where}: unknown token [[{k}]]")
            return m.group(0)
        return TOKENS[k]
    return re.sub(r"\[\[([A-Z0-9]+)\]\]", sub, text)


def chrome():
    for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "google-chrome", "chromium", "chromium-browser"):
        if Path(c).exists() or subprocess.run(["which", c], capture_output=True).returncode == 0:
            return c
    return None


def render_check(out: Path, per_page: list) -> list:
    """Open every page in headless Chrome: each Mermaid block must render to a diagram, none to an error picture."""
    c = chrome()
    if not c:
        print("render check skipped: no Chrome or Chromium found")
        return []
    errs = []
    for slug, expected in per_page:
        dom = subprocess.run([c, "--headless=new", "--disable-gpu", "--no-sandbox", "--virtual-time-budget=12000", "--dump-dom", f"file://{out}#{slug}"],
                             capture_output=True, text=True).stdout
        dom = re.sub(r"(?s)<script.*?</script>", "", dom)
        good = len(re.findall(r'<svg[^>]*id="mermaid-[^"]*"[^>]*aria-roledescription="(?!error)', dom))
        if "Syntax error in text" in dom or "Diagram could not be rendered" in dom:
            errs.append(f"page {slug}: a diagram has a syntax error (see it in the browser)")
        elif good != expected:
            errs.append(f"page {slug}: {expected} diagrams in the source, {good} rendered")
    print(f"render check: {len(per_page)} pages opened in headless Chrome" + (" with problems" if errs else ", all diagrams rendered"))
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", action="store_true")
    a = ap.parse_args()
    errors: list[str] = []
    css = (G / "assets" / "guide.css").read_text()
    js = (G / "assets" / "guide.js").read_text()
    pages_html, ids, links = [], {}, []
    for slug, label, fn in PAGES:
        body = fill((G / "src" / fn).read_text(), errors, fn)
        title = re.search(r"<h1>(.*?)</h1>", body)
        pages_html.append(f'<section class="page" id="p-{slug}" data-title="{html.escape(title.group(1) if title else label)}">\n{body}</section>')
        for i in re.findall(r'\bid="([^"]+)"', body):
            key = f"{slug}/{i}"
            if key in ids:
                errors.append(f"{fn}: duplicate id {i}")
            ids[key] = True
        for href in re.findall(r'href="(#[^"]*)"', body):
            links.append((fn, slug, href))
    slugs = {s for s, _, _ in PAGES}
    for fn, slug, href in links:
        h = href[1:].lstrip("/")
        if "/" in h:
            ps, anchor = h.split("/", 1)
            if ps not in slugs or f"{ps}/{anchor}" not in ids:
                errors.append(f"{fn}: broken link {href}")
        elif h in slugs:
            pass
        elif f"{slug}/{h}" not in ids:
            errors.append(f"{fn}: broken in-page link {href}")
    built = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or "unknown"
    except OSError:
        commit = "unknown"
    tabs = "".join(f'<a href="#{s}" data-page="{s}" role="tab" aria-selected="false"><span class="n">{i}</span>{l}</a>' for i, (s, l, _) in enumerate(PAGES, 1))
    mer_js = mermaid_js().replace("</script", "<\\/script")
    guide_js = js.replace("</script", "<\\/script")
    pages_joined = "\n".join(pages_html)
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}"><meta name="referrer" content="no-referrer">
<title>{PRODUCT} guide</title><style>{css}</style></head>
<body data-name="{PRODUCT} guide">
<header class="top"><div class="bar"><div class="brand">{PRODUCT}<small>{TAGLINE}</small></div><nav class="tabs" role="tablist">{tabs}</nav>
<div class="search"><input id="q" type="search" placeholder="Search (press /)" aria-label="Search the guide" autocomplete="off"><div class="results" id="results"></div></div></div></header>
<div class="wrap"><aside class="toc" id="toc" aria-label="On this page"></aside><main>
{pages_joined}
</main></div>
<footer class="foot">{PRODUCT} guide {GUIDE_VERSION} | built {built} | commit {commit} | Apache-2.0 | Not affiliated with or endorsed by Amazon Web Services, Okta or Microsoft. Product names are used to describe compatibility.</footer>
<script>{mer_js}</script>
<script>{guide_js}</script>
</body></html>
"""
    # checks on the finished file (the vendored library is excluded from the pattern scan)
    shell = doc.replace(mer_js, "")
    if re.search(r"""<(?:script|link|img|iframe|source|video|audio)\b[^>]*\b(?:src|href)\s*=\s*["']?(?:https?:)?//""", shell):
        errors.append("a tag would load an outside resource")
    if "[[" in shell:
        errors.append("unresolved [[token]] in the output")
    for cat, sev, val, n in scan_text(shell, load_denylist()):
        if cat in ("cloudfront_domain", "okta_org", "cognito_pool_id"):
            continue
        errors.append(f"identifier in output ({cat}): {val}")
    out = G / "dist" / "rootline-guide.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc)
    errors += render_check(out, [(s, sum(1 for _ in re.finditer(r'class="mermaid"', ph))) for (s, _, _), ph in zip(PAGES, pages_html)])
    mer = sum(p.count('class="mermaid"') for p in pages_html)
    print(f"built {out.relative_to(ROOT)}  {len(doc) / 1e6:.1f} MB  pages={len(PAGES)}  diagrams={mer}  anchors={len(ids)}  links checked={len(links)}")
    for e in errors:
        print("ERROR", e)
    if a.open and not errors:
        subprocess.run(["open", str(out)])
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
