"""Unit tests for the storefront service. Run offline (SRE2_OFFLINE=1); AWS calls are stubbed."""
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

os.environ["SRE2_OFFLINE"] = "1"
os.environ["SERVICE_NAME"] = "storefront"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import common as c  # noqa: E402


class StorefrontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from app import storefront as s
        cls.s = s
        s.keys._r.value = {"tenant-a": "ka", "tenant-b": "kb"}
        cls.client = TestClient(s.app)

    def setUp(self):
        self.s.config._r.value = {}
        self.s.flags._r.value = {}

    def get(self, path, key="ka"):
        buf = io.StringIO()
        with redirect_stdout(buf):
            r = self.client.get(path, headers={"x-tenant-key": key} if key else {})
        return r, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]

    def test_health_needs_no_key(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)

    def test_unauthenticated(self):
        r, lines = self.get("/catalog", key=None)
        self.assertEqual(r.status_code, 401)
        self.assertFalse(any(l.get("event") == "metrics" for l in lines))  # no tenant, no tenant metrics

    def test_catalog_logs_tenant_from_key_only(self):
        r, lines = self.get("/catalog", key="kb")
        self.assertEqual(r.status_code, 200)
        req = [l for l in lines if l.get("msg") == "request"][0]
        self.assertEqual(req["tenant_id"], "tenant-b")
        met = [l for l in lines if l.get("event") == "metrics"][0]
        self.assertEqual(met["Tenant"], "tenant-b")
        self.assertIn(["Service", "Tenant", "Route"], met["_aws"]["CloudWatchMetrics"][0]["Dimensions"])
        self.assertNotIn("kb", json.dumps(lines))  # key never logged

    def test_missing_tenant_resource_f03b(self):
        self.s.config._r.value = {"tenant-a": {"catalog_name": "does-not-exist"}}
        r, lines = self.get("/catalog")
        self.assertEqual(r.status_code, 500)
        self.assertTrue(any(l.get("error_code") == "MissingTenantResource" for l in lines))
        r2, _ = self.get("/catalog", key="kb")  # other tenant unaffected
        self.assertEqual(r2.status_code, 200)

    def test_error_rate_flag_scoped_to_tenant_f03a(self):
        self.s.flags._r.value = {"storefront.error_rate": {"flag": "storefront.error_rate", "value": {"pct": 100, "tenant": "tenant-a"}}}
        fake = mock.MagicMock()
        with mock.patch.object(self.s, "_inventory", return_value={}) as inv, mock.patch.object(self.s.c, "client", return_value=fake), \
                mock.patch.object(self.s.random, "random", return_value=0.1):   # 10 < cap 50: inject
            with redirect_stdout(io.StringIO()):
                ra = self.client.post("/checkout", headers={"x-tenant-key": "ka"}, json={"sku": "SKU-001"})
                rb = self.client.post("/checkout", headers={"x-tenant-key": "kb"}, json={"sku": "SKU-001"})
        self.assertEqual(ra.status_code, 500)
        self.assertEqual(ra.json()["error"], "MissingTenantResource")
        self.assertEqual(rb.status_code, 200)   # other tenant unaffected
        self.assertEqual(inv.call_count, 1)

    def test_error_rate_capped_at_50(self):
        self.s.flags._r.value = {"storefront.error_rate": {"flag": "storefront.error_rate", "value": {"pct": 100, "tenant": "tenant-a"}}}
        with mock.patch.object(self.s, "_inventory", return_value={}), mock.patch.object(self.s.c, "client", return_value=mock.MagicMock()), \
                mock.patch.object(self.s.random, "random", return_value=0.6):   # 60 >= cap 50: no injection
            with redirect_stdout(io.StringIO()):
                r = self.client.post("/checkout", headers={"x-tenant-key": "ka"}, json={"sku": "SKU-001"})
        self.assertEqual(r.status_code, 200)

    def test_checkout_timeout_f06(self):
        self.s.config._r.value = {"tenant-a": {"checkout_timeout_ms": "1"}}
        with mock.patch.object(self.s, "_inventory"), mock.patch.object(self.s.time, "sleep"):
            old = self.s.EXTRA_WORK_MS
            self.s.EXTRA_WORK_MS = 5
            try:
                with mock.patch.object(self.s.time, "perf_counter", side_effect=[0.0, 0.0, 0.0, 0.01, 0.02, 0.03, 0.04]):
                    with redirect_stdout(io.StringIO()):
                        r = self.client.post("/checkout", headers={"x-tenant-key": "ka"}, json={"sku": "SKU-001"})
            finally:
                self.s.EXTRA_WORK_MS = old
        self.assertEqual(r.status_code, 504)
        self.assertEqual(r.json()["error"], "CheckoutTimeout")

    def test_checkout_happy_path(self):
        fake = mock.MagicMock()
        with mock.patch.object(self.s, "_inventory", return_value={"reserved": 1}), mock.patch.object(self.s.c, "client", return_value=fake):
            with redirect_stdout(io.StringIO()):
                r = self.client.post("/checkout", headers={"x-tenant-key": "ka"}, json={"sku": "SKU-002", "qty": 2})
        self.assertEqual(r.status_code, 200)
        put = fake.put_item.call_args.kwargs["Item"]
        self.assertEqual(put["tenant_id"]["S"], "tenant-a")
        sent = fake.send_message.call_args.kwargs["MessageAttributes"]
        self.assertEqual(sent["tenant_id"]["StringValue"], "tenant-a")

    def test_qty_bounds(self):
        with redirect_stdout(io.StringIO()):
            r = self.client.post("/checkout", headers={"x-tenant-key": "ka"}, json={"sku": "SKU-002", "qty": 50})
        self.assertEqual(r.status_code, 400)

    def test_compute_bounded(self):
        r, _ = self.get("/compute?n=999999999")
        self.assertEqual(r.json()["rounds"], 200000)


if __name__ == "__main__":
    unittest.main()
