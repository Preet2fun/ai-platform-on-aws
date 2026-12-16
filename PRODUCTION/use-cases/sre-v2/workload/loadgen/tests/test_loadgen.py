"""Unit tests for the load generator. Offline; no network."""
import os
import sys
import unittest
from collections import Counter
from unittest import mock

os.environ["SRE2_OFFLINE"] = "1"
os.environ["SERVICE_NAME"] = "loadgen"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import loadgen as lg  # noqa: E402


class LoadgenTests(unittest.TestCase):
    def test_mix_covers_all_routes(self):
        seen = Counter(lg.pick() for _ in range(3000))
        self.assertEqual(set(seen), {"catalog", "product", "checkout"})
        self.assertGreater(seen["catalog"], seen["checkout"])

    def test_sends_tenant_key_and_counts_status(self):
        lg.keys._r.value = {"tenant-a": "ka"}
        lg.counts.clear()
        client = mock.MagicMock()
        client.get.return_value.status_code = 200
        client.post.return_value.status_code = 200
        with mock.patch.object(lg, "pick", return_value="checkout"):
            lg.one(client, "tenant-a")
        headers = client.post.call_args.kwargs["headers"]
        self.assertEqual(headers["x-tenant-key"], "ka")
        self.assertEqual(headers["user-agent"], lg.UA)
        self.assertEqual(lg.counts[("tenant-a", "checkout", 200)], 1)

    def test_network_error_is_counted_not_raised(self):
        lg.counts.clear()
        client = mock.MagicMock()
        client.get.side_effect = lg.httpx.ConnectError("x")
        with mock.patch.object(lg, "pick", return_value="catalog"):
            lg.one(client, "tenant-b")
        self.assertEqual(lg.counts[("tenant-b", "catalog", "ConnectError")], 1)


if __name__ == "__main__":
    unittest.main()
