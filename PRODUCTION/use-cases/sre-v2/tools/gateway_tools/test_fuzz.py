"""Seeded fuzz tests for argument handling and query construction (Day 6). No AWS calls."""
import json
import os
import random
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.update(SRE2_ENV="dev", DATA_BUCKET="data", TENANT_ROLE_ARN="arn:role/tenant", STOREFRONT_TG_ARN="tg")
import handler as h  # noqa: E402
import impl  # noqa: E402
from test_tools import Ctx, FakeLogs  # noqa: E402

CODES = {"invalid_argument", "forbidden", "not_found", "rate_limited", "timeout", "upstream_error", "result_too_large"}
NASTY = ['"', "'", "\\", "|", "`", "$(id)", "; drop", "\n", "\r\n", "\x00", "%00", "../", "${jndi:x}", "*", "@message", "fields @message",
         "| filter 1=1", 'tenant_id = "tenant-b"', "tenant-b", "🙂", "ü", "\u202e", "A" * 300, "OR 1=1", "/*", "*/", "{{7*7}}", "<script>"]
TOOLS = {
    "metrics": {"service": ["storefront", "worker", "inventory"], "metric": ["latency_p99_ms", "error_rate", "queue_depth"], "statistic": ["p99", "Sum"], "period_seconds": [60, 300]},
    "logs": {"service": ["storefront"], "template": ["error_samples", "errors_by_message", "slow_requests", "status_code_counts", "pattern_count"],
             "severity": ["ERROR", "WARN"], "contains": ["timeout", "a b", "x:y/z=1"], "min_latency_ms": [0, 1500]},
    "traces": {"mode": ["slow_traces", "error_traces", "dependency_summary"], "service": ["storefront"], "min_duration_ms": [100]},
    "changes": {"service": ["storefront"], "change_type": ["deploy", "config"]},
    "events": {"service": ["worker"], "event_type": ["ecs_service_event"]},
    "runbooks": {"query": ["queue backlog"], "service": ["worker"], "limit": [1, 5]},
    "alarm_context": {"alarm_name": ["sre2-dev-tenant-a-storefront-error-rate"], "include_seed": [False]},
}


def mutate(rng, value):
    roll = rng.random()
    if roll < 0.35:
        return rng.choice(NASTY) + (str(value) if rng.random() < 0.5 else "")
    if roll < 0.5:
        return rng.choice([None, 0, -1, 10 ** 12, 1.5, True, [], {}, [1, 2], {"$ne": 1}])
    if roll < 0.6:
        return "".join(chr(rng.randint(0, 0x2FFF)) for _ in range(rng.randint(1, 40)))
    return value


class FuzzTests(unittest.TestCase):
    def setUp(self):
        impl._clients.clear()
        self.logs = FakeLogs([])
        impl._clients["logs"] = self.logs
        cw = mock.MagicMock()
        cw.get_metric_data.return_value = {"MetricDataResults": [{"Id": "m", "Timestamps": [], "Values": []}]}
        cw.describe_alarms.return_value = {"MetricAlarms": []}
        impl._clients["cloudwatch"] = cw
        ecs = mock.MagicMock()
        ecs.describe_services.return_value = {"services": [{"serviceName": "worker", "events": [], "runningCount": 1}]}
        ecs.list_tasks.return_value = {"taskArns": []}
        impl._clients["ecs"] = ecs
        elb = mock.MagicMock()
        elb.describe_target_health.return_value = {"TargetHealthDescriptions": [{"TargetHealth": {"State": "healthy"}}]}
        impl._clients["elbv2"] = elb
        s3 = mock.MagicMock()
        s3.get_object.return_value = {"Body": mock.MagicMock(read=lambda: b'{"sections": []}')}
        impl._clients["s3"] = s3
        impl._runbooks.update(at=0, index=[])
        self.ddb = mock.MagicMock()
        self.ddb.query.return_value = {"Items": []}

    def test_random_arguments_never_escape_validation(self):
        rng = random.Random(20261208)
        n_ok = n_err = 0
        for i in range(4000):
            tool = rng.choice(list(TOOLS))
            args = {k: rng.choice(v) for k, v in TOOLS[tool].items() if rng.random() < 0.8}
            for k in list(args):
                if rng.random() < 0.3:
                    args[k] = mutate(rng, args[k])
            if rng.random() < 0.05:
                args[rng.choice(NASTY)[:20] or "x"] = "extra"
            if rng.random() < 0.1:
                args["window"] = mutate(rng, {"lookback_minutes": 30})
            if rng.random() < 0.05:
                args["page"] = mutate(rng, {"limit": 10})
            tenant = "tenant-a" if rng.random() < 0.95 else mutate(rng, "tenant-a")
            args["tenant_id"] = tenant
            self.logs.queries.clear()
            with mock.patch("builtins.print"), mock.patch.object(impl, "tenant_client", return_value=self.ddb):
                out = h.handler(dict(args), Ctx(tool))
            self.assertIsInstance(out, dict, (tool, args))
            if "error" in out:
                n_err += 1
                self.assertIn(out["error"]["code"], CODES, (tool, args, out))
                self.assertNotEqual(out["error"]["code"], "upstream_error", ("unexpected internal failure", tool, args))
            else:
                n_ok += 1
            for q in self.logs.queries:
                qs = q["queryString"]
                tenants = re.findall(r'tenant(?:_id|\.id) = "([^"]*)"', qs)
                self.assertTrue(tenants and all(t == "tenant-a" for t in tenants), (tool, args, qs))
                for m in re.findall(r'@message like "([^"]*)"', qs):
                    self.assertRegex(m, r"^[A-Za-z0-9 _.:/=-]{1,100}$")
                self.assertEqual(qs.count("|") <= 6, True, qs)
                for g in q["logGroupNames"]:
                    self.assertIn(g, ("/sre2/dev/workload/storefront", "/sre2/dev/workload/inventory", "/sre2/dev/workload/worker", "aws/spans"))
        self.assertGreater(n_ok, 300)
        self.assertGreater(n_err, 300)


if __name__ == "__main__":
    unittest.main()
