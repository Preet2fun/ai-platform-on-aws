"""Load generator: real HTTPS traffic for each tenant through the public front door (CloudFront and WAF).

MODE=baseline (service): steady per-tenant request rates from RATES (requests per second).
MODE=stress (one-off task, fault F-05): STRESS_TENANT sends CONCURRENCY parallel /compute calls for DURATION_S.
Traffic only. All telemetry comes from the services themselves.
"""
import json
import os
import random
import threading
import time
from collections import Counter

import httpx

from app import common as c

TARGET = os.environ.get("TARGET_URL", "").rstrip("/")
RATES = json.loads(os.environ.get("RATES", '{"tenant-a": 0.6, "tenant-b": 0.5, "tenant-c": 0.4}'))
MIX = (("catalog", 0.4), ("product", 0.35), ("checkout", 0.25))
UA = "sre2-loadgen/1.0"
keys = c.TenantKeys().start()
counts, lock = Counter(), threading.Lock()


def pick():
    r, acc = random.random(), 0.0
    for name, w in MIX:
        acc += w
        if r <= acc:
            return name
    return MIX[-1][0]


def one(client, tenant):
    kind = pick()
    sku = f"SKU-{random.randint(1, 20):03d}"
    h = {"x-tenant-key": keys.key_for(tenant) or "", "user-agent": UA}
    try:
        if kind == "catalog":
            r = client.get(f"{TARGET}/catalog", headers=h)
        elif kind == "product":
            r = client.get(f"{TARGET}/product/{sku}", headers=h)
        else:
            r = client.post(f"{TARGET}/checkout", headers=h, json={"sku": sku, "qty": random.randint(1, 3)})
        status = r.status_code
    except httpx.HTTPError as e:
        status = type(e).__name__
    with lock:
        counts[(tenant, kind, status)] += 1


def tenant_loop(tenant, rate):
    client = httpx.Client(timeout=10.0, http2=False)
    while True:
        time.sleep(random.expovariate(rate))
        threading.Thread(target=one, args=(client, tenant), daemon=True).start()


def report_loop():
    while True:
        time.sleep(60)
        with lock:
            snap = dict(counts)
            counts.clear()
        summary = {}
        for (t, k, s), n in snap.items():
            summary.setdefault(t, Counter())[f"{k}:{s}"] += n
        c.log("INFO", "loadgen minute", summary={t: dict(v) for t, v in summary.items()})


def stress():
    tenant = os.environ.get("STRESS_TENANT", "tenant-a")
    conc = min(int(os.environ.get("CONCURRENCY", "8")), 32)
    until = time.time() + min(int(os.environ.get("DURATION_S", "600")), 1200)
    rounds = int(os.environ.get("ROUNDS", "150000"))
    c.log("INFO", "stress start", tenant_id=tenant, concurrency=conc)

    def worker():
        cl = httpx.Client(timeout=30.0)
        h = {"x-tenant-key": keys.key_for(tenant) or "", "user-agent": UA}
        while time.time() < until:
            try:
                cl.get(f"{TARGET}/compute", params={"n": rounds}, headers=h)
            except httpx.HTTPError:
                time.sleep(0.5)
    ts = [threading.Thread(target=worker) for _ in range(conc)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    c.log("INFO", "stress end", tenant_id=tenant)


def main():
    if not TARGET:
        raise SystemExit("TARGET_URL is required")
    if os.environ.get("MODE", "baseline") == "stress":
        return stress()
    c.log("INFO", "loadgen start", rates=RATES)
    for tenant, rate in RATES.items():
        if tenant in c.TENANTS and float(rate) > 0:
            threading.Thread(target=tenant_loop, args=(tenant, float(rate)), daemon=True).start()
    report_loop()


if __name__ == "__main__":
    main()
