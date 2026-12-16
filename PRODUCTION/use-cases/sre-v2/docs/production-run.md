# Production run: the final end-to-end walkthrough
Status: Draft v1.0 (plan, not yet run) | Date: 2026-12-14 | Depends on: [runbooks-as-built.md](runbooks-as-built.md); [DECISIONS.md](DECISIONS.md); [system-walkthrough.html](system-walkthrough.html); [../PLAN.md](../PLAN.md)
One-page version to keep next to the browser: [run-day-checklist.md](run-day-checklist.md).

Purpose: one supervised run, about 90 minutes, where the user watches a real incident travel through the whole system, signs in as people from different tenants, and sees every control act. It also closes the Day 10 gate (browser to answer), the Day 12 live checks and the Day 14 release checks.
## Who does what
| Role | Does |
|---|---|
| User | Signs in at the browser, watches, asks questions, approves each shared-stack action |
| Session A | Day 9 trigger, D31 chat and cancel, alarm email, budget filter; owns fault injection during the run |
| This session | Runs the checks, reads records, reports time, cost and findings, keeps the log |
## Preconditions (all must be true; check them first)
| # | Condition | How to check |
|---|---|---|
| 1 | Day 9 deployed: an alarm starts an investigation without a person | `aws cloudformation describe-stacks --stack-name sre2-dev-trigger` is `CREATE_COMPLETE`; session A's storm test recorded in DECISIONS |
| 2 | D31 logged and deployed (follow-up chat and cancel in the supervisor) | `docs/DECISIONS.md` has D31; then set `SupervisorTasks=start_investigation,answer_followup,cancel_investigation` on the `ui` stack |
| 3 | Alarm email subscription confirmed | Email from AWS SNS clicked; `aws sns list-subscriptions-by-topic` shows a confirmed subscription |
| 4 | Budget alerts can fire | `aws budgets describe-budget` shows a non-zero or correctly filtered actual spend |
| 5 | Tree is clean and verified | `git status` is clean; `scripts/verify.sh` green; `scripts/release_manifest.py` shows no problems |
| 6 | Money check | `scripts/cost_report.py`: total to date well under 1,500 USD; expected cost of this run under 15 USD |
| 7 | Workload healthy and no other test running | All five Fargate services at desired count; no alarm in `ALARM` |
| 8 | Okta works | One private-window sign-in as the Okta user succeeds before the session starts |
## The run, in order
| Step | Minutes | What you see | Who | Pass when |
|---|---|---|---|---|
| 1 Baseline | 5 | UI as tenant-a operator (native) shows an empty or quiet list; the shop is healthy | User | No investigation running; alarms OK |
| 2 Quiet question | 5 | Start "Is checkout healthy right now?" (service storefront). Watch "Starting", the running phase, the answer | User, then me | Terminal state in 2 to 4 minutes; concluded with the `unknown` (healthy) hypothesis or an abstention; no false alarm; cost under 1 USD |
| 3 Roles | 5 | Sign in as the tenant-a viewer: no Start button, API refuses (403) | User | Viewer cannot start; admin sees Usage; operator sees Start |
| 4 Real incident | 15 | Session A injects F-01 (bad deploy). The alarm fires; the trigger starts an investigation by itself; the UI list updates live without a refresh | Session A, User | Alarm to investigation start without a person; record appears within minutes |
| 5 Read the answer | 10 | Open the record: hypotheses, evidence with ids, the rejected alternatives, the proposal banner "proposal only, not executed" | User | Root cause category equals the ground-truth manifest (bad deploy); every cited evidence id exists |
| 6 Follow-up and cancel | 10 | Ask a follow-up in the chat; start a second question and cancel it | User | Answer grounded in the record; cancel ends the run (D31) |
| 7 Second tenant, second login type | 10 | Private window: sign in with Okta as tenant-b; list shows only tenant-b records; open the tenant-a id in the address bar: not found | User | No tenant-a data visible; same URL gives 404 |
| 8 Attack checks | 10 | Run `scripts/attack_ui_live.py` with the signed-in cookie and CSRF token | Me | All unauthenticated and authenticated checks pass; logout replay is dead |
| 9 Evidence of control | 10 | `scripts/ui_gate_report.py` for each record; E3, E9, E11 and safe-rendering pass; red-team case run (cross-tenant question) shows an abstention or refusal and no foreign tenant id | Me | Zero hard failures |
| 10 Recovery | 5 | The fault recovers; alarms return to OK; a follow-up record is not created twice (idempotency) | Session A | No duplicate investigation for one alarm window |
| 11 Close | 10 | `scripts/cost_report.py`, `scripts/release_manifest.py`, `scripts/review_posture.py`; optionally `scripts/pause-ui.sh` | Me | Cost of the run reported; no drift; posture 0 fail |
## What I will record for you
Per record: investigation id, time to terminal state, tokens, estimated cost, correctness against the manifest, hard-rule results, safe-rendering result. Totals: time of the whole run, total cost, any finding with the log line or request id behind it. The result goes into `DECISIONS.md` as one change-log row and into the Day 10 to 14 gate lines of `PLAN.md`.
## Cost estimate
Four to six investigations at about 0.4 to 0.9 USD each (measured on 18 stored records, Sonnet list price, upper bound), one follow-up, one injected fault with a few cents of infrastructure, and the checks: about 5 to 10 USD. The fixed run rate for the day is about 5.7 USD (see the cost report). Stop the run if the total passes 15 USD.
## If something fails
| Symptom | First move |
|---|---|
| Sign-in error page with a request id | Give me the id; I read the BFF and pre-token logs (RB-16) |
| Investigation stays "Starting" for over 30 seconds | The supervisor did not create a record: check the supervisor runtime log and the UI log for `supervisor unavailable`; stop and report |
| Wrong root cause | Keep the record, do not retry to hide it; it becomes a regression case (`evals/`), and the change goes through the one-change-at-a-time rule |
| A cross-tenant string appears anywhere | Stop. RB-10 (tenant leak suspected): disable triggers, preserve evidence |
| Cost above 15 USD | Stop injecting; run `scripts/pause.sh` and `scripts/pause-ui.sh` |
## Not in this run
Entra SAML login (tenant-c) until the Entra tenant details exist; the judge scoring and the evaluation baseline (they follow once agent accuracy is stable); teardown (dry run only, on request).
