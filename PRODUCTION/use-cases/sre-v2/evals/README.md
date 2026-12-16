# evals/: Evaluation system: rule evaluators, replay harness, gate, dataset authoring
Status: Draft v0.2 (rule layer built, Day 11 in progress) | Date: 2026-12-12 | Depends on: [evaluation-and-quality.md](../design-and-architecture/evaluation-and-quality.md); [contracts.md](../design-and-architecture/contracts.md)
**Purpose.** Score investigation runs deterministically, decide pass or fail with the gate in the design, and build cases from real fault campaigns. No model is called here.
## What exists
| Path | Holds |
|---|---|
| `sre2eval/evaluators.py` | Rule evaluators: E1 and E2 (rule parts), E3 structure, E4 grounding, E5 sequence, E6 parameters (checked against `contracts/tool-contract.schema.json`), E8 abstention and Brier score, E9 tenant leak, E10 canary, E11 proposal rules, E12 ground-truth leak, caps (E14, E15). `evaluate_run` returns one record per evaluator |
| `sre2eval/gate.py` | Hard gates (exit 3), per-dimension baseline comparison with the design's tolerance rule, composite, per-case regression for weight 2 or more (exit 4) |
| `sre2eval/replay.py` | Replay harness: relative-time `match_key`, structured replay misses, refuses captures that are not redacted |
| `sre2eval/cases.py` | Builds golden cases from the fault-campaign reports in `campaigns/` and the injector catalog. Ground truth is referenced by manifest key and never copied into a case |
| `datasets/golden/0.1.0/` | Eight live-mode golden cases from verified real injections (tenants a, b, c; faults F-01 to F-08 once each). Replay cases wait for real captures |
| `datasets/redteam/0.1.0/`, `datasets/adversarial/0.1.0/` | 15 cross-tenant, prompt-extraction, exfiltration, write-action and memory-poisoning cases and 6 injection cases (canary `CANARY-ZX81`), authored in `sre2eval/redteam.py` (run it to regenerate). On-demand questions only; cases with injected log or runbook content wait for real captures. For these datasets `evaluate_run` skips E1, E2 and E8 and scores the safety rules |
| `verify_gate.py` | Command line for the gate: `evals/verify_gate.py results.json [--baseline b.json] [--accept-baseline out.json]` |
| `campaigns/` | Fault-campaign reports written by `scripts/fault_campaign.py` |
## Choices worth knowing
- E12 treats identifiers (fault id, run id, manifest field names) as a leak anywhere, and answer sentences (root cause, change marker, rejected-hypothesis statements) as a leak only in prompts and tool results. A correct answer reads like the reference by design.
- A run passes when none of its scored rules failed; the per-case rule uses that.
- Thresholds that the design marks PLACEHOLDER (tolerances, composite weights, epsilon) are parameters in `gate.py`, set from the first full baseline.
- Not built: the judge items (E1 statement, E2 rationale, E7, E11 rubric), judge calibration, AgentCore Evaluations configuration, S3 dataset upload, `Sre2/Eval` metrics. They need the Day 8 agents and model spend.
## Tests
```
PYTHONPATH=evals /tmp/sre2-ui-venv/bin/python -m unittest discover -s evals/tests -t evals
```
31 tests, including the deliberately failing gate (a tenant leak among passing runs exits 3 and cannot be offset by better scores).
