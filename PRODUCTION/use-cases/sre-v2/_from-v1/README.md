# _from-v1/: read-only snapshot of reusable v1 source

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [../DESIGN-PLAN.md](../DESIGN-PLAN.md) D1; [../docs/08-v1-reuse-map.md](../docs/08-v1-reuse-map.md)

- **Snapshot date:** 2026-11-27.
- **Source:** `PRODUCTION/use-cases/sre/` at git commit `746f752a88db1d3a9e7ceac0c002b8134164a703` (output of `git rev-parse HEAD`). Some v1 files were uncommitted when copied, so the snapshot is the working-tree content on that date.
- **Do not edit anything here.** This folder is a frozen reference copy. Adapt copies into the real folders (`agents/`, `evals/`, `ui/`, `tools/`, `infra/`) in later tasks, following the decisions in [../docs/08-v1-reuse-map.md](../docs/08-v1-reuse-map.md).
- v1 itself in `../../sre/` stays frozen and untouched.

## What was copied

| Folder | From v1 | Notes |
|---|---|---|
| `agents/` | `agents/` | Without `__pycache__` and `*.pyc` |
| `evals/` | `evals/*.py` | **Without `evals/reports/`** (they contain real identifiers and synthetic scenario results) |
| `gui/` | `gui/` | Without `__pycache__` |
| `tools/lambda/` | `tools/lambda/handler.py`, `build.sh` | Without `build/` (zip and staged synthetic data) |
| `infra/` | `infra/*.yaml` except `06-ticketing-stub.yaml`, and `build-and-push.sh` | |

## What was deliberately not copied

`.venv`, `synthetic-data/`, `infra/params-*.json`, `infra/ticketing-*.json`, `tools/ticketing-stub/`, `infra/06-ticketing-stub.yaml`, `tools/common/` (fixtures), `tools/Dockerfile`, `evals/reports/`, `tools/lambda/build/`, the three v1 operator helper scripts under `infra/`, and the v1 security review pages (they stay in v1).

## Account-specific values still present in this snapshot

These are v1 deployment values. They must be parameterized when the files are adapted. No secret values were found (no access keys, no client secrets). The affected files and kinds of value are listed in [../docs/TASK-1-REPORT.md](../docs/TASK-1-REPORT.md).
