#!/usr/bin/env python3
"""Release manifest and drift check (Day 14). Read only apart from CloudFormation drift detection (free).
For every sre2 stack it records: status, whether the deployed template text equals the local `infra/<stack>.yaml`, the parameter values that
are not secret, the image digests in use, and CloudFormation's own drift status. It also records the git commit, whether the tree is dirty,
the sha256 of every template, and the results of the last `verify.sh` run if you pass --verify-log. Exit code 1 on drift, a template that
differs from the deployed one, or a deployed image that is not a digest.
  AWS_PROFILE=agentcore .venv/bin/python scripts/release_manifest.py [--out release/manifest-<time>.json] [--no-drift]"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
ENV = os.environ.get("SRE2_ENV", "dev")
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name=os.environ.get("AWS_REGION", "us-east-1"))
cf = S.client("cloudformation")
KNOWN_TEMPLATE_DIFF = {"data": "the default of AdminPrincipalArn was replaced by a placeholder before publishing; the deployed template keeps the old default until the next real change to this stack"}


def git(*a):
    try:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


def stack_names():
    out = []
    for page in cf.get_paginator("list_stacks").paginate(StackStatusFilter=["CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"]):
        out += [s["StackName"] for s in page["StackSummaries"] if s["StackName"].startswith(f"sre2-{ENV}-")]
    return sorted(out)


def start_drift(names):
    ids = {}
    for n in names:
        ids[n] = cf.detect_stack_drift(StackName=n)["StackDriftDetectionId"]
    done = {}
    for _ in range(60):
        for n, i in ids.items():
            if n in done:
                continue
            d = cf.describe_stack_drift_detection_status(StackDriftDetectionId=i)
            if d["DetectionStatus"] != "DETECTION_IN_PROGRESS":
                done[n] = d
        if len(done) == len(ids):
            break
        time.sleep(5)
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--no-drift", action="store_true")
    ap.add_argument("--verify-log")
    a = ap.parse_args()
    acct = S.client("sts").get_caller_identity()["Account"]
    names = stack_names()
    drift = {} if a.no_drift else start_drift(names)
    stacks, problems = {}, []
    for n in names:
        short = n[len(f"sre2-{ENV}-"):]
        d = cf.describe_stacks(StackName=n)["Stacks"][0]
        local = ROOT / "infra" / f"{short}.yaml"
        entry = {"status": d["StackStatus"], "last_updated": str(d.get("LastUpdatedTime", d["CreationTime"]))}
        if local.exists():
            text = local.read_text()
            entry["local_template_sha256"] = hashlib.sha256(text.encode()).hexdigest()
            dep = cf.get_template(StackName=n, TemplateStage="Original")["TemplateBody"]
            dep = dep if isinstance(dep, str) else json.dumps(dep)
            entry["deployed_template_sha256"] = hashlib.sha256(dep.encode()).hexdigest()
            entry["template_in_sync"] = entry["local_template_sha256"] == entry["deployed_template_sha256"]
            if not entry["template_in_sync"]:
                if short in KNOWN_TEMPLATE_DIFF:       # a text-only difference that CloudFormation refuses to deploy ("No updates are to be performed")
                    entry["note"] = KNOWN_TEMPLATE_DIFF[short]
                else:
                    problems.append(f"{short}: deployed template differs from infra/{short}.yaml")
        else:
            entry["template_in_sync"] = None
        params = {}
        for p in d.get("Parameters", []):
            v = p.get("ParameterValue", "")
            params[p["ParameterKey"]] = "****" if v == "****" else v
        entry["parameters"] = params
        images = {k: v for k, v in params.items() if k.endswith("Image") and v}
        entry["images"] = images
        for k, v in images.items():
            if "@sha256:" not in v:
                problems.append(f"{short}: {k} is not pinned by digest")
        if n in drift:
            entry["drift"] = drift[n].get("StackDriftStatus")
            entry["drifted_resources"] = drift[n].get("DriftedStackResourceCount")
            if entry["drift"] not in ("IN_SYNC",):
                problems.append(f"{short}: drift status {entry['drift']} ({entry['drifted_resources']} resources)")
        stacks[short] = entry
    manifest = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "account": acct, "env": ENV, "git_commit": git("rev-parse", "HEAD"),
                "git_dirty": bool(git("status", "--porcelain")), "stacks": stacks, "problems": problems}
    if a.verify_log and Path(a.verify_log).exists():
        manifest["verify_log"] = Path(a.verify_log).read_text()[-4000:]
    out = Path(a.out or ROOT / "release" / f"manifest-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=1))
    print(f"account={acct} stacks={len(stacks)} git={str(manifest['git_commit'])[:10]} dirty={manifest['git_dirty']} -> {out}")
    for n, e in stacks.items():
        print(f"  {n:<14} {e['status']:<16} template_in_sync={e['template_in_sync']!s:<6} drift={e.get('drift', '-')}")
    for p in problems:
        print("PROBLEM", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
