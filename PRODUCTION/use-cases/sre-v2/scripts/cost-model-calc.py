#!/usr/bin/env python3
"""Reproducible arithmetic for docs/04-cost-model.md.

Unit prices below were read from the AWS Price List API / AWS pricing pages on 2026-11-27
(see section 2 of the cost model). Every quantity (hours, tokens, GB, counts) is an ASSUMPTION
stated in the doc. Change the ASSUMPTIONS block and re-run to refresh the tables:

    python3 docs/cost-model-calc.py
"""
from __future__ import annotations

H = 730  # hours per month used by AWS pricing examples

# ---------------- VERIFIED unit prices (USD), us-east-1 ----------------
P = dict(
    nat_hr=0.045, nat_gb=0.045, ipv4_hr=0.005,
    alb_hr=0.0225, lcu_hr=0.008,
    fg_arm_vcpu_hr=0.03238, fg_arm_gb_hr=0.00356,
    ecr_gb_mo=0.10, s3_gb_mo=0.023,
    ddb_wru_m=0.625, ddb_rru_m=0.125, ddb_gb_mo=0.25,
    lambda_req_m=0.20, lambda_gbs_arm=0.0000133334,
    eb_custom_m=1.00,
    cw_log_ingest_gb=0.50, cw_log_store_gb_mo=0.03, cw_insights_scan_gb=0.005,
    cw_dataprot_gb=0.12, cw_metric_mo=0.30, cw_alarm_mo=0.10, cw_composite_mo=0.50,
    cw_gmd_per_1k=0.01, appsig_gb=0.35, xray_trace=0.000005, xray_free=100_000,
    kms_key_mo=1.0, kms_req_10k=0.03, secret_mo=0.40, secret_api_10k=0.05,
    r53_zone_mo=0.50, r53_query_m=0.40,
    cognito_fed_mau=0.015, cognito_m2m_token=0.00225,
    ac_vcpu_hr=0.1276, ac_gb_hr=0.0169,
    ac_mem_stm_ingest_gb=1.00, ac_mem_stm_retr_gb=0.20, ac_mem_stm_store_gb_mo=0.10,
    ac_mem_ltm_store_1k=0.75, ac_mem_ltm_retr_1k=0.50,
    ac_gw_invocation=0.000005, ac_policy_auth=0.000025,
    ac_eval_in_m=2.40, ac_eval_out_m=12.00, ac_eval_custom_1k=1.50,
    gr_content_1k=0.15, gr_topic_1k=0.15, gr_sensitive_1k=0.10,
)
# per 1M tokens, global inference profile unless noted
MODEL = {
    "sonnet45_global": (3.00, 15.00), "sonnet45_geo": (3.30, 16.50),
    "haiku45_global": (1.00, 5.00), "haiku45_geo": (1.10, 5.50),
    "opus45_global": (5.00, 25.00), "nova2pro_global": (1.25, 10.00),
}


def tok(model, tin, tout):
    pi, po = MODEL[model]
    return tin / 1e6 * pi + tout / 1e6 * po


