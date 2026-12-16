#!/usr/bin/env python3
"""SRE v2 cost report from what is actually deployed. Read only (Describe and List calls, one DynamoDB scan of the investigations table,
two Cost Explorer calls at about 0.01 USD each).
Why it is built bottom-up: the account is shared with other projects and `usecase` is not an active cost-allocation tag in this linked account,
so Cost Explorer cannot filter by tag and the budget `sre2-dev-total` (filtered by that tag) reports 0.0. This script prices the resources we
can see, using the VERIFIED unit prices in scripts/cost-model-calc.py, and clearly separates:
  * always-on run-rate (hours since each resource was created, at its current size),
  * metered usage that is not visible from resource state (CloudWatch ingest, data transfer, WAF requests, Bedrock for chat): not estimated here,
  * agent investigation spend recorded in the investigations table (real usage fields).
  AWS_PROFILE=agentcore /tmp/sre2-ui-venv/bin/python scripts/cost_report.py [--out release/cost-<date>.json]"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
ENV = os.environ.get("SRE2_ENV", "dev")
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name=os.environ.get("AWS_REGION", "us-east-1"))
spec = importlib.util.spec_from_file_location("costmodel", ROOT / "scripts" / "cost-model-calc.py")
cm = importlib.util.module_from_spec(spec)
sys.argv, _argv = sys.argv[:1], sys.argv
spec.loader.exec_module(cm)
sys.argv = _argv
P = cm.P
NOW = dt.datetime.now(dt.timezone.utc)
BUDGET = 1500.0
ENDPOINT_HR = 0.01          # interface endpoint per AZ-hour: UNVERIFIED (D25)
lines = []


def hours(since):
    return max((NOW - since).total_seconds() / 3600.0, 0.0)


def add(name, kind, rate_hr, since, note=""):
    h = hours(since)
    lines.append({"item": name, "kind": kind, "usd_per_hour": round(rate_hr, 5), "hours_running": round(h, 1), "usd_to_date": round(rate_hr * h, 2), "note": note})


def inventory():
    ec2, elb, ecs = S.client("ec2"), S.client("elbv2"), S.client("ecs")
    vpc = S.client("cloudformation").describe_stacks(StackName=f"sre2-{ENV}-network")["Stacks"][0]
    vpc_id = [o["OutputValue"] for o in vpc["Outputs"] if o["OutputKey"] == "VpcId"][0]
    f = [{"Name": "vpc-id", "Values": [vpc_id]}]
    for n in ec2.describe_nat_gateways(Filter=f)["NatGateways"]:
        if n["State"] == "available":
            add(f"NAT gateway {n['NatGatewayId']}", "always-on", P["nat_hr"] + P["ipv4_hr"], n["CreateTime"], "hours only; data processing 0.045 per GB not measured")
    for e in ec2.describe_vpc_endpoints(Filters=f)["VpcEndpoints"]:
        if e["VpcEndpointType"] == "Interface" and e["State"] == "available":
            add(f"interface endpoint {e['ServiceName'].split('.', 3)[-1]}", "always-on", ENDPOINT_HR * len(e["SubnetIds"]), e["CreationTimestamp"], "rate UNVERIFIED (D25)")
    for lb in elb.describe_load_balancers()["LoadBalancers"]:
        if lb["LoadBalancerName"].startswith(f"sre2-{ENV}-"):
            add(f"ALB {lb['LoadBalancerName']}", "always-on", P["alb_hr"] + P["lcu_hr"], lb["CreatedTime"], "1 LCU assumed")
    cluster = f"sre2-{ENV}"
    arns = ecs.list_services(cluster=cluster)["serviceArns"]
    for sv in ecs.describe_services(cluster=cluster, services=arns)["services"]:
        td = ecs.describe_task_definition(taskDefinition=sv["taskDefinition"])["taskDefinition"]
        vcpu, gb = int(td["cpu"]) / 1024, int(td["memory"]) / 1024
        rate = (vcpu * P["fg_arm_vcpu_hr"] + gb * P["fg_arm_gb_hr"]) * sv["runningCount"]
        add(f"Fargate {sv['serviceName']} x{sv['runningCount']}", "pausable", rate, sv["createdAt"], "since service creation at the current count (pauses not subtracted: upper bound)")
    kms = S.client("kms")
    for a in kms.list_aliases()["Aliases"]:
        if a["AliasName"].startswith(f"alias/sre2-{ENV}-"):
            add(f"KMS key {a['AliasName']}", "always-on", P["kms_key_mo"] / 730, kms.describe_key(KeyId=a["TargetKeyId"])["KeyMetadata"]["CreationDate"])
    sm = S.client("secretsmanager")
    for s in sm.get_paginator("list_secrets").paginate():
        for x in s["SecretList"]:
            if x["Name"].startswith(f"sre2/{ENV}/"):
                add(f"secret {x['Name']}", "always-on", P["secret_mo"] / 730, x["CreatedDate"])
    cw = S.client("cloudwatch")
    n = sum(len(p["MetricAlarms"]) for p in cw.get_paginator("describe_alarms").paginate(AlarmNamePrefix=f"sre2-{ENV}-"))
    first = min((l for l in [NOW - dt.timedelta(days=11)]), default=NOW)
    add(f"{n} CloudWatch alarms", "always-on", n * P["cw_alarm_mo"] / 730, first, "created over several days; priced from 11 days ago (upper bound)")
    waf = S.client("wafv2", region_name="us-east-1")
    for w in waf.list_web_acls(Scope="CLOUDFRONT")["WebACLs"]:
        if w["Name"].startswith(f"sre2-{ENV}-"):
            d = waf.get_web_acl(Name=w["Name"], Scope="CLOUDFRONT", Id=w["Id"])["WebACL"]
            add(f"WAF web ACL {w['Name']} ({len(d['Rules'])} rules)", "always-on", (5.0 + len(d["Rules"]) * 1.0) / 730, NOW - dt.timedelta(days=10), "5 per ACL plus 1 per rule per month, UNVERIFIED; request charges 0.60 per million not measured")


def investigations():
    t = S.resource("dynamodb").Table(f"sre2-{ENV}-investigations")
    items, kw = [], {}
    while True:
        r = t.scan(**kw)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    cost = sum(float(((i.get("record") or {}).get("usage") or i.get("usage") or {}).get("cost_usd_estimate", 0) or 0) for i in items)
    return {"records": len(items), "cost_usd_estimate_sum": round(cost, 2)}


def account_context():
    ce = S.client("ce", region_name="us-east-1")
    end = NOW.date().isoformat()
    start = (NOW.date() - dt.timedelta(days=12)).isoformat()
    flt = {"Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit", "Refund"]}}}
    daily = ce.get_cost_and_usage(TimePeriod={"Start": start, "End": end}, Granularity="DAILY", Metrics=["UnblendedCost"], Filter=flt)["ResultsByTime"]
    gross = sum(float(d["Total"]["UnblendedCost"]["Amount"]) for d in daily)
    net = ce.get_cost_and_usage(TimePeriod={"Start": start, "End": end}, Granularity="MONTHLY", Metrics=["UnblendedCost"])["ResultsByTime"]
    net_amt = sum(float(d["Total"]["UnblendedCost"]["Amount"]) for d in net)
    b = S.client("budgets").describe_budget(AccountId=S.client("sts").get_caller_identity()["Account"], BudgetName=f"sre2-{ENV}-total")["Budget"]
    return {"window": f"{start} to {end}", "account_gross_usd": round(gross, 2), "account_net_after_credits_usd": round(net_amt, 4),
            "budget_sre2_total_actual_spend_usd": b["CalculatedSpend"]["ActualSpend"]["Amount"], "budget_cost_filter": b.get("CostFilters")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    inventory()
    inv = investigations()
    ctx = account_context()
    always = [l for l in lines if l["kind"] == "always-on"]
    pause = [l for l in lines if l["kind"] == "pausable"]
    rate_all = sum(l["usd_per_hour"] for l in lines)
    to_date = sum(l["usd_to_date"] for l in lines)
    report = {"generated_at": NOW.isoformat(), "budget_usd": BUDGET, "items": lines,
              "run_rate_usd_per_hour": round(rate_all, 4), "run_rate_usd_per_day": round(rate_all * 24, 2), "run_rate_usd_per_month": round(rate_all * 730, 2),
              "always_on_usd_per_day": round(sum(l["usd_per_hour"] for l in always) * 24, 2), "pausable_usd_per_day": round(sum(l["usd_per_hour"] for l in pause) * 24, 2),
              "resource_usd_to_date_estimate": round(to_date, 2), "investigations": inv, "account_context": ctx,
              "estimated_total_to_date_usd": round(to_date + inv["cost_usd_estimate_sum"], 2),
              "share_of_budget_pct": round(100 * (to_date + inv["cost_usd_estimate_sum"]) / BUDGET, 1),
              "not_estimated": ["CloudWatch log ingest and storage", "NAT and CloudFront data transfer", "WAF and CloudFront requests", "Bedrock tokens outside recorded investigations (chat, test calls, evaluation)", "Lambda, DynamoDB on-demand, AgentCore runtime and Gateway usage", "Cognito monthly active users"]}
    out = Path(a.out or ROOT / "release" / f"cost-{NOW.strftime('%Y%m%d')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=str))
    print(f"{'item':<58}{'USD/h':>9}{'hours':>9}{'USD':>9}")
    for l in sorted(lines, key=lambda x: -x["usd_to_date"])[:14]:
        print(f"{l['item'][:57]:<58}{l['usd_per_hour']:>9.4f}{l['hours_running']:>9.0f}{l['usd_to_date']:>9.2f}")
    print(f"... {len(lines)} items\nrun rate: {report['run_rate_usd_per_day']} USD/day ({report['always_on_usd_per_day']} always-on, {report['pausable_usd_per_day']} pausable), {report['run_rate_usd_per_month']} per month")
    print(f"resources to date (estimate): {report['resource_usd_to_date_estimate']} USD; investigations recorded: {inv['records']} records, {inv['cost_usd_estimate_sum']} USD")
    print(f"ESTIMATED TOTAL TO DATE (excluding the not-estimated list): {report['estimated_total_to_date_usd']} USD = {report['share_of_budget_pct']} percent of {BUDGET}")
    print(f"account context: {json.dumps(ctx)}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
