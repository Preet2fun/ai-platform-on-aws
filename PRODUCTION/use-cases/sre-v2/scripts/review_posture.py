#!/usr/bin/env python3
"""Read-only security and hygiene review of the SRE v2 environment (Day 13: Access Analyzer review, Config-style checks, tag audit).
Makes only Describe, Get and List calls plus accessanalyzer:ValidatePolicy (no cost beyond API calls). Prints PASS, WARN or FAIL per
check and writes the full result to a JSON file. Exit code 1 when any FAIL.
  AWS_PROFILE=agentcore /tmp/sre2-ui-venv/bin/python scripts/review_posture.py [--out evals/posture.json]"""
import argparse
import json
import os
import sys

import boto3
from botocore.exceptions import ClientError

ENV = os.environ.get("SRE2_ENV", "dev")
REGION = os.environ.get("AWS_REGION", "us-east-1")
PREFIX = f"sre2-{ENV}"
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name=REGION)
out = []


def rec(status, area, name, detail=""):
    out.append({"status": status, "area": area, "check": name, "detail": detail})
    print(f"{status:<5} {area:<14} {name}" + (f"  [{detail}]" if detail and status != "PASS" else ""))


def paged(client, op, key, **kw):
    for page in client.get_paginator(op).paginate(**kw):
        yield from page.get(key, [])


def stacks():
    cf = S.client("cloudformation")
    names = [x["StackName"] for x in paged(cf, "list_stacks", "StackSummaries", StackStatusFilter=["CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"]) if x["StackName"].startswith(PREFIX + "-")]
    for n in sorted(names):
        d = cf.describe_stacks(StackName=n)["Stacks"][0]
        tags = {t["Key"]: t["Value"] for t in d.get("Tags", [])}
        ok = tags.get("usecase") == "sre-v2" and tags.get("env") == ENV
        rec("PASS" if ok else "FAIL", "tags", f"stack {n} carries usecase and env tags", str(tags))
        if d.get("EnableTerminationProtection") is False:
            pass
    return names


def iam():
    iam = S.client("iam")
    aa = S.client("accessanalyzer")
    boundary = f"policy/{PREFIX}-permission-boundary"
    roles = [r for r in paged(iam, "list_roles", "Roles") if r["RoleName"].startswith(PREFIX + "-")]
    no_boundary, findings = [], []
    for r in roles:
        full = iam.get_role(RoleName=r["RoleName"])["Role"]
        pb = (full.get("PermissionsBoundary") or {}).get("PermissionsBoundaryArn", "")
        if not pb.endswith(boundary):
            no_boundary.append(r["RoleName"])
        for pn in iam.list_role_policies(RoleName=r["RoleName"])["PolicyNames"]:
            doc = iam.get_role_policy(RoleName=r["RoleName"], PolicyName=pn)["PolicyDocument"]
            try:
                res = aa.validate_policy(policyDocument=json.dumps(doc), policyType="IDENTITY_POLICY")
            except ClientError as exc:
                rec("WARN", "iam", "Access Analyzer validate-policy unavailable", exc.response["Error"]["Code"])
                return
            for f in res.get("findings", []):
                if f["findingType"] in ("ERROR", "SECURITY_WARNING"):
                    findings.append(f"{r['RoleName']}/{pn}: {f['findingType']} {f['issueCode']}")
            for st in doc.get("Statement", []):
                acts = st.get("Action", [])
                acts = [acts] if isinstance(acts, str) else acts
                if st.get("Effect") == "Allow" and any(a in ("*", "iam:*", "sts:*", "kms:*") or a.endswith(":*") and a.split(":")[0] in ("iam", "organizations", "account") for a in acts):
                    findings.append(f"{r['RoleName']}/{pn}: broad action {acts}")
    rec("PASS" if not no_boundary else "FAIL", "iam", f"all {len(roles)} sre2 roles carry the permission boundary", ", ".join(no_boundary))
    rec("PASS" if not findings else "WARN", "iam", f"Access Analyzer policy validation on inline policies ({len(roles)} roles)", "; ".join(findings[:8]) + (f" (+{len(findings) - 8} more)" if len(findings) > 8 else ""))
    try:
        an = aa.list_analyzers()["analyzers"]
        if not an:
            rec("WARN", "iam", "no Access Analyzer analyzer in the region (external-access and unused-access findings not collected)")
        else:
            active = []
            for a in an:
                active += [f for f in paged(aa, "list_findings_v2", "findings", analyzerArn=a["arn"], filter={"status": {"eq": ["ACTIVE"]}})]
            mine = [f for f in active if PREFIX in f.get("resource", "")]
            rec("PASS" if not mine else "WARN", "iam", f"Access Analyzer active findings on sre2 resources ({len(active)} account-wide, {len(mine)} ours)", "; ".join(f["resource"].split(":")[-1] + " " + f["findingType"] for f in mine[:6]))
    except ClientError as exc:
        rec("WARN", "iam", "could not list analyzers", exc.response["Error"]["Code"])


def s3():
    c = S.client("s3")
    for b in [b["Name"] for b in c.list_buckets()["Buckets"] if b["Name"].startswith(PREFIX + "-")]:
        try:
            pab = c.get_public_access_block(Bucket=b)["PublicAccessBlockConfiguration"]
            ok = all(pab.values())
        except ClientError:
            ok = False
        rec("PASS" if ok else "FAIL", "s3", f"{b} blocks public access")
        try:
            enc = c.get_bucket_encryption(Bucket=b)["ServerSideEncryptionConfiguration"]["Rules"][0]["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"]
        except ClientError:
            enc = None
        rec("PASS" if enc else "FAIL", "s3", f"{b} default encryption", str(enc))
        try:
            pol = json.loads(c.get_bucket_policy(Bucket=b)["Policy"])
            tls = any(s.get("Effect") == "Deny" and "aws:SecureTransport" in json.dumps(s.get("Condition", {})) for s in pol["Statement"])
        except ClientError:
            tls = False
        rec("PASS" if tls else "WARN", "s3", f"{b} denies non-TLS access")


