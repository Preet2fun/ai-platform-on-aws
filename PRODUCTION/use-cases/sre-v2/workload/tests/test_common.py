"""Unit tests for the shared workload module (copied into every service image). Run offline (SRE2_OFFLINE=1); AWS calls are stubbed."""
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

os.environ["SRE2_OFFLINE"] = "1"
os.environ.setdefault("SERVICE_NAME", "test")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import common as c  # noqa: E402


class CommonTests(unittest.TestCase):
    def test_flag_expiry_and_tenant_scope(self):
        f = c.Flags(loader=lambda: {})
        f._r.value = {"x": {"flag": "x", "value": {"pct": 10, "tenant": "tenant-a"}, "expires_at": time.time() + 60},
                      "old": {"flag": "old", "value": {"pct": 1}, "expires_at": time.time() - 1}}
        self.assertEqual(f.get("x", tenant="tenant-a")["pct"], 10)
        self.assertIsNone(f.get("x", tenant="tenant-b"))
        self.assertIsNone(f.get("old"))
        self.assertIsNone(f.get("missing"))

    def test_tenant_keys_resolve(self):
        k = c.TenantKeys(loader=lambda: {})
        k._r.value = {"tenant-a": "ka", "tenant-b": "kb", "intruder": "kx"}
        self.assertEqual(k.resolve("ka"), "tenant-a")
        self.assertEqual(k.resolve("kb"), "tenant-b")
        self.assertIsNone(k.resolve("kx"))   # only known tenants
        self.assertIsNone(k.resolve(""))
        self.assertIsNone(k.resolve("nope"))

    def test_emf_shape(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rec = c.emf({"Latency": (12.5, "Milliseconds")}, [["Service"], ["Service", "Tenant"]], Tenant="tenant-a")
        line = json.loads(buf.getvalue())
        self.assertEqual(line, rec)
        m = line["_aws"]["CloudWatchMetrics"][0]
        self.assertEqual(m["Namespace"], "SRE2/Workload")
        self.assertEqual(m["Metrics"], [{"Name": "Latency", "Unit": "Milliseconds"}])
        self.assertEqual(line["Latency"], 12.5)
        self.assertEqual(line["Tenant"], "tenant-a")

    def test_traceparent(self):
        tp = c.new_traceparent()
        self.assertEqual(len(c.trace_id_of(tp)), 32)
        self.assertIsNone(c.trace_id_of("garbage"))


if __name__ == "__main__":
    unittest.main()
