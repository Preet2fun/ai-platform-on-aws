"""Unit tests for the inventory service. Offline; AWS calls are stubbed."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

os.environ["SRE2_OFFLINE"] = "1"
os.environ["SERVICE_NAME"] = "inventory"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class InventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from app import inventory as inv
        cls.inv = inv
        cls.client = TestClient(inv.app)

    def setUp(self):
        self.inv.flags._r.value = {}

    def call(self, method, path, tenant="tenant-a", **kw):
        buf = io.StringIO()
        with redirect_stdout(buf):
            r = self.client.request(method, path, headers={"x-tenant": tenant} if tenant else {}, **kw)
        return r, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]

    def test_rejects_unknown_tenant(self):
        r, _ = self.call("GET", "/stock/SKU-001", tenant="tenant-z")
        self.assertEqual(r.status_code, 400)
        r, _ = self.call("GET", "/stock/SKU-001", tenant=None)
        self.assertEqual(r.status_code, 400)

    def test_stock_reads_tenant_key(self):
        fake = mock.MagicMock()
        fake.get_item.return_value = {"Item": {"qty": {"N": "42"}}}
        with mock.patch.object(self.inv.c, "client", return_value=fake):
            r, lines = self.call("GET", "/stock/SKU-001", tenant="tenant-b")
        self.assertEqual(r.json(), {"sku": "SKU-001", "qty": 42})
        self.assertEqual(fake.get_item.call_args.kwargs["Key"]["tenant_id"]["S"], "tenant-b")
        met = [l for l in lines if l.get("event") == "metrics"][0]
        self.assertEqual(met["Tenant"], "tenant-b")

    def test_out_of_stock(self):
        fake = mock.MagicMock()

        class CCF(Exception):
            pass
        fake.exceptions.ConditionalCheckFailedException = CCF
        fake.update_item.side_effect = CCF()
        with mock.patch.object(self.inv.c, "client", return_value=fake):
            r, _ = self.call("POST", "/reserve", json={"sku": "SKU-001", "qty": 1})
        self.assertEqual(r.status_code, 409)

    def test_delay_flag_scoped_to_tenant_f02(self):
        self.inv.flags._r.value = {"inventory.delay": {"flag": "inventory.delay", "value": {"tenant": "tenant-a", "share_pct": 100, "timeout_pct": 0, "delay_ms_min": 900, "delay_ms_max": 900}}}
        with mock.patch.object(self.inv.time, "sleep") as sl:
            self.inv._maybe_delay("tenant-b")
            sl.assert_not_called()
            self.inv._maybe_delay("tenant-a")
            self.assertAlmostEqual(sl.call_args.args[0], 0.9, places=3)

    def test_delay_capped(self):
        self.inv.flags._r.value = {"inventory.delay": {"flag": "inventory.delay", "value": {"share_pct": 100, "timeout_pct": 0, "delay_ms_min": 100, "delay_ms_max": 99999}}}
        with mock.patch.object(self.inv.time, "sleep") as sl, mock.patch.object(self.inv.random, "uniform", side_effect=lambda a, b: b):
            self.inv._maybe_delay("tenant-a")
        self.assertLessEqual(sl.call_args.args[0], 2.5)


if __name__ == "__main__":
    unittest.main()
