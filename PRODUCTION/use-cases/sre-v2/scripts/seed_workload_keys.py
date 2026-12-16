#!/usr/bin/env python3
"""Create the per-tenant API keys for the demo storefront in Secrets Manager (once).
The keys are what the load generator (and a tenant's own clients) present in X-Tenant-Key.
Never prints the keys. Re-running leaves an existing secret unchanged unless --rotate is given.
Usage: python3 scripts/seed_workload_keys.py [--env dev] [--rotate]
"""
import argparse, json, secrets
import boto3

ap = argparse.ArgumentParser(); ap.add_argument("--env", default="dev"); ap.add_argument("--rotate", action="store_true"); a = ap.parse_args()
sm = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1").client("secretsmanager")
name = f"sre2/{a.env}/workload-tenant-keys"
value = json.dumps({t: secrets.token_urlsafe(32) for t in ("tenant-a", "tenant-b", "tenant-c")})
try:
    sm.describe_secret(SecretId=name)
    if a.rotate:
        sm.put_secret_value(SecretId=name, SecretString=value)
        print("rotated", name)
    else:
        print("exists", name)
except sm.exceptions.ResourceNotFoundException:
    sm.create_secret(Name=name, Description="SRE v2 demo storefront per-tenant API keys", KmsKeyId=f"alias/sre2-{a.env}-secrets",
                     SecretString=value, Tags=[{"Key": "usecase", "Value": "sre-v2"}, {"Key": "env", "Value": a.env}])
    print("created", name)
