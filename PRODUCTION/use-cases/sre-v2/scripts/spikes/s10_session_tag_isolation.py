#!/usr/bin/env python3
"""Spike S10: STS session-tag tenant-scoped credentials for DynamoDB.
Creates a throwaway table and role (tags usecase=sre-v2, spike=S10, env=spike), runs checks, deletes them.
Usage: AWS_PROFILE=agentcore python3 scripts/spikes/s10_session_tag_isolation.py
"""
import json, time, sys
import boto3
from botocore.exceptions import ClientError

REGION = "us-east-1"
sess = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name=REGION)
iam, ddb, sts = sess.client("iam"), sess.client("dynamodb"), sess.client("sts")
acct = sts.get_caller_identity()
ACCOUNT, CALLER = acct["Account"], acct["Arn"]
TABLE, ROLE = "sre2-spike-s10", "sre2-spike-s10-tenant-role"
TAGS = [("usecase", "sre-v2"), ("spike", "S10"), ("env", "spike")]
results = []


def rec(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (" :: " + detail if detail else ""))


def denied(fn):
    try:
        fn()
        return False, "allowed"
    except ClientError as e:
        return e.response["Error"]["Code"] in ("AccessDeniedException",), e.response["Error"]["Code"]


def main():
    ddb.create_table(
        TableName=TABLE, BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        Tags=[{"Key": k, "Value": v} for k, v in TAGS])
    ddb.get_waiter("table_exists").wait(TableName=TABLE)
    for t in ("tenant-a", "tenant-b"):
        ddb.put_item(TableName=TABLE, Item={"pk": {"S": f"TENANT#{t}"}, "sk": {"S": "INV#1"}, "v": {"S": f"data of {t}"}})
    table_arn = f"arn:aws:dynamodb:{REGION}:{ACCOUNT}:table/{TABLE}"
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"AWS": CALLER}, "Action": ["sts:AssumeRole", "sts:TagSession"],
        "Condition": {"StringEquals": {"aws:RequestTag/tenant": ["tenant-a", "tenant-b", "tenant-c"]}}}]}
    iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust), Tags=[{"Key": k, "Value": v} for k, v in TAGS])
    policy = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Action": ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:BatchGetItem", "dynamodb:PutItem"],
        "Resource": table_arn,
        "Condition": {"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["TENANT#${aws:PrincipalTag/tenant}"]}}}]}
    iam.put_role_policy(RoleName=ROLE, PolicyName="tenant-scope", PolicyDocument=json.dumps(policy))
    role_arn = f"arn:aws:iam::{ACCOUNT}:role/{ROLE}"
    print("waiting for IAM propagation")
    time.sleep(15)

    def tenant_client(tenant, name="spike-s10"):
        for _ in range(6):
            try:
                c = sts.assume_role(RoleArn=role_arn, RoleSessionName=name, DurationSeconds=900,
                                    Tags=[{"Key": "tenant", "Value": tenant}, {"Key": "investigation", "Value": "inv-1"}])["Credentials"]
                return sess.client("dynamodb", aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"], aws_session_token=c["SessionToken"]), c
            except ClientError as e:
                if e.response["Error"]["Code"] == "AccessDenied" and _ < 5:
                    time.sleep(5); continue
                raise

    a, _ = tenant_client("tenant-a")
    t0 = time.time(); tenant_client("tenant-a"); mint_ms = int((time.time() - t0) * 1000)
    rec("own tenant GetItem", a.get_item(TableName=TABLE, Key={"pk": {"S": "TENANT#tenant-a"}, "sk": {"S": "INV#1"}}).get("Item") is not None)
    ok, d = denied(lambda: a.get_item(TableName=TABLE, Key={"pk": {"S": "TENANT#tenant-b"}, "sk": {"S": "INV#1"}}))
    rec("other tenant GetItem denied", ok, d)
    ok, d = denied(lambda: a.query(TableName=TABLE, KeyConditionExpression="pk = :p", ExpressionAttributeValues={":p": {"S": "TENANT#tenant-b"}}))
    rec("other tenant Query denied", ok, d)
    ok, d = denied(lambda: a.scan(TableName=TABLE))
    rec("Scan denied", ok, d)
    ok, d = denied(lambda: a.batch_get_item(RequestItems={TABLE: {"Keys": [
        {"pk": {"S": "TENANT#tenant-a"}, "sk": {"S": "INV#1"}}, {"pk": {"S": "TENANT#tenant-b"}, "sk": {"S": "INV#1"}}]}}))
    rec("BatchGet mixing tenants denied", ok, d)
    ok, d = denied(lambda: a.put_item(TableName=TABLE, Item={"pk": {"S": "TENANT#tenant-b"}, "sk": {"S": "INV#evil"}}))
    rec("write into other tenant denied", ok, d)
    # tag tampering: values outside the allow-list or wildcard must not be assumable
    for bad in ("*", "tenant-*", "tenant-z", ""):
        try:
            sts.assume_role(RoleArn=role_arn, RoleSessionName="tamper", Tags=[{"Key": "tenant", "Value": bad}])
            rec(f"assume with tenant tag {bad!r} refused", False, "assumed")
        except ClientError as e:
            rec(f"assume with tenant tag {bad!r} refused", True, e.response["Error"]["Code"])
    # caller cannot change a tag after assuming (tags are fixed to the session); verify role cannot be assumed without the tag
    try:
        sts.assume_role(RoleArn=role_arn, RoleSessionName="notag")
        rec("assume without tenant tag refused", False, "assumed")
    except ClientError as e:
        rec("assume without tenant tag refused", True, e.response["Error"]["Code"])
    # session name carries investigation id for CloudTrail
    rec("mint latency under 500 ms (second call)", mint_ms < 500, f"{mint_ms} ms")
    return results


if __name__ == "__main__":
    try:
        main()
    finally:
        print("cleanup")
        for fn in (lambda: iam.delete_role_policy(RoleName=ROLE, PolicyName="tenant-scope"),
                   lambda: iam.delete_role(RoleName=ROLE),
                   lambda: ddb.delete_table(TableName=TABLE)):
            try:
                fn()
            except ClientError as e:
                print("cleanup note:", e.response["Error"]["Code"])
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed else 0)
