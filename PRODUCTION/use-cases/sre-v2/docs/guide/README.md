# docs/guide/: the single-file guide
Status: Draft v1.0 | Date: 2026-12-16 | Depends on: [../guide-plan.md](../guide-plan.md); [VENDOR.md](VENDOR.md)
Seven tabs (overview, architecture, low-level design, security, quality, AWS, adoption) built into one offline HTML file.
| Path | Contents |
|---|---|
| `src/*.html` | One fragment per page. Fictional tenant names and the product name are tokens such as `[[T1]]` and `[[PRODUCT]]`, defined once in `scripts/build_guide.py` |
| `assets/guide.css`, `assets/guide.js` | Look and tab behaviour: hash routing, search (press `/`), a table of contents per page, copy buttons, print of all pages |
| `vendor/` | The pinned Mermaid library, downloaded on first build (not committed) |
| `dist/rootline-guide.html` | The built file (not committed) |
Build and open: `python3 scripts/build_guide.py --open`. The build fails on broken links, outside resources, and identifiers or names that must not be published.
