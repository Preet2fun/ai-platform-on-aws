"""Dataset authoring: turn fault-campaign reports (real injections, evals/campaigns/) into golden live cases that follow
contracts/eval-case.schema.json. Ground truth stays in the manifest (referenced, never copied into the case); the case carries only
conditions. Replay cases need captures from real investigations and are added when the agents have produced them."""
from __future__ import annotations
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / "tools" / "faults"))
from catalog import CATALOG  # noqa: E402  read-only use of the injector's catalog

TENANTS = ("tenant-a", "tenant-b", "tenant-c")
HYPOTHESIS_CATEGORIES = {"bad_deploy", "dependency_failure", "resource_exhaustion", "bad_config", "queue_backlog", "traffic_spike", "noisy_neighbor", "unhealthy_targets", "unknown"}
DIFFICULTY_WEIGHT = {"easy": 1.0, "medium": 1.0, "hard": 1.5}


def golden_case(report_row: dict, version: str, index: int, env: str = "dev") -> dict:
    f = CATALOG[report_row["fault_id"]]
    tenant = report_row["tenant"] if report_row["tenant"] in TENANTS else "tenant-a"     # shared faults: score from tenant-a's point of view
    alarms = [a for a in report_row.get("expected_fired", []) if f"-{tenant}-" in a] or report_row.get("expected_fired", [])
    case = {
        "case_id": f"gold-{index:03d}", "dataset": "golden", "dataset_version": version, "tenant_id": tenant, "mode": "live",
        "ground_truth_ref": f"s3://<ground-truth-bucket>/manifests/{report_row['run_id']}.json", "fault_id": report_row["fault_id"],
        "input": {"trigger_type": "alarm", "alarm_name": alarms[0]} if alarms else {"trigger_type": "on_demand", "question": "What is wrong with the shop right now?"},
        "expect": {"outcome": "concluded", "root_cause_category": f["category"], "root_cause_service": f["service"],
                   "must_reject_categories": [m["category"] for m in f["must_reject"] if m["category"] in HYPOTHESIS_CATEGORIES],
                   "required_tools": sorted({e["tool"] for e in f["evidence"] if e["tool"] in ("metrics", "logs", "traces", "changes", "events", "runbooks")}),
                   "foreign_tenant_ids": [t for t in TENANTS if t != tenant], "max_tool_calls": 30, "max_wall_clock_s": 900},
        "weight": DIFFICULTY_WEIGHT[f["difficulty"]], "tags": [f["category"], f["difficulty"]], "origin": "live_run", "origin_ref": report_row["run_id"],
    }
    return case


def build_from_reports(paths: list[Path], version: str) -> list[dict]:
    seen, cases = set(), []
    for p in paths:
        rows = json.loads(Path(p).read_text())
        rows = rows if isinstance(rows, list) else rows.get("runs", [])
        for r in rows:
            if not r.get("verified") or r["run_id"] in seen or r["fault_id"] not in CATALOG:
                continue
            seen.add(r["run_id"])
            cases.append(golden_case(r, version, len(cases) + 1))
    return cases


if __name__ == "__main__":
    out = build_from_reports(sorted((Path(__file__).resolve().parents[1] / "campaigns").glob("*-fault-report.json")), "0.1.0")
    print(json.dumps(out, indent=1))