# ---------------- (a) always-on baseline, full month ----------------
def baseline(active_hours=H):
    """Return (pausable, fixed) dicts. Pausable items are billed per hour only while up."""
    task = lambda v, g: v * P["fg_arm_vcpu_hr"] + g * P["fg_arm_gb_hr"]
    fargate_hr = 3 * task(0.5, 1.0) + 2 * task(0.25, 0.5)  # 3 instrumented svc, BFF, load gen
    pausable = {
        "NAT gateway hours": P["nat_hr"] * active_hours,
        "Public IPv4 (2 ALB + 1 NAT)": 3 * P["ipv4_hr"] * active_hours,
        "ALB hours": P["alb_hr"] * active_hours,
        "ALB LCU (assume 1 LCU avg)": 1 * P["lcu_hr"] * active_hours,
        "Fargate ARM64 (5 tasks)": fargate_hr * active_hours,
    }
    logs_gb = 10.0
    fixed = {
        "CloudWatch logs ingest (10 GB)": logs_gb * P["cw_log_ingest_gb"],
        "CloudWatch logs storage (10 GB)": logs_gb * P["cw_log_store_gb_mo"],
        "Logs data protection (10 GB)": logs_gb * P["cw_dataprot_gb"],
        "Custom metrics (60)": 60 * P["cw_metric_mo"],
        "Alarms (35 std + 3 composite)": 35 * P["cw_alarm_mo"] + 3 * P["cw_composite_mo"],
        "Application Signals ingest (5 GB, assumed)": 5 * P["appsig_gb"],
        "X-Ray traces stored (400k, 100k free)": (400_000 - P["xray_free"]) * P["xray_trace"],
        "KMS (3 keys + 100k requests)": 3 * P["kms_key_mo"] + 10 * P["kms_req_10k"],
        "Secrets Manager (6 secrets)": 6 * P["secret_mo"],
        "Route 53 zone": P["r53_zone_mo"],
        "ECR (3 GB)": 3 * P["ecr_gb_mo"],
        "S3 (5 GB)": 5 * P["s3_gb_mo"],
        "DynamoDB (on-demand, small)": 1.0,
        "Lambda + EventBridge + SQS (small)": 1.0,
        "Cognito M2M tokens (1,000)": 1000 * P["cognito_m2m_token"],
    }
    return pausable, fixed


# ---------------- (b) variable cost per investigation ----------------
SCEN = {
    # name: dict(hyp, rounds, tel_calls_per_hyp, chg_calls, tool_outputs)
    "low": dict(hyp=2, rounds=1, tel_calls=3, chg_calls=2),
    "typical": dict(hyp=3, rounds=2, tel_calls=5, chg_calls=4),
    "high": dict(hyp=5, rounds=3, tel_calls=8, chg_calls=6),
}


def investigation(s, sonnet="sonnet45_global", small="haiku45_global", judge="opus45_global"):
    h, r, tc, cc = s["hyp"], s["rounds"], s["tel_calls"], s["chg_calls"]
    # Sonnet-class steps (tokens per call are ASSUMPTIONS)
    sup = (2, 4_000, 600)
    inv_gen = (1, 6_000, 1_500)
    inv_eval = (r, 12_000, 1_500)
    inv_conc = (1, 14_000, 1_500)
    tel = (h * tc, 8_000, 400)
    chg = (cc, 6_000, 400)
    prop = (1, 10_000, 1_500)
    steps = [sup, inv_gen, inv_eval, inv_conc, tel, chg, prop]
    s_in = sum(n * i for n, i, o in steps)
    s_out = sum(n * o for n, i, o in steps)
    tool_calls = h * (tc - 1) + (cc - 1)  # last call of each loop is the final answer
    # Small model summarises each tool output: 3k in, 300 out
    m_in, m_out = tool_calls * 3_000, tool_calls * 300
    c_sonnet = tok(sonnet, s_in, s_out)
    c_small = tok(small, m_in, m_out)
    units = tool_calls * 3 + 8  # 3 text units per tool output (3,000 chars), 8 for in/out
    c_guard = units / 1000 * (P["gr_content_1k"] + P["gr_topic_1k"] + P["gr_sensitive_1k"])
    wall = 120 + 60 * r + 20 * h  # seconds, assumption
    sessions_s = wall * 5
    c_runtime = (0.12 * sessions_s) / 3600 * P["ac_vcpu_hr"] + (0.75 * sessions_s) / 3600 * P["ac_gb_hr"]
    c_gw = tool_calls * (P["ac_gw_invocation"] + P["ac_policy_auth"])
    events = 30
    c_mem = (events * 12 / 1e6) * P["ac_mem_stm_ingest_gb"] + 5 * P["ac_mem_ltm_retr_1k"] / 1000  # 5 long-term retrievals
    c_online_eval = 3 * (30_000 / 1e6 * P["ac_eval_in_m"] + 300 / 1e6 * P["ac_eval_out_m"])
    c_judge = tok(judge, 30_000, 1_500)
    base = c_sonnet + c_small + c_guard + c_runtime + c_gw + c_mem
    return dict(s_in=s_in, s_out=s_out, tool_calls=tool_calls, sonnet=c_sonnet, small=c_small,
                guard=c_guard, runtime=c_runtime, gw_policy=c_gw, memory=c_mem,
                agents_total=base, online_eval=c_online_eval, judge=c_judge,
                with_eval=base + c_online_eval + c_judge)


