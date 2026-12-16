#!/usr/bin/env python3
"""Spike S11: what can an AgentCore Runtime resolve and reach in PUBLIC mode and in VPC mode?
Deploys a stdlib-only probe as a code-zip runtime in each mode, invokes it, prints the results, deletes everything.
Resources are tagged usecase=sre-v2 spike=S11 env=spike. The VPC has no NAT gateway (no hourly cost).
Usage: python3 -u scripts/spikes/s11_runtime_network_probe.py [--keep-on-error]
"""
import io, json, subprocess, sys, tempfile, time, zipfile, secrets, os
import boto3
from botocore.exceptions import ClientError

REGION = "us-east-1"
S = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name=REGION)
ec2, iam, s3, sts = S.client("ec2"), S.client("iam"), S.client("s3"), S.client("sts")
ACCOUNT = sts.get_caller_identity()["Account"]
SUF = secrets.token_hex(3)
NAME = f"sre2_spike_s11_{SUF}"
BUCKET = f"sre2-spike-s11-{ACCOUNT}-{SUF}"
ROLE = f"sre2-spike-s11-{SUF}"
TAGS = {"usecase": "sre-v2", "spike": "S11", "env": "spike"}
made = {"runtimes": []}

PROBE = r'''
import json, socket, ssl, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

def t_dns(name):
    t = time.time()
    try:
        r = sorted({a[4][0] for a in socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)})
        return {"ok": True, "addrs": r[:3], "ms": int((time.time() - t) * 1000)}
    except Exception as e:
        return {"ok": False, "err": type(e).__name__ + ":" + str(e)[:60], "ms": int((time.time() - t) * 1000)}

def t_tcp(host, port=443):
    t = time.time()
    try:
        s = socket.create_connection((host, port), timeout=4); s.close()
        return {"ok": True, "ms": int((time.time() - t) * 1000)}
    except Exception as e:
        return {"ok": False, "err": type(e).__name__ + ":" + str(e)[:60], "ms": int((time.time() - t) * 1000)}

def t_https(url):
    t = time.time()
    try:
        b = urllib.request.urlopen(url, timeout=5).read(200).decode().strip()
        return {"ok": True, "body": b[:60], "ms": int((time.time() - t) * 1000)}
    except Exception as e:
        return {"ok": False, "err": type(e).__name__ + ":" + str(e)[:60], "ms": int((time.time() - t) * 1000)}

def run():
    try: resolv = open("/etc/resolv.conf").read()[:300]
    except Exception as e: resolv = "n/a " + str(e)
    names = ["example.com", "amazonaws.com", "bedrock-runtime.us-east-1.amazonaws.com", "sts.us-east-1.amazonaws.com",
             "s3.us-east-1.amazonaws.com", "logs.us-east-1.amazonaws.com", "random-label-s11-probe.example.org"]
    return {
        "resolv": resolv,
        "dns": {n: t_dns(n) for n in names},
        "tcp": {h: t_tcp(h) for h in ["example.com", "1.1.1.1", "bedrock-runtime.us-east-1.amazonaws.com", "sts.us-east-1.amazonaws.com"]},
        "https": {u: t_https(u) for u in ["https://checkip.amazonaws.com", "https://example.com"]},
    }

class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self._send(200, {"status": "Healthy"})
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); self.rfile.read(n)
        self._send(200, run())
    def log_message(self, *a): pass

HTTPServer(("0.0.0.0", 8080), H).serve_forever()
'''