def ddb():
    c = S.client("dynamodb")
    for t in [t for t in paged(c, "list_tables", "TableNames") if t.startswith(PREFIX + "-")]:
        d = c.describe_table(TableName=t)["Table"]
        rec("PASS" if d.get("DeletionProtectionEnabled") else "WARN", "dynamodb", f"{t} deletion protection")
        sse = d.get("SSEDescription", {})
        rec("PASS" if sse.get("SSEType") == "KMS" else "WARN", "dynamodb", f"{t} encrypted with a customer key", str(sse.get("SSEType")))
        pitr = c.describe_continuous_backups(TableName=t)["ContinuousBackupsDescription"]["PointInTimeRecoveryDescription"]["PointInTimeRecoveryStatus"]
        if pitr != "ENABLED":
            rec("WARN", "dynamodb", f"{t} point-in-time recovery off (accepted in dev for cost, RB-02)")


def kms():
    c = S.client("kms")
    for a in [a for a in paged(c, "list_aliases", "Aliases") if a["AliasName"].startswith(f"alias/{PREFIX}-")]:
        on = c.get_key_rotation_status(KeyId=a["TargetKeyId"])["KeyRotationEnabled"]
        rec("PASS" if on else "FAIL", "kms", f"{a['AliasName']} rotation enabled")


def network():
    ec2 = S.client("ec2")
    open_in = []
    for sg in paged(ec2, "describe_security_groups", "SecurityGroups", Filters=[{"Name": "tag:usecase", "Values": ["sre-v2"]}]):
        for p in sg.get("IpPermissions", []):
            if any(r.get("CidrIp") == "0.0.0.0/0" for r in p.get("IpRanges", [])) or p.get("Ipv6Ranges"):
                open_in.append(f"{sg['GroupId']} {sg['GroupName']} port {p.get('FromPort')}")
    rec("PASS" if not open_in else "FAIL", "network", "no tagged security group admits the internet", "; ".join(open_in))
    elb = S.client("elbv2")
    for lb in elb.describe_load_balancers()["LoadBalancers"]:
        if lb["LoadBalancerName"].startswith(PREFIX + "-"):
            rec("PASS" if lb["Scheme"] == "internal" else "FAIL", "network", f"load balancer {lb['LoadBalancerName']} is internal", lb["Scheme"])


def ecr():
    c = S.client("ecr")
    for r in [r for r in paged(c, "describe_repositories", "repositories") if r["repositoryName"].startswith(PREFIX + "-")]:
        ok = r["imageScanningConfiguration"]["scanOnPush"] and r["imageTagMutability"] == "IMMUTABLE"
        rec("PASS" if ok else "FAIL", "ecr", f"{r['repositoryName']} scan on push and immutable tags")


def logs():
    c = S.client("logs")
    bad = []
    for g in paged(c, "describe_log_groups", "logGroups", logGroupNamePrefix=f"/sre2/{ENV}"):
        if "retentionInDays" not in g:
            bad.append(g["logGroupName"] + " (no retention)")
    for g in paged(c, "describe_log_groups", "logGroups", logGroupNamePrefix="/aws/lambda/" + PREFIX):
        if "retentionInDays" not in g:
            bad.append(g["logGroupName"] + " (no retention)")
    rec("PASS" if not bad else "FAIL", "logs", "every sre2 log group has a retention period", "; ".join(bad[:5]))


def account():
    ct = S.client("cloudtrail")
    trails = ct.describe_trails()["trailList"]
    ok = [t for t in trails if t.get("LogFileValidationEnabled")]
    rec("PASS" if ok else "WARN", "audit", "a CloudTrail trail with log file validation exists", f"{len(trails)} trails")
    cfg = S.client("config")
    rec_status = cfg.describe_configuration_recorder_status()["ConfigurationRecordersStatus"]
    if not rec_status or not rec_status[0].get("recording"):
        rec("WARN", "config", "AWS Config recorder is not running; Config rules are not evaluated (design item for Day 13, adds a per-item cost)")
    else:
        rules = cfg.describe_config_rules()["ConfigRules"]
        comp = cfg.describe_compliance_by_config_rule()["ComplianceByConfigRules"]
        bad = [c["ConfigRuleName"] for c in comp if c["Compliance"]["ComplianceType"] == "NON_COMPLIANT"]
        rec("PASS" if not bad else "FAIL", "config", f"{len(rules)} Config rules compliant", ", ".join(bad))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evals/posture.json")
    a = ap.parse_args()
    ident = S.client("sts").get_caller_identity()
    print(f"account={ident['Account']} region={REGION} env={ENV} (read only)")
    for fn in (stacks, iam, s3, ddb, kms, network, ecr, logs, account):
        try:
            fn()
        except ClientError as exc:
            rec("WARN", fn.__name__, "check could not run", exc.response["Error"]["Code"])
    json.dump(out, open(a.out, "w"), indent=1)
    counts = {k: sum(1 for r in out if r["status"] == k) for k in ("PASS", "WARN", "FAIL")}
    print(counts)
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
