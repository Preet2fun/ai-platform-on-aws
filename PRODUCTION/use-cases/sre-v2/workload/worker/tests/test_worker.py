"""Unit tests for the orders worker. Offline; AWS calls are stubbed."""
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

os.environ["SRE2_OFFLINE"] = "1"
os.environ["SERVICE_NAME"] = "worker"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import worker as w  # noqa: E402


def msg(tenant="tenant-a"):
    attrs = {"traceparent": {"StringValue": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"}}
    if tenant:
        attrs["tenant_id"] = {"StringValue": tenant}
    return {"MessageAttributes": attrs, "Attributes": {"SentTimestamp": str(int(time.time() * 1000) - 250)},
            "Body": json.dumps({"order_id": "ord-1", "sku": "SKU-001", "qty": 1}), "ReceiptHandle": "rh"}


class WorkerTests(unittest.TestCase):
    def setUp(self):
        w.flags._r.value = {}

    def run_process(self, m, fake):
        buf = io.StringIO()
        with mock.patch.object(w.c, "client", return_value=fake), redirect_stdout(buf):
            ok = w.process(m)
        return ok, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]

    def test_processes_with_tenant_from_message(self):
        fake = mock.MagicMock()
        ok, lines = self.run_process(msg("tenant-c"), fake)
        self.assertTrue(ok)
        self.assertEqual(fake.update_item.call_args.kwargs["Key"]["tenant_id"]["S"], "tenant-c")
        met = [l for l in lines if l.get("event") == "metrics"][0]
        self.assertEqual((met["Tenant"], met["Processed"], met["Failed"]), ("tenant-c", 1, 0))
        self.assertGreaterEqual(met["OrderAgeMs"], 200)

    def test_log_trace_id_continues_the_message_trace(self):
        ok, lines = self.run_process(msg("tenant-a"), mock.MagicMock())
        done = [l for l in lines if l.get("msg") == "order processed"][0]
        self.assertEqual(done["trace_id"], "a" * 32)

    def test_drops_message_without_valid_tenant(self):
        fake = mock.MagicMock()
        ok, lines = self.run_process(msg(None), fake)
        self.assertTrue(ok)          # deleted, cannot be attributed
        fake.update_item.assert_not_called()
        self.assertTrue(any(l.get("error_code") == "BadTenant" for l in lines))

    def test_failure_is_counted(self):
        fake = mock.MagicMock()
        fake.update_item.side_effect = RuntimeError("boom")
        ok, lines = self.run_process(msg(), fake)
        self.assertFalse(ok)         # left on the queue for retry and the dead-letter queue
        met = [l for l in lines if l.get("event") == "metrics"][0]
        self.assertEqual(met["Failed"], 1)

    def test_processing_delay_flag_capped_f07(self):
        w.flags._r.value = {"worker.processing_delay_ms": {"flag": "worker.processing_delay_ms", "value": {"ms": 999999}}}
        with mock.patch.object(w.time, "sleep") as sl:
            self.run_process(msg(), mock.MagicMock())
        self.assertEqual(sl.call_args.args[0], 20.0)


if __name__ == "__main__":
    unittest.main()
