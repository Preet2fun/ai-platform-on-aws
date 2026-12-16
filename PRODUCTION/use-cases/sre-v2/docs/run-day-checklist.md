# Run-day checklist
Status: Draft v1.0 | Date: 2026-12-16 | Depends on: [production-run.md](production-run.md); [runbooks-as-built.md](runbooks-as-built.md)
Keep this next to the browser. Tick as you go. The long version with reasons is [production-run.md](production-run.md). Commands run from the `sre-v2` folder with `AWS_PROFILE=agentcore`; Python scripts use `/tmp/sre2-ui-venv/bin/python` (`scripts/verify.sh` recreates it).
## Before (state on 2026-12-16)
- [x] Day 9 trigger live, D31 chat and cancel live, UI features on
- [ ] Alarm email: click the AWS confirmation link (subscription shows PendingConfirmation)
- [ ] Budget filter fixed (session A)
- [ ] Working tree committed, then `scripts/verify.sh` green and `python scripts/release_manifest.py` shows no problems
- [ ] `python scripts/cost_report.py`: total far below 1,500 USD
- [ ] All five Fargate services running, no alarm in ALARM
- [ ] Private-window Okta sign-in works
## Who signs in as whom
| Window | User | Where the password is |
|---|---|---|
| 1 | `ui-operator@tenant-a.sre2.example` (native, tenant-a operator) | Secrets Manager `sre2/dev/ui-test-users` |
| 2 (private) | `ui-viewer@tenant-a.sre2.example` (viewer) | same secret |
| 3 (private) | `ui-admin@tenant-a.sre2.example` (tenant-admin, sees Usage) | same secret |
| 4 (private) | `pratik.patel@motadata.com` through Okta (tenant-b, tenant-admin) | Okta, passkey |
Front door: `https://dhun11wzmiz4s.cloudfront.net` (click Continue, then the form or Okta).
## During
1. [ ] Window 1: list is quiet. Start "Is checkout healthy right now?", service storefront. Note the clock.
2. [ ] "Starting", then running, then a terminal state in 2 to 4 minutes. Expect a healthy answer or an abstention, not a false alarm.
3. [ ] Window 2: no Start button. (API check: starting returns 403.)
4. [ ] Window 3: Usage button shows today's spend.
5. [ ] Session A injects F-01. Watch the alarm fire and an investigation appear in window 1 without clicking anything.
6. [ ] Open the record: hypotheses, evidence ids, rejected alternatives, banner "Proposal only, not executed, requires human approval". The root cause should be a bad deploy of storefront.
7. [ ] On the finished record ask a follow-up in the chat. On a new running question press Cancel.
8. [ ] Window 4: only tenant-b records. Paste a tenant-a investigation id after `#/i/`: "Not found".
9. [ ] Copy the `__Host-sre2_session` cookie (developer tools, Application, Cookies) and `csrf_token` from `/api/session`, then:
   `python scripts/attack_ui_live.py --session-cookie <value> --csrf <token> --role operator`
10. [ ] For each investigation: `python scripts/ui_gate_report.py --tenant tenant-a --trigger any --minutes 90` (add `--session-cookie <value>` to check the live UI too). Zero hard failures.
## After
- [ ] Fault recovered and alarms back to OK
- [ ] `python scripts/cost_report.py`, `python scripts/release_manifest.py`, `python scripts/review_posture.py`
- [ ] Optional: `scripts/pause-ui.sh`, `scripts/pause.sh`
## Stop the run if
- a tenant id or an investigation of another tenant shows up anywhere (RB-10), or
- the total cost of the run passes 15 USD, or
- an investigation stays "Starting" for more than 30 seconds.
