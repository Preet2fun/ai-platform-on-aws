# Vendored library for the guide
Status: Draft v1.0 | Date: 2026-12-16 | Depends on: [../guide-plan.md](../guide-plan.md)
The guide inlines one third-party library so that the finished HTML file works offline and loads nothing from the network.
| Item | Value |
|---|---|
| Library | Mermaid (diagram rendering) |
| Version | 12.4.1 |
| Licence | MIT (the bundle also contains smaller libraries under permissive licences; their notices belong in `THIRD-PARTY-NOTICES`) |
| Source | `https://cdn.jsdelivr.net/npm/mermaid@12.4.1/dist/mermaid.min.js` (the npm package `mermaid`) |
| SHA-256 | `9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820` |
| Stored | `docs/guide/vendor/mermaid-12.4.1.min.js`, downloaded by `scripts/build_guide.py`, not committed (5.7 MB) |
To update: change `MERMAID_VERSION` and `MERMAID_SHA256` in `scripts/build_guide.py` together, rebuild, and look at every diagram.