if __name__ == "__main__":
    print("== (a) baseline, 730 h ==")
    pa, fx = baseline()
    for k, v in {**pa, **fx}.items():
        print(f"  {k:48s} {v:9.2f}")
    print(f"  pausable subtotal {sum(pa.values()):.2f}   fixed subtotal {sum(fx.values()):.2f}   total {sum(pa.values())+sum(fx.values()):.2f}")
    for hrs in (160, 200, 300, 730):
        p2, _ = baseline(hrs)
        print(f"  up {hrs:3d} h/mo -> pausable {sum(p2.values()):7.2f}  total {sum(p2.values())+sum(fx.values()):7.2f}")
    print("\n== (b) per investigation (USD) ==")
    for n, s in SCEN.items():
        r = investigation(s)
        print(f"  {n:8s} sonnetIn={r['s_in']:>8,} out={r['s_out']:>7,} toolcalls={r['tool_calls']:>2} "
              f"sonnet={r['sonnet']:.3f} small={r['small']:.3f} guard={r['guard']:.3f} runtime={r['runtime']:.4f} "
              f"gw+policy={r['gw_policy']:.4f} mem={r['memory']:.4f} | agents={r['agents_total']:.3f} "
              f"+onlineEval={r['online_eval']:.3f} +judge(opus)={r['judge']:.3f} => {r['with_eval']:.3f}")
    r = investigation(SCEN["typical"], sonnet="sonnet45_geo", small="haiku45_geo")
    print(f"  typical with geo (us.) profiles: agents={r['agents_total']:.3f}")
    r = investigation(SCEN["typical"], judge="nova2pro_global")
    print(f"  typical with Nova 2 Pro judge: judge={r['judge']:.3f} total={r['with_eval']:.3f}")
    print("\n== per-investigation hard cap check ==")
    print(f"  cap 500k in + 50k out Sonnet global = {tok('sonnet45_global', 500_000, 50_000):.2f}")
    print("\n== (c) evaluation campaign ==")
    t = investigation(SCEN["typical"])
    for name, n, per in (("replay smoke 10 cases", 10, t["agents_total"] + t["judge"]),
                         ("replay full 50 cases", 50, t["agents_total"] + t["judge"]),
                         ("replay full 50, Haiku telemetry (est.)", 50, t["agents_total"] * 0.6 + t["judge"])):
        print(f"  {name:40s} {n*per:8.2f}")
    live_wait_h = 0.25  # 15 min of pausable baseline per live case
    pa_hr = sum(pausable for pausable in pa.values()) / H
    live_per = t["with_eval"] + pa_hr * live_wait_h
    print(f"  live case = investigation {t['with_eval']:.2f} + baseline during wait {pa_hr*live_wait_h:.2f} = {live_per:.2f}; 40 cases = {40*live_per:.2f}")
    print("\n== (d)/(e) duty-cycle budget view, 4 months ==")
    months = 4
    for hrs in (160, 300, 730):
        pa2, fx2 = baseline(hrs)
        infra = months * (sum(pa2.values()) + sum(fx2.values()))
        print(f"  up {hrs:3d} h/mo x {months} mo: infra {infra:8.2f}")
