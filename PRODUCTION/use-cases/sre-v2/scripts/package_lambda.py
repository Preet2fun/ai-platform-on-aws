#!/usr/bin/env python3
"""Package a Lambda source folder into a deterministic zip and upload it to the artifacts bucket.
Usage: python3 scripts/package_lambda.py <source_dir> <name>
Prints the S3 key (lambda/<name>-<sha12>.zip). The key changes only when the code changes.
Excludes tests and caches. Standard library plus boto3.
"""
import hashlib, io, os, sys, zipfile
import boto3

ENV = os.environ.get("SRE2_ENV", "dev")
REGION = os.environ.get("AWS_REGION", "us-east-1")


def build(src):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(src):
            dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "tests", ".pytest_cache"))
            for f in sorted(files):
                if f.startswith("test_") or f.endswith((".pyc", ".md")):
                    continue
                path = os.path.join(root, f)
                info = zipfile.ZipInfo(os.path.relpath(path, src), date_time=(2020, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                z.writestr(info, open(path, "rb").read())
    return buf.getvalue()


def main():
    src, name = sys.argv[1], sys.argv[2]
    data = build(src)
    key = f"lambda/{name}-{hashlib.sha256(data).hexdigest()[:12]}.zip"
    sess = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name=REGION)
    account = sess.client("sts").get_caller_identity()["Account"]
    bucket = f"sre2-{ENV}-{account}-artifacts"
    sess.client("s3").put_object(Bucket=bucket, Key=key, Body=data)
    print(key)


if __name__ == "__main__":
    main()
