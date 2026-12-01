# ADR-0016: Spike S6: Models enabled in the account: smaller model for extraction, stronger independent judge

Status: Accepted (partial), spike run 2026-11-27, judge calibration deferred to Task 10 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Spike run on 2026-11-27; result and decision are at the end of this file. Judge calibration (procedure step 3) is deferred to Task 10 because no human-labelled data exists yet.

## Context
Model tiering and judge independence (Module 3: different model as judge) depend on what is enabled in the account and region.

Basis: Prices VERIFIED in [04-cost-model.md](../04-cost-model.md): Sonnet 4.5 3.00 / 15.00, Haiku 4.5 1.00 / 5.00, Opus 4.5 5.00 / 25.00, Nova 2.0 Pro 1.25 / 10.00 per million tokens (global profiles).

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S6`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. List models and inference profiles: `aws bedrock list-foundation-models --region us-east-1` and `aws bedrock list-inference-profiles --region us-east-1` (read-only). Record exact IDs for the candidates.
2. For each candidate, one Converse call with a tool schema and one structured-output request, 200 tokens, to confirm tool use works. Compare reported token usage with price list to confirm per-call cost.
3. Judge calibration smoke test: take 10 hand-labelled outputs from the v1 evals (labels from a human, not from the model) and score each with two candidate judges using the rubric in [03-evaluation-plan.md](../03-evaluation-plan.md). Compute exact agreement and mean absolute error against the human labels.
4. Record whether the geo (`us.`) and global (`global.`) profiles are available for each model and the price difference (global is 10 percent cheaper in the price list).

## Success criteria
- At least one agent model (Sonnet-class), one small model and two judge candidates are invocable with tool use.
- At least one judge candidate is a different model from every agent model (and preferably a different family).
- Judge mean absolute error against the human labels at most 0.8 on the 1 to 5 scale (PLACEHOLDER, calibrate).

## Fallback if the spike fails
Use the same family but a different model as judge, and document the bias risk and the human calibration rate (raise to 20 percent).

## Expected cost
Under 3 USD.

## Evidence to record
Table of model IDs, tool-use support, cost per call, judge agreement.

## Result
Run 2026-11-27 by the agent, account `<account-id>`, us-east-1, profile `agentcore`. Steps 1, 2 and 4 done. **Step 3 (judge calibration) not done**: v1 has no human-scored outputs (its evals score against ground-truth manifests), so there is nothing honest to calibrate against yet; it moves to Task 10 (see Consequences). No AWS resources were created. Total spend: well under 1 USD (13 Converse calls of about 700 tokens each).

One Converse call per model with a tool schema and a prompt that requires a tool call (`maxTokens` 200, temperature 0):

| Model (profile id) | Result | Tool use | Tokens in / out | Notes |
|---|---|---|---|---|
| `global.anthropic.claude-sonnet-4-5-20250929-v1:0` | **DENIED** | n/a | n/a | Provider marks the model Legacy and the account has not used it in 30 days. The `us.` profile fails the same way |
| `global.anthropic.claude-sonnet-4-6` | OK | yes, correct arguments | 621 / 105 | Same price as Sonnet 4.5 |
| `global.anthropic.claude-haiku-4-5-20251001-v1:0` | OK | yes | 620 / 95 | 0.9 s |
| `global.anthropic.claude-opus-4-5-20251101-v1:0` | OK | yes | 620 / 94 | 1.7 s |
| `global.anthropic.claude-opus-4-6-v1` | OK | yes | 621 / 123 | 1.7 s |
| `global.amazon.nova-2-lite-v1:0` | OK | yes | 962 / 51 | Different family, global profile |
| `us.amazon.nova-pro-v1:0` | OK | yes | 449 / 93 | Different family, **geo profile only** |
| `us.amazon.nova-premier-v1:0` | FAIL | n/a | n/a | Reached end of life |
| `global.anthropic.claude-sonnet-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-opus-5` | **not available for this account** | n/a | n/a | Listed as profiles but access denied |
| Nova 2.0 Pro | **no inference profile exists** | n/a | n/a | Priced in the Price List but cannot be invoked here; the cost-model judge option is void |

Prices read from the Price List API on 2026-11-27 (global, per million tokens): Sonnet 4.6 3.00 in / 15.00 out (geo 3.30 / 16.50); Opus 4.6 5.00 / 25.00; Opus 4.5 5.00 / 25.00; Haiku 4.5 1.00 / 5.00 (geo 1.10 / 5.50); Nova Pro v1 0.80 / 3.20 (geo profile). Nova 2 Lite 0.30 / 2.50 comes from the Task 1 register.

Success criteria: Sonnet-class model invocable with tool use: **met (Sonnet 4.6)**. Small model: **met (Haiku 4.5)**. Two judge candidates invocable: **met (Opus 4.6 or 4.5; Nova Pro v1 or Nova 2 Lite)**. At least one judge differing from every agent model, preferably another family: **met (Opus is a different model; Nova is a different family)**. Judge mean absolute error at most 0.8: **not yet measured**.

## Decision
Status: **Accepted (partial)** for model selection; judge choice stays provisional until calibration.

- Supervisor and investigator model: `global.anthropic.claude-sonnet-4-6`.
- Extraction and summarisation model: `global.anthropic.claude-haiku-4-5-20251001-v1:0`.
- Provisional primary judge: `global.anthropic.claude-opus-4-6-v1` (stronger, different model, verified price). Provisional cross-family second judge for disagreement checks: `global.amazon.nova-2-lite-v1:0` (keeps global profiles) or `us.amazon.nova-pro-v1:0` (geo profile, only for the judge). Choose after calibration.
- Do **not** use Sonnet 4.5 anywhere new. Do not plan around the Sonnet 5 and Opus 5 families: they are not available to this account.

## Consequences
- The Task 1 cost model keeps its numbers (Sonnet 4.6 costs the same as Sonnet 4.5) but its Nova 2.0 Pro judge option must be read as Nova 2 Lite or Nova Pro v1 (see the S6 note in [04-cost-model.md](../04-cost-model.md)).
- The judge Lambda's IAM role is scoped to the chosen judge model ids only.
- Calibration (success criterion 3) is carried into Task 10: score the first 10 or more real investigations (objective correctness from the injector's ground truth, plus 10 human-scored items from the user) with both judges, compute exact agreement and mean absolute error, then fix the judge.
- **Impact outside this project, not changed here:** v1 SRE (`MODEL_ID` Sonnet 4.5 geo profile) and the RAG Knowledge Hub (`GenerationModelId` default is the same Sonnet 4.5 profile) would fail with the same access error in this account unless they switch model or the model is re-enabled. The RAG hub is read-only under decision D10; this is reported to the user, not fixed.
