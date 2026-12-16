# contracts/: JSON Schemas and validated examples
Status: Draft v1.0 (as built) | Date: 2026-12-16 | Depends on: [../design-and-architecture/contracts.md](../design-and-architecture/contracts.md)
The schemas every boundary follows: tool requests and responses, agent-to-agent envelopes, investigation records, ground-truth manifests, replay captures and evaluation cases. The design and the rules for each file are in [contracts.md](../design-and-architecture/contracts.md).
| File | Contents |
|---|---|
| `common.schema.json` | Ids, windows, pages, source vocabulary, tool error, usage |
| `tool-contract.schema.json` | The seven tools' requests and responses and the interceptor's `tool_invocation` |
| `a2a-envelope.schema.json` | `a2a_request`, `a2a_response`, `a2a_error`, `a2a_abstention` |
| `investigation.schema.json` | Hypothesis, evidence, conclusion, proposal, investigation record |
| `ground-truth-manifest.schema.json`, `replay-capture.schema.json`, `eval-case.schema.json` | Evaluation data |
| `examples/` | Valid instances and `invalid/` ones that must be rejected, listed in `examples/manifest.json` |
## Validate
```
.venv/bin/python contracts/validate_examples.py
```
Part of `scripts/verify.sh`. The UI, the evaluators and the agents load these schemas in their tests, so a change here must keep those suites green.
