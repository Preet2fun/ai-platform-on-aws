#!/usr/bin/env python3
"""Spikes S1 and S5: tenant_id claim from the pre-token Lambda (V3) for
  - native users (V2/V3 path), refresh, fail-closed on no tenant (S1)
  - an OIDC-federated user (a second throwaway pool acts as the IdP) (S1)
  - machine-to-machine client credentials (S5)
Creates throwaway resources tagged usecase=sre-v2 spike=S1S5 env=spike and deletes them at the end.
SAML is not testable without a SAML IdP; it is covered when the Entra tenant exists (recorded as a gap).
Usage: python3 scripts/spikes/s1_s5_cognito_claims.py
"""
import base64, hashlib, io, json, re, secrets, sys, time, zipfile
from html import unescape
from urllib.parse import urlparse, parse_qs, urljoin

import boto3, requests
from botocore.exceptions import ClientError

REGION = "us-east-1"
S = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name=REGION)
cip, lam, iam, sts = S.client("cognito-idp"), S.client("lambda"), S.client("iam"), S.client("sts")
ACCOUNT = sts.get_caller_identity()["Account"]
SUF = secrets.token_hex(3)
NAME = f"sre2-spike-s1s5-{SUF}"
TAGS = {"usecase": "sre-v2", "spike": "S1S5", "env": "spike"}
results, made = [], {}

LAMBDA_CODE = '''
import json, os
CLIENT_MAP = json.loads(os.environ.get("CLIENT_MAP", "{}"))
IDP_MAP = json.loads(os.environ.get("IDP_MAP", "{}"))
def handler(event, context):
    src = event["triggerSource"]
    cid = event["callerContext"]["clientId"]
    req = event["request"]
    tenant = None; role = "viewer"
    if src == "TokenGeneration_ClientCredentials":
        tenant = CLIENT_MAP.get(cid); role = "trigger"
    else:
        attrs = req.get("userAttributes", {})
        if attrs.get("identities"):
            prov = json.loads(attrs["identities"])[0]["providerName"]
            tenant = IDP_MAP.get(prov)
        else:
            for g in req.get("groupConfiguration", {}).get("groupsToOverride", []):
                if g.startswith("tenant-") and g.count("-") >= 2:
                    tenant = g.rsplit("-", 1)[0]; role = g.rsplit("-", 1)[1]
    if not tenant:
        raise Exception("no tenant")  # fail closed
    claims = {"tenant_id": tenant, "role": role}
    event["response"] = {"claimsAndScopeOverrideDetails": {
        "accessTokenGeneration": {"claimsToAddOrOverride": claims},
        "idTokenGeneration": {"claimsToAddOrOverride": claims}}}
    return event
'''


def rec(name, ok, detail=""):
    results.append((name, ok, detail)); print(("PASS " if ok else "FAIL ") + name + (" :: " + detail if detail else ""))


def claims(tok):
    p = tok.split(".")[1]; p += "=" * (-len(p) % 4)
    return json.loads(base64.urlsafe_b64decode(p))


def zipcode():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("index.py", LAMBDA_CODE)
    return b.getvalue()


