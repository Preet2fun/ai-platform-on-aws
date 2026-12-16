#!/usr/bin/env python3
"""Apply the gate to a results file. Exit codes: 0 pass, 3 hard gate failed, 4 baseline regression.
  evals/verify_gate.py results.json [--baseline baseline.json] [--accept-baseline out.json]
results.json is a list of evaluator rows produced by sre2eval.evaluators.evaluate_run. Accepting a baseline requires a passing run and a typed
confirmation (design section 8, step 8)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sre2eval import gate  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--baseline")
    ap.add_argument("--accept-baseline", metavar="OUT")
    ap.add_argument("--judge-alarm", action="store_true")
    a = ap.parse_args()
    rows = json.loads(Path(a.results).read_text())
    base = json.loads(Path(a.baseline).read_text()) if a.baseline else None
    code, msgs = gate.verdict(rows, base, a.judge_alarm)
    dims = gate.dimension_scores(rows)
    print(f"{'dimension':<18}{'new':>8}{'baseline':>10}")
    for d, v in dims.items():
        print(f"{d:<18}{v['mean']:>8.3f}{(base['dimensions'][d]['mean'] if base and d in base['dimensions'] else float('nan')):>10.3f}")
    print("terminal states:", gate.terminal_distribution(rows))
    for m in msgs:
        print(("FAIL " if code else "note ") + m)
    if a.accept_baseline:
        if code != 0:
            print("refusing to accept a baseline from a failing run")
            return code
        if input("Type ACCEPT to store this run as the baseline: ").strip() != "ACCEPT":
            print("aborted")
            return 1
        Path(a.accept_baseline).write_text(json.dumps(gate.make_baseline(rows), indent=1))
        print("baseline written to", a.accept_baseline)
    return code


if __name__ == "__main__":
    sys.exit(main())
