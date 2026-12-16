#!/usr/bin/env python3
"""Write the tenant registry rows (admin script; no agent role can write this table).
Usage: python3 scripts/seed_tenants.py [--env dev]
Reads machine client ids from the identity stack outputs. Re-running updates the rows.
Okta and Entra group maps are placeholders until the real group names are supplied (identity-and-access.md 2.2).
"""
import argparse, time
import boto3

ap = argparse.ArgumentParser(); ap.add_argument("--env", default="dev"); args = ap.parse_args()
s = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
out = {o["OutputKey"]: o["OutputValue"] for o in s.client("cloudformation").describe_stacks(StackName=f"sre2-{args.env}-identity")["Stacks"][0]["Outputs"]}
t = s.resource("dynamodb").Table(f"sre2-{args.env}-tenants")
now = int(time.time())
rows = [
    {"tenant_id": "tenant-a", "display_name": "Tenant A (Cognito native)", "idp_name": "COGNITO", "idp_type": "native", "status": "active",
     "services": ["storefront", "inventory", "worker"], "alarm_prefix": "sre2-dev-tenant-a-", "daily_budget_usd": 30, "max_concurrent": 2,
     "machine_client_id": out["MachineClientAId"], "machine_role": "trigger",
     "agent_clients": {out["AgentClientTelemetryAId"]: "telemetry", out["AgentClientChangeAId"]: "change"},
     "group_map": {"tenant-a-viewer": "viewer", "tenant-a-operator": "operator", "tenant-a-admin": "tenant-admin"}},
    {"tenant_id": "tenant-b", "display_name": "Tenant B (Okta OIDC)", "idp_name": "Okta", "idp_type": "oidc", "status": "active",
     "services": ["storefront", "inventory", "worker"], "alarm_prefix": "sre2-dev-tenant-b-", "daily_budget_usd": 30, "max_concurrent": 2,
     "machine_client_id": out["MachineClientBId"], "machine_role": "trigger",
     "agent_clients": {out["AgentClientTelemetryBId"]: "telemetry", out["AgentClientChangeBId"]: "change"},
     "group_map": {"sre-viewers": "viewer", "sre-operators": "operator", "sre-admins": "tenant-admin"}},
    {"tenant_id": "tenant-c", "display_name": "Tenant C (Entra SAML)", "idp_name": "Entra", "idp_type": "saml", "status": "active",
     "services": ["storefront", "inventory", "worker"], "alarm_prefix": "sre2-dev-tenant-c-", "daily_budget_usd": 30, "max_concurrent": 2,
     "machine_client_id": out["MachineClientCId"], "machine_role": "trigger",
     "agent_clients": {out["AgentClientTelemetryCId"]: "telemetry", out["AgentClientChangeCId"]: "change"}, "group_map": {}},
    {"tenant_id": "eval", "display_name": "Evaluation pseudo-tenant", "idp_name": "none", "idp_type": "none", "status": "active",
     "services": [], "alarm_prefix": "none", "daily_budget_usd": 20, "max_concurrent": 2,
     "machine_client_id": out["EvalClientId"], "machine_role": "eval", "group_map": {}},
]
for r in rows:
    r["created_at"] = now
    t.put_item(Item=r)
    print("seeded", r["tenant_id"], r["idp_name"], r["status"])