def setup():
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
    role = iam.create_role(RoleName=NAME, AssumeRolePolicyDocument=json.dumps(trust), Tags=[{"Key": k, "Value": v} for k, v in TAGS.items()])["Role"]["Arn"]
    made["role"] = NAME
    iam.attach_role_policy(RoleName=NAME, PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole")
    time.sleep(12)
    fn = lam.create_function(FunctionName=NAME, Runtime="python3.12", Role=role, Handler="index.handler", Code={"ZipFile": zipcode()},
                             Timeout=5, Architectures=["arm64"], Tags=TAGS)["FunctionArn"]
    made["fn"] = NAME
    # pool A (service) and pool B (acts as external OIDC IdP)
    A = cip.create_user_pool(PoolName=NAME + "-A", UserPoolTier="ESSENTIALS", UserPoolTags=TAGS,
                             AdminCreateUserConfig={"AllowAdminCreateUserOnly": True})["UserPool"]["Id"]
    made["A"] = A
    B = cip.create_user_pool(PoolName=NAME + "-B", UserPoolTags=TAGS, AutoVerifiedAttributes=["email"],
                             AdminCreateUserConfig={"AllowAdminCreateUserOnly": True})["UserPool"]["Id"]
    made["B"] = B
    lam.add_permission(FunctionName=NAME, StatementId="cognito", Action="lambda:InvokeFunction", Principal="cognito-idp.amazonaws.com",
                       SourceArn=f"arn:aws:cognito-idp:{REGION}:{ACCOUNT}:userpool/{A}")
    cip.update_user_pool(UserPoolId=A, UserPoolTier="ESSENTIALS", UserPoolTags=TAGS,
                         AdminCreateUserConfig={"AllowAdminCreateUserOnly": True},
                         LambdaConfig={"PreTokenGenerationConfig": {"LambdaVersion": "V3_0", "LambdaArn": fn}})
    dA, dB = f"{NAME}-a", f"{NAME}-b"
    cip.create_user_pool_domain(Domain=dA, UserPoolId=A, ManagedLoginVersion=1)
    cip.create_user_pool_domain(Domain=dB, UserPoolId=B, ManagedLoginVersion=1)
    made["dA"], made["dB"] = dA, dB
    cip.create_resource_server(UserPoolId=A, Identifier="sre-api", Name="sre-api",
                               Scopes=[{"ScopeName": "investigate:start", "ScopeDescription": "start"}, {"ScopeName": "investigate:read", "ScopeDescription": "read"}])
    clients = {}
    for t in ("tenant-a", "tenant-b", "tenant-c"):
        c = cip.create_user_pool_client(UserPoolId=A, ClientName=f"machine-{t}", GenerateSecret=True, AllowedOAuthFlowsUserPoolClient=True,
                                        AllowedOAuthFlows=["client_credentials"], AllowedOAuthScopes=["sre-api/investigate:start"])["UserPoolClient"]
        clients[t] = (c["ClientId"], c["ClientSecret"])
    # pool B: IdP client + user
    cb = cip.create_user_pool_client(UserPoolId=B, ClientName="idp-client", GenerateSecret=True, AllowedOAuthFlowsUserPoolClient=True,
                                     AllowedOAuthFlows=["code"], AllowedOAuthScopes=["openid", "email", "profile"],
                                     CallbackURLs=[f"https://{dA}.auth.{REGION}.amazoncognito.com/oauth2/idpresponse"],
                                     SupportedIdentityProviders=["COGNITO"])["UserPoolClient"]
    pw = "Sp1ke-" + secrets.token_urlsafe(12)
    cip.admin_create_user(UserPoolId=B, Username="bob@example.com", MessageAction="SUPPRESS",
                          UserAttributes=[{"Name": "email", "Value": "bob@example.com"}, {"Name": "email_verified", "Value": "true"}])
    cip.admin_set_user_password(UserPoolId=B, Username="bob@example.com", Password=pw, Permanent=True)
    issuer = f"https://cognito-idp.{REGION}.amazonaws.com/{B}"
    cip.create_identity_provider(UserPoolId=A, ProviderName="SpikeOidc", ProviderType="OIDC",
                                 ProviderDetails={"client_id": cb["ClientId"], "client_secret": cb["ClientSecret"], "attributes_request_method": "GET",
                                                  "oidc_issuer": issuer, "authorize_scopes": "openid email profile"},
                                 AttributeMapping={"email": "email", "username": "sub"})
    app = cip.create_user_pool_client(UserPoolId=A, ClientName="app-ui", GenerateSecret=False, AllowedOAuthFlowsUserPoolClient=True,
                                      AllowedOAuthFlows=["code"], AllowedOAuthScopes=["openid", "email"], CallbackURLs=["https://localhost/cb"],
                                      SupportedIdentityProviders=["SpikeOidc", "COGNITO"],
                                      ExplicitAuthFlows=["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"])["UserPoolClient"]
    lam.update_function_configuration(FunctionName=NAME, Environment={"Variables": {
        "CLIENT_MAP": json.dumps({v[0]: k for k, v in clients.items()}), "IDP_MAP": json.dumps({"SpikeOidc": "tenant-b"})}})
    time.sleep(8)
    return dict(A=A, B=B, dA=dA, dB=dB, clients=clients, app=app["ClientId"], bob=("bob@example.com", pw))


def m2m_token(ctx, tenant, scope="sre-api/investigate:start"):
    cid, sec = ctx["clients"][tenant]
    r = requests.post(f"https://{ctx['dA']}.auth.{REGION}.amazoncognito.com/oauth2/token", auth=(cid, sec),
                      data={"grant_type": "client_credentials", "scope": scope}, timeout=20)
    return r


def run(ctx):
    A, app = ctx["A"], ctx["app"]
    # S5: machine tokens
    for t in ("tenant-a", "tenant-b", "tenant-c"):
        r = m2m_token(ctx, t)
        if r.ok:
            c = claims(r.json()["access_token"])
            rec(f"S5 m2m claim for {t}", c.get("tenant_id") == t and c.get("role") == "trigger", f"tenant_id={c.get('tenant_id')} scope={c.get('scope')} exp_in={r.json().get('expires_in')}")
        else:
            rec(f"S5 m2m claim for {t}", False, r.text[:200])
    r = m2m_token(ctx, "tenant-a", scope="sre-api/investigate:read")
    rec("S5 m2m refuses a scope the client was not granted", not r.ok, r.text[:80])
    # S1 native users
    pw = "Sp1ke-" + secrets.token_urlsafe(12)
    for u, grp in (("alice", "tenant-a-operator"), ("carl", None)):
        cip.admin_create_user(UserPoolId=A, Username=u, MessageAction="SUPPRESS")
        cip.admin_set_user_password(UserPoolId=A, Username=u, Password=pw, Permanent=True)
        if grp:
            try: cip.create_group(UserPoolId=A, GroupName=grp)
            except ClientError: pass
            cip.admin_add_user_to_group(UserPoolId=A, Username=u, GroupName=grp)
    auth = cip.admin_initiate_auth(UserPoolId=A, ClientId=app, AuthFlow="ADMIN_USER_PASSWORD_AUTH", AuthParameters={"USERNAME": "alice", "PASSWORD": pw})["AuthenticationResult"]
    c = claims(auth["AccessToken"]); ci = claims(auth["IdToken"])
    rec("S1 native user access token has tenant_id and role", c.get("tenant_id") == "tenant-a" and c.get("role") == "operator", f"{c.get('tenant_id')} {c.get('role')}")
    rec("S1 native user id token has tenant_id", ci.get("tenant_id") == "tenant-a")
    ref = cip.initiate_auth(ClientId=app, AuthFlow="REFRESH_TOKEN_AUTH", AuthParameters={"REFRESH_TOKEN": auth["RefreshToken"]})["AuthenticationResult"]
    rec("S1 claim survives refresh", claims(ref["AccessToken"]).get("tenant_id") == "tenant-a")
    try:
        cip.admin_initiate_auth(UserPoolId=A, ClientId=app, AuthFlow="ADMIN_USER_PASSWORD_AUTH", AuthParameters={"USERNAME": "carl", "PASSWORD": pw})
        rec("S1 user with no tenant gets no token (fail closed)", False, "token issued")
    except ClientError as e:
        rec("S1 user with no tenant gets no token (fail closed)", True, e.response["Error"]["Code"])
    # S1 federated OIDC
    verifier = secrets.token_urlsafe(48)
    chal = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    s = requests.Session()
    url = (f"https://{ctx['dA']}.auth.{REGION}.amazoncognito.com/oauth2/authorize?client_id={app}&response_type=code&scope=openid+email"
           f"&redirect_uri=https%3A%2F%2Flocalhost%2Fcb&identity_provider=SpikeOidc&code_challenge={chal}&code_challenge_method=S256")
    r = s.get(url, timeout=20)
    m = re.search(r'<form[^>]*name="cognitoSignInForm"[^>]*action="([^"]+)"', r.text) or re.search(r'<form[^>]*action="([^"]+)"[^>]*>', r.text)
    if not m:
        rec("S1 federated OIDC login page reachable", False, f"{r.status_code} {r.url[:80]}"); return
    action = urljoin(r.url, unescape(m.group(1)))
    csrf = re.search(r'name="_csrf"\s+value="([^"]+)"', r.text)
    data = {"_csrf": csrf.group(1) if csrf else "", "username": ctx["bob"][0], "password": ctx["bob"][1]}
    r2 = s.post(action, data=data, allow_redirects=False, timeout=20)
    code = None
    for _ in range(8):
        loc = r2.headers.get("Location", "")
        if loc.startswith("https://localhost/cb"):
            code = parse_qs(urlparse(loc).query).get("code", [None])[0]; break
        if not loc: break
        r2 = s.get(urljoin(r2.url, loc), allow_redirects=False, timeout=20)
    if not code:
        rec("S1 federated OIDC login completes", False, f"{r2.status_code} {r2.headers.get('Location','')[:100]}"); return
    t = requests.post(f"https://{ctx['dA']}.auth.{REGION}.amazoncognito.com/oauth2/token",
                      data={"grant_type": "authorization_code", "client_id": app, "code": code, "redirect_uri": "https://localhost/cb", "code_verifier": verifier}, timeout=20)
    if not t.ok:
        rec("S1 federated OIDC token exchange", False, t.text[:200]); return
    ca, ck = claims(t.json()["access_token"]), claims(t.json()["id_token"])
    rec("S1 federated OIDC access token has tenant_id from IdP mapping", ca.get("tenant_id") == "tenant-b", f"{ca.get('tenant_id')} username={ca.get('username')}")
    rec("S1 federated OIDC id token has tenant_id", ck.get("tenant_id") == "tenant-b")
    rf = requests.post(f"https://{ctx['dA']}.auth.{REGION}.amazoncognito.com/oauth2/token",
                       data={"grant_type": "refresh_token", "client_id": app, "refresh_token": t.json()["refresh_token"]}, timeout=20)
    rec("S1 federated claim survives refresh", rf.ok and claims(rf.json()["access_token"]).get("tenant_id") == "tenant-b", rf.text[:100] if not rf.ok else "")


def cleanup():
    print("cleanup")
    def d(f, *a, **k):
        try: f(*a, **k)
        except Exception as e: print("note:", str(e)[:100])
    for key, pool in (("dA", "A"), ("dB", "B")):
        if key in made: d(cip.delete_user_pool_domain, Domain=made[key], UserPoolId=made[pool])
    for p in ("A", "B"):
        if p in made: d(cip.delete_user_pool, UserPoolId=made[p])
    if "fn" in made: d(lam.delete_function, FunctionName=NAME)
    if "role" in made:
        d(iam.detach_role_policy, RoleName=NAME, PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole")
        d(iam.delete_role, RoleName=NAME)
    d(S.client("logs").delete_log_group, logGroupName=f"/aws/lambda/{NAME}")


if __name__ == "__main__":
    try:
        run(setup())
    except Exception as e:
        import traceback; traceback.print_exc(); rec("spike aborted", False, str(e)[:200])
    finally:
        cleanup()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed"); sys.exit(1 if failed else 0)