def cli(*args, check=True):
    p = subprocess.run(["aws", *args, "--profile", "agentcore", "--region", REGION, "--output", "json"], capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(p.stderr.strip()[:600])
    return json.loads(p.stdout) if p.stdout.strip() else {}


def setup_base():
    s3.create_bucket(Bucket=BUCKET)
    s3.put_public_access_block(Bucket=BUCKET, PublicAccessBlockConfiguration={k: True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")})
    s3.put_bucket_tagging(Bucket=BUCKET, Tagging={"TagSet": [{"Key": k, "Value": v} for k, v in TAGS.items()]})
    made["bucket"] = BUCKET
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("main.py", PROBE)
    s3.put_object(Bucket=BUCKET, Key="code/probe.zip", Body=b.getvalue())
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
             "Action": "sts:AssumeRole", "Condition": {"StringEquals": {"aws:SourceAccount": ACCOUNT}}}]}
    arn = iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust), Tags=[{"Key": k, "Value": v} for k, v in TAGS.items()])["Role"]["Arn"]
    made["role"] = ROLE
    iam.put_role_policy(RoleName=ROLE, PolicyName="p", PolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion"], "Resource": f"arn:aws:s3:::{BUCKET}/*"},
        {"Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"], "Resource": "*"}]}))
    # VPC without NAT
    vpc = ec2.create_vpc(CidrBlock="10.99.0.0/24", TagSpecifications=[{"ResourceType": "vpc", "Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}])["Vpc"]["VpcId"]
    made["vpc"] = vpc
    ec2.modify_vpc_attribute(VpcId=vpc, EnableDnsSupport={"Value": True}); ec2.modify_vpc_attribute(VpcId=vpc, EnableDnsHostnames={"Value": True})
    subs = []
    for i, az in enumerate(("us-east-1a", "us-east-1b")):
        subs.append(ec2.create_subnet(VpcId=vpc, CidrBlock=f"10.99.0.{i*64}/26", AvailabilityZone=az,
                    TagSpecifications=[{"ResourceType": "subnet", "Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}])["Subnet"]["SubnetId"])
    made["subnets"] = subs
    rt = ec2.describe_route_tables(Filters=[{"Name": "vpc-id", "Values": [vpc]}, {"Name": "association.main", "Values": ["true"]}])["RouteTables"][0]["RouteTableId"]
    ep = ec2.create_vpc_endpoint(VpcId=vpc, ServiceName=f"com.amazonaws.{REGION}.s3", VpcEndpointType="Gateway", RouteTableIds=[rt],
                                 TagSpecifications=[{"ResourceType": "vpc-endpoint", "Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}])["VpcEndpoint"]["VpcEndpointId"]
    made["endpoint"] = ep
    sg = ec2.create_security_group(GroupName=f"sre2-spike-s11-{SUF}", Description="spike s11 egress 443 only", VpcId=vpc,
                                   TagSpecifications=[{"ResourceType": "security-group", "Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}])["GroupId"]
    made["sg"] = sg
    return arn, subs, sg


def create_runtime(name, role_arn, network):
    cfg = {"agentRuntimeName": name,
           "agentRuntimeArtifact": {"codeConfiguration": {"code": {"s3": {"bucket": BUCKET, "prefix": "code/probe.zip"}}, "runtime": "PYTHON_3_12", "entryPoint": ["main.py"]}},
           "roleArn": role_arn, "networkConfiguration": network, "tags": TAGS}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f: json.dump(cfg, f)
    r = cli("bedrock-agentcore-control", "create-agent-runtime", "--cli-input-json", f"file://{f.name}")
    rid = r["agentRuntimeId"]; made["runtimes"].append(rid)
    for _ in range(60):
        st = cli("bedrock-agentcore-control", "get-agent-runtime", "--agent-runtime-id", rid)
        if st["status"] in ("READY", "CREATE_FAILED", "UPDATE_FAILED"):
            return rid, st
        time.sleep(10)
    return rid, st


def invoke(arn):
    out = tempfile.mktemp(suffix=".json")
    p = subprocess.run(["aws", "bedrock-agentcore", "invoke-agent-runtime", "--agent-runtime-arn", arn, "--payload", "e30=", "--content-type", "application/json",
                        "--profile", "agentcore", "--region", REGION, out, "--cli-read-timeout", "120"], capture_output=True, text=True)
    if p.returncode: return {"invoke_error": p.stderr[:400]}
    try: return json.load(open(out))
    except Exception as e: return {"invoke_error": str(e), "raw": open(out).read()[:300]}


def show(label, res):
    print(f"\n=== {label} ===")
    if "invoke_error" in res: print(res); return
    print("resolv.conf:", res["resolv"].replace("\n", " | ")[:200])
    for sec in ("dns", "tcp", "https"):
        for k, v in res[sec].items():
            print(f"  {sec:5} {k[:48]:48} {'OK ' if v['ok'] else 'NO '} {v.get('addrs') or v.get('body') or v.get('err','')} ({v['ms']} ms)")


def cleanup():
    print("\ncleanup")
    def d(f, *a, **k):
        try: f(*a, **k)
        except Exception as e: print("note:", str(e)[:120])
    for rid in made["runtimes"]:
        try: cli("bedrock-agentcore-control", "delete-agent-runtime", "--agent-runtime-id", rid)
        except Exception as e: print("note:", str(e)[:120])
    for rid in made["runtimes"]:
        for _ in range(40):
            try: cli("bedrock-agentcore-control", "get-agent-runtime", "--agent-runtime-id", rid); time.sleep(8)
            except Exception: break
    if "bucket" in made:
        d(s3.delete_object, Bucket=BUCKET, Key="code/probe.zip"); d(s3.delete_bucket, Bucket=BUCKET)
    if "role" in made:
        d(iam.delete_role_policy, RoleName=ROLE, PolicyName="p"); d(iam.delete_role, RoleName=ROLE)
    # runtime ENIs can linger a few minutes after deletion
    if "endpoint" in made: d(ec2.delete_vpc_endpoints, VpcEndpointIds=[made["endpoint"]])
    if "sg" in made:
        for _ in range(30):
            try: ec2.delete_security_group(GroupId=made["sg"]); break
            except ClientError as e:
                if "DependencyViolation" in str(e): time.sleep(20); continue
                print("note:", str(e)[:100]); break
    for s in made.get("subnets", []): d(ec2.delete_subnet, SubnetId=s)
    if "vpc" in made: d(ec2.delete_vpc, VpcId=made["vpc"])


if __name__ == "__main__":
    try:
        role_arn, subs, sg = setup_base()
        time.sleep(12)
        rid, st = create_runtime(NAME + "_pub", role_arn, {"networkMode": "PUBLIC"})
        print("public runtime status:", st["status"], st.get("failureReason", ""))
        if st["status"] == "READY": show("PUBLIC mode", invoke(st["agentRuntimeArn"]))
        rid, st = create_runtime(NAME + "_vpc", role_arn, {"networkMode": "VPC", "networkModeConfig": {"securityGroups": [sg], "subnets": subs}})
        print("vpc runtime status:", st["status"], st.get("failureReason", ""))
        if st["status"] == "READY": show("VPC mode (no NAT, S3 gateway endpoint only)", invoke(st["agentRuntimeArn"]))
    except Exception as e:
        import traceback; traceback.print_exc()
    finally:
        cleanup()
