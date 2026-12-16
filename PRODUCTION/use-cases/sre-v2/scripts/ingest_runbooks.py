#!/usr/bin/env python3
"""Ingest runbooks into the data bucket (data-and-retrieval.md section 3).
  python3 scripts/ingest_runbooks.py [--env dev] [--src workload/runbooks]
- validates front matter (id, version, title, services, tags, tenant_scope, owner, reviewed_at, updated_at)
- flags reviews older than 90 days
- chunks by "## " section
- screens every chunk with the pinned guardrail; a chunk the guardrail blocks stops the ingestion
- uploads sources to runbooks/<scope>/<id>.md and the index to runbooks/index.json with a digest
"""
import argparse, hashlib, json, os, re, sys
from datetime import date, datetime, timezone
import boto3

ap = argparse.ArgumentParser(); ap.add_argument("--env", default="dev"); ap.add_argument("--src", default=os.path.join(os.path.dirname(__file__), "..", "workload", "runbooks")); a = ap.parse_args()
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
acct = S.client("sts").get_caller_identity()["Account"]
bucket = f"sre2-{a.env}-{acct}-data"
cf = {o["OutputKey"]: o["OutputValue"] for o in S.client("cloudformation").describe_stacks(StackName=f"sre2-{a.env}-guardrails")["Stacks"][0]["Outputs"]}
br, s3 = S.client("bedrock-runtime"), S.client("s3")
REQ = ("runbook_id", "version", "title", "services", "tags", "tenant_scope", "owner", "reviewed_at", "updated_at")
sections, problems = [], []
for fn in sorted(os.listdir(a.src)):
    if not fn.endswith(".md"):
        continue
    raw = open(os.path.join(a.src, fn)).read()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        problems.append(f"{fn}: missing front matter"); continue
    meta = dict(l.split(":", 1) for l in m.group(1).splitlines() if ":" in l)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    missing = [k for k in REQ if not meta.get(k)]
    if missing:
        problems.append(f"{fn}: missing {missing}"); continue
    age = (date.today() - date.fromisoformat(meta["reviewed_at"])).days
    if age > 90:
        print(f"WARN {fn}: review is {age} days old")
    body = m.group(2)
    for part in re.split(r"\n(?=## )", body):
        if not part.startswith("## "):
            continue
        title, _, text = part[3:].partition("\n")
        text = re.sub(r"\s+\n", "\n", text).strip()
        r = br.apply_guardrail(guardrailIdentifier=cf["GuardrailId"], guardrailVersion=cf["GuardrailVersion"], source="INPUT", content=[{"text": {"text": text}}])
        if r["action"] == "GUARDRAIL_INTERVENED":
            problems.append(f"{fn} section '{title}': blocked by the guardrail"); continue
        sections.append({"runbook_id": meta["runbook_id"], "version": meta["version"], "title": meta["title"], "section": title.strip(),
                         "text": text[:2000], "updated_at": meta["updated_at"] + "T00:00:00Z", "services": [x.strip() for x in meta["services"].split(",")],
                         "tags": [x.strip().lower() for x in meta["tags"].split(",")], "tenant_scope": meta["tenant_scope"], "owner": meta["owner"],
                         "source_uri": f"s3://{bucket}/runbooks/{'_shared' if meta['tenant_scope'] == 'shared' else meta['tenant_scope']}/{meta['runbook_id']}.md"})
    s3.put_object(Bucket=bucket, Key=f"runbooks/{'_shared' if meta['tenant_scope'] == 'shared' else meta['tenant_scope']}/{meta['runbook_id']}.md", Body=raw.encode(), ContentType="text/markdown")
if problems:
    print("\n".join(problems)); sys.exit(1)
index = {"index_version": "1", "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "sections": sections}
blob = json.dumps(index, sort_keys=True).encode()
index["digest"] = hashlib.sha256(blob).hexdigest()
s3.put_object(Bucket=bucket, Key="runbooks/index.json", Body=json.dumps(index).encode(), ContentType="application/json")
print(f"indexed {len(sections)} sections from {len({s['runbook_id'] for s in sections})} runbooks; digest {index['digest'][:16]}")
