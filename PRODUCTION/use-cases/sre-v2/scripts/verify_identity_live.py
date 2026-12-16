#!/usr/bin/env python3
"""Live identity checks against the deployed pool (Day 2 gate). Creates temporary users and deletes them.
Checks: machine tokens per tenant, eval role, native users per role, no-group user denied, suspended tenant denied,
platform group, scope refusal. Needs the identity stack and the seeded tenants table.
Usage: python3 scripts/verify_identity_live.py [--env dev]
"""
import argparse, base64, json, secrets, sys, time
import boto3, requests
from botocore.exceptions import ClientError

ap = argparse.ArgumentParser(); ap.add_argument("--env", default="dev"); args = ap.parse_args()
s = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
cf, cip, ddb = s.client("cloudformation"), s.client("cognito-idp"), s.client("dynamodb")
out = {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=f"sre2-{args.env}-identity")["Stacks"][0]["Outputs"]}
POOL, DOM = out["UserPoolId"], out["CognitoDomain"]
results = []


def rec(name, ok, detail=""):
    results.append(ok); print(("PASS " if ok else "FAIL ") + name + (" :: " + detail if detail else ""))


def claims(tok):
    p = tok.split(".")[1]; p += "=" * (-len(p) % 4)
    return json.loads(base64.urlsafe_b64decode(p))


def m2m(client_key, scope="sre-api/investigate:start"):
    c = cip.describe_user_pool_client(UserPoolId=POOL, ClientId=out[client_key])["UserPoolClient"]
    return requests.post(f"https://{DOM}/oauth2/token", auth=(c["ClientId"], c["ClientSecret"]), data={"grant_type": "client_credentials", "scope": scope}, timeout=20)


def set_tenant_status(tenant, status):
    ddb.update_item(TableName=f"sre2-{args.env}-tenants", Key={"tenant_id": {"S": tenant}}, UpdateExpression="SET #s=:v",
                    ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":v": {"S": status}})


def user_token(username, password):
    # tests use the admin password flow on a temporary client (the real UI client does not allow it)
    return cip.admin_initiate_auth(UserPoolId=POOL, ClientId=tmp_client, AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                                   AuthParameters={"USERNAME": username, "PASSWORD": password})["AuthenticationResult"]


users, tmp_client = [], None
try:
    time.sleep(31)  # registry cache in the Lambda is 30 s
    for key, tenant, role in (("MachineClientAId", "tenant-a", "trigger"), ("MachineClientBId", "tenant-b", "trigger"),
                              ("MachineClientCId", "tenant-c", "trigger"), ("EvalClientId", "eval", "eval")):
        r = m2m(key)
        c = claims(r.json()["access_token"]) if r.ok else {}
        rec(f"machine token {tenant}", r.ok and c.get("tenant_id") == tenant and c.get("role") == role, f"{c.get('tenant_id')} {c.get('role')}" if r.ok else r.text[:100])
    rec("machine client refuses a scope it was not granted", not m2m("MachineClientAId", "sre-api/admin:tenant").ok)

    tmp_client = cip.create_user_pool_client(UserPoolId=POOL, ClientName="tmp-verify", GenerateSecret=False,
                                             ExplicitAuthFlows=["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"])["UserPoolClient"]["ClientId"]
    pw = "Vf!" + secrets.token_urlsafe(14) + "a1"
    plan = [("u-viewer", "tenant-a-viewer", ("tenant-a", "viewer")), ("u-operator", "tenant-a-operator", ("tenant-a", "operator")),
            ("u-admin", "tenant-a-admin", ("tenant-a", "tenant-admin")), ("u-platform", "platform", ("_platform", "platform-operator"))]
    for name, grp, _ in plan + [("u-nogroup", None, None)]:
        email = f"{name}@example.com"
        cip.admin_create_user(UserPoolId=POOL, Username=email, MessageAction="SUPPRESS", UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}])
        cip.admin_set_user_password(UserPoolId=POOL, Username=email, Password=pw, Permanent=True)
        users.append(email)
        if grp: cip.admin_add_user_to_group(UserPoolId=POOL, Username=email, GroupName=grp)
    for name, grp, want in plan:
        t = user_token(f"{name}@example.com", pw)
        c = claims(t["AccessToken"]); ci = claims(t["IdToken"])
        rec(f"user {name} access token", (c.get("tenant_id"), c.get("role")) == want, f"{c.get('tenant_id')} {c.get('role')}")
        rec(f"user {name} id token", (ci.get("tenant_id"), ci.get("role")) == want)
    try:
        user_token("u-nogroup@example.com", pw); rec("user without group gets no token", False, "token issued")
    except ClientError as e:
        rec("user without group gets no token", True, e.response["Error"]["Code"])
    # suspended tenant: no tokens for users or machines
    set_tenant_status("tenant-a", "suspended"); time.sleep(32)
    try:
        user_token("u-operator@example.com", pw); rec("suspended tenant: user denied", False, "token issued")
    except ClientError as e:
        rec("suspended tenant: user denied", True, e.response["Error"]["Code"])
    rec("suspended tenant: machine denied", not m2m("MachineClientAId").ok)
    set_tenant_status("tenant-a", "active"); time.sleep(32)
    rec("reactivated tenant: machine token works again", m2m("MachineClientAId").ok)
finally:
    set_tenant_status("tenant-a", "active")
    for u in users:
        try: cip.admin_delete_user(UserPoolId=POOL, Username=u)
        except Exception as e: print("note:", str(e)[:80])
    if tmp_client:
        try: cip.delete_user_pool_client(UserPoolId=POOL, ClientId=tmp_client)
        except Exception as e: print("note:", str(e)[:80])
print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
