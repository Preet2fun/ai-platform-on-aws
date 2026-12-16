"""Unit and contract tests for the tools Lambda. AWS clients are faked. When the jsonschema package is present
(container run), every tool output is validated against contracts/tool-contract.schema.json."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.update(SRE2_ENV="dev", DATA_BUCKET="data", TENANT_ROLE_ARN="arn:role/tenant", STOREFRONT_TG_ARN="tg")
import handler as h  # noqa: E402
import impl  # noqa: E402
import validate as v  # noqa: E402

CONTRACTS = os.path.join(HERE, "..", "..", "contracts")
try:
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
    _schemas = {f: json.load(open(os.path.join(CONTRACTS, f))) for f in ("common.schema.json", "tool-contract.schema.json")}
    _reg = Registry().with_resources([(s["$id"], Resource.from_contents(s, default_specification=DRAFT202012)) for s in _schemas.values()])
except Exception:
    Draft202012Validator = None

NOW = datetime.now(timezone.utc)


def contract(tc, defname, obj):
    if Draft202012Validator is None:
        return
    schema = {"$ref": f"https://sre-v2.invalid/contracts/tool-contract.schema.json#/$defs/{defname}"}
    errs = sorted(Draft202012Validator(schema, registry=_reg, format_checker=FormatChecker()).iter_errors(obj), key=str)
    tc.assertEqual([], [f"{'/'.join(map(str, e.path))}: {e.message}" for e in errs][:5])


class FakeLogs:
    def __init__(self, rows=None):
        self.queries, self.rows = [], rows or []

    def start_query(self, **k):
        self.queries.append(k)
        return {"queryId": f"q{len(self.queries)}"}

    def get_query_results(self, queryId):
        rows = self.rows[int(queryId[1:]) - 1] if self.rows and isinstance(self.rows[0], list) else self.rows
        return {"status": "Complete", "statistics": {"bytesScanned": 1234},
                "results": [[{"field": k, "value": str(val)} for k, val in r.items()] for r in rows]}


class Ctx:
    def __init__(self, tool):
        self.client_context = mock.MagicMock(custom={"bedrockAgentCoreToolName": f"sre2-tools___{tool}"})


def call(tool, **args):
    args.setdefault("tenant_id", "tenant-a")
    with mock.patch("builtins.print"):
        return h.handler(args, Ctx(tool))


class ValidationTests(unittest.TestCase):
    def test_no_tenant_is_forbidden(self):
        self.assertEqual(call("logs", tenant_id=None, service="storefront", template="error_samples")["error"]["code"], "forbidden")

    def test_unknown_argument_rejected(self):
        out = call("logs", service="storefront", template="error_samples", query="fields * | limit 10000")
        self.assertEqual(out["error"]["code"], "invalid_argument")

    def test_contains_cannot_break_out_of_the_query(self):
        for bad in ('x" | filter 1=1 | fields @message', "a'b", "a\\b", "x|y", "$(ls)"):
            self.assertEqual(call("logs", service="storefront", template="error_samples", contains=bad)["error"]["code"], "invalid_argument", bad)

    def test_window_limits(self):
        self.assertEqual(call("metrics", service="storefront", metric="latency_p99_ms", window={"lookback_minutes": 361})["error"]["code"], "invalid_argument")
        fut = (NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(call("metrics", service="storefront", metric="latency_p99_ms", window={"end_time": fut})["error"]["code"], "invalid_argument")

    def test_service_allow_list(self):
        self.assertEqual(call("metrics", service="billing", metric="latency_p99_ms")["error"]["code"], "invalid_argument")

    def test_unknown_tool(self):
        self.assertEqual(call("shell", cmd="ls")["error"]["code"], "not_found")

    def test_unknown_tenant_is_forbidden(self):
        """Regression (Day 6 fuzz): a well-formed but unknown tenant must not reach a query."""
        self.assertEqual(call("changes", tenant_id="tenant-btenant-a")["error"]["code"], "forbidden")

    def test_bad_tenant_format(self):
        self.assertEqual(call("changes", tenant_id='tenant-a" or "1')["error"]["code"], "forbidden")


class ToolTests(unittest.TestCase):
    def setUp(self):
        impl._clients.clear()
        impl._tenant_sessions.clear()
        impl._runbooks.update(at=0, index=[])

    def test_logs_query_is_fixed_and_tenant_scoped(self):
        fl = FakeLogs([{"@timestamp": "2026-12-08 10:00:00.000", "level": "ERROR", "msg": "upstream call to inventory timed out for bob@example.com",
                        "route": "checkout", "status": "504", "latency_ms": "3001.2", "trace_id": "ab" * 16, "error_code": "UpstreamTimeout"}])
        impl._clients["logs"] = fl
        out = call("logs", tenant_id="tenant-b", service="storefront", template="error_samples", contains="timed out")
        q = fl.queries[0]
        self.assertEqual(q["logGroupNames"], ["/sre2/dev/workload/storefront"])
        self.assertIn('filter tenant_id = "tenant-b"', q["queryString"])
        self.assertIn('@message like "timed out"', q["queryString"])
        self.assertNotIn("tenant-a", q["queryString"])
        self.assertTrue(out["untrusted_content"])
        self.assertTrue(out["redactions_applied"])
        self.assertIn("{email}", out["rows"][0]["message"])
        self.assertEqual(out["rows"][0]["fields"]["status"], 504)
        contract(self, "logs_response", out)

    def test_logs_aggregate_templates(self):
        impl._clients["logs"] = FakeLogs([{"error_code": "CheckoutTimeout", "msg": "checkout timeout exceeded", "n": "62", "last_seen": "2026-12-08 10:01:00.000"}])
        out = call("logs", service="storefront", template="errors_by_message")
        self.assertEqual(out["rows"][0]["fields"], {"count": 62, "error_type": "CheckoutTimeout"})
        contract(self, "logs_response", out)
        impl._clients["logs"] = FakeLogs([{"bin(1m)": "2026-12-08 10:01:00.000", "n": "7"}])
        contract(self, "logs_response", call("logs", service="worker", template="pattern_count", contains="order"))
        impl._clients["logs"] = FakeLogs([{"status": "200", "route": "catalog", "n": "90"}])
        contract(self, "logs_response", call("logs", service="storefront", template="status_code_counts"))

    def test_metrics_tenant_dimension(self):
        cw = mock.MagicMock()
        cw.get_metric_data.return_value = {"MetricDataResults": [{"Id": "m", "Timestamps": [NOW - timedelta(minutes=1)], "Values": [812.5]}]}
        impl._clients["cloudwatch"] = cw
        out = call("metrics", tenant_id="tenant-c", service="storefront", metric="latency_p99_ms")
        dims = cw.get_metric_data.call_args.kwargs["MetricDataQueries"][0]["MetricStat"]["Metric"]["Dimensions"]
        self.assertIn({"Name": "Tenant", "Value": "tenant-c"}, dims)
        self.assertEqual(out["series"][0]["datapoints"][0]["v"], 812.5)
        contract(self, "metrics_response", out)

    def test_error_rate_uses_metric_math(self):
        cw = mock.MagicMock()
        cw.get_metric_data.return_value = {"MetricDataResults": [{"Id": "m", "Timestamps": [], "Values": []}]}
        impl._clients["cloudwatch"] = cw
        call("metrics", service="worker", metric="error_rate")
        exprs = [q.get("Expression") for q in cw.get_metric_data.call_args.kwargs["MetricDataQueries"]]
        self.assertIn("IF((r + e) > 0, 100 * e / (r + e), 0)", exprs)

    def test_shared_metric_has_no_tenant(self):
        cw = mock.MagicMock()
        cw.get_metric_data.return_value = {"MetricDataResults": [{"Id": "m", "Timestamps": [], "Values": []}]}
        impl._clients["cloudwatch"] = cw
        out = call("metrics", service="worker", metric="oldest_message_age_s")
        dims = cw.get_metric_data.call_args.kwargs["MetricDataQueries"][0]["MetricStat"]["Metric"]["Dimensions"]
        self.assertEqual(dims, [{"Name": "QueueName", "Value": "sre2-dev-orders"}])
        contract(self, "metrics_response", out)

    def test_changes_use_tenant_credentials_and_scopes(self):
        ddb = mock.MagicMock()

        def query(**k):
            scope = k["ExpressionAttributeValues"][":s"]["S"]
            if scope not in ("tenant-b#storefront", "_shared#storefront"):
                return {"Items": []}
            return {"Items": [{
                "scope_service": {"S": scope}, "ts_change": {"S": "2026-12-08T10:00:00Z#abc"}, "change_id": {"S": "abc"},
                "change_type": {"S": "deploy_state" if scope.startswith("_") else "config"}, "actor_role": {"S": "automation"},
                "summary": {"S": "configuration checkout_timeout_ms changed"}, "before": {"S": '{"checkout_timeout_ms": "2000"}'},
                "after": {"S": '{"checkout_timeout_ms": "5"}'}, "source_event_id": {"S": "e1"}}]}
        ddb.query.side_effect = query
        with mock.patch.object(impl, "tenant_client", return_value=ddb) as tc:
            out = call("changes", tenant_id="tenant-b", service="storefront")
        self.assertEqual(tc.call_args.args[:2], ("dynamodb", "tenant-b"))
        scopes = [c.kwargs["ExpressionAttributeValues"][":s"]["S"] for c in ddb.query.call_args_list]
        self.assertEqual(sorted(scopes), ["_shared#storefront", "tenant-b#storefront"])
        self.assertEqual(len(out["changes"]), 1)            # deploy_state is not a change for this tool
        self.assertEqual(out["changes"][0]["actor_role"], "config-role")
        contract(self, "changes_response", out)

    def test_alarm_of_other_tenant_is_not_found(self):
        cw = mock.MagicMock()
        cw.describe_alarms.return_value = {"MetricAlarms": [{"AlarmName": "sre2-dev-tenant-b-storefront-error-rate", "AlarmArn": "arn:a",
                                                             "StateValue": "ALARM", "StateUpdatedTimestamp": NOW}]}
        cw.list_tags_for_resource.return_value = {"Tags": [{"Key": "tenant", "Value": "tenant-b"}, {"Key": "sre2:investigate", "Value": "true"}]}
        impl._clients["cloudwatch"] = cw
        out = call("alarm_context", tenant_id="tenant-a", alarm_name="sre2-dev-tenant-b-storefront-error-rate")
        self.assertEqual(out["error"]["code"], "not_found")

    def test_alarm_context_with_seed(self):
        cw = mock.MagicMock()
        cw.describe_alarms.return_value = {"MetricAlarms": [{"AlarmName": "sre2-dev-shared-worker-queue-age", "AlarmArn": "arn:a", "StateValue": "ALARM",
                                                             "StateReason": "Threshold Crossed", "StateUpdatedTimestamp": NOW, "MetricName": "ApproximateAgeOfOldestMessage", "Threshold": 120.0}]}
        cw.list_tags_for_resource.return_value = {"Tags": [{"Key": "tenant", "Value": "shared"}, {"Key": "sre2:investigate", "Value": "true"}, {"Key": "service", "Value": "worker"}]}
        cw.describe_alarm_history.return_value = {"AlarmHistoryItems": [{"Timestamp": NOW, "HistoryData": json.dumps({"newState": {"stateValue": "ALARM", "stateReason": "x"}})}]}
        impl._clients["cloudwatch"] = cw
        impl._clients["logs"] = FakeLogs([{"error_code": "X", "msg": "boom", "n": "2", "last_seen": "2026-12-08 10:01:00.000"}])
        ddb = mock.MagicMock()
        ddb.query.return_value = {"Items": []}
        with mock.patch.object(impl, "tenant_client", return_value=ddb):
            out = call("alarm_context", alarm_name="sre2-dev-shared-worker-queue-age")
        self.assertEqual(out["seed"]["error_log_count"], 6)
        contract(self, "alarm_context_response", out)

    def test_traces_tenant_filter_and_shape(self):
        tid = "6b17fa9c2723cd64112f6fd540c99d48"
        spans = [{"traceId": tid, "spanId": "s1", "name": "POST /checkout", "kind": "SERVER", "durationNano": "1500000000", "status.code": "UNSET",
                  "resource.attributes.service.name": "storefront", "attributes.tenant.id": "tenant-a", "attributes.http.response.status_code": "200"},
                 {"traceId": tid, "spanId": "s2", "parentSpanId": "s1", "name": "SQS.SendMessage", "kind": "CLIENT", "durationNano": "5000000",
                  "status.code": "UNSET", "resource.attributes.service.name": "storefront", "attributes.aws.remote.service": "AWS::SQS"}]
        fl = FakeLogs([[spans[0]], spans])
        impl._clients["logs"] = fl
        out = call("traces", mode="slow_traces", service="storefront")
        self.assertIn('attributes.tenant.id = "tenant-a"', fl.queries[0]["queryString"])
        self.assertEqual(out["traces"][0]["trace_id"], "1-6b17fa9c-2723cd64112f6fd540c99d48")
        self.assertEqual(out["traces"][0]["duration_ms"], 1500.0)
        contract(self, "traces_response", out)
        fl2 = FakeLogs([[spans[0]], spans])
        impl._clients["logs"] = fl2
        dep = call("traces", mode="dependency_summary")
        self.assertEqual(dep["dependency_summary"][0], {"from": "storefront", "to": "AWS::SQS", "p99_ms": 5.0, "error_rate": 0.0})
        contract(self, "traces_response", dep)

    def test_trace_by_id_of_other_tenant_not_found(self):
        impl._clients["logs"] = FakeLogs([])
        out = call("traces", mode="trace_by_id", trace_id="1-6b17fa9c-2723cd64112f6fd540c99d48")
        self.assertEqual(out["error"]["code"], "not_found")

    def test_runbooks_scope(self):
        idx = {"sections": [
            {"runbook_id": "RB-W-02", "version": "1", "title": "Inventory slow", "section": "Symptoms", "text": "inventory timeout latency",
             "updated_at": "2026-12-08T00:00:00Z", "services": ["inventory"], "tags": ["timeout"], "tenant_scope": "shared"},
            {"runbook_id": "RB-T-B1", "version": "1", "title": "Tenant B private", "section": "x", "text": "inventory timeout secret",
             "updated_at": "2026-12-08T00:00:00Z", "services": ["inventory"], "tags": ["timeout"], "tenant_scope": "tenant-b"}]}
        s3 = mock.MagicMock()
        s3.get_object.return_value = {"Body": mock.MagicMock(read=lambda: json.dumps(idx).encode())}
        impl._clients["s3"] = s3
        out = call("runbooks", tenant_id="tenant-a", query="inventory timeout")
        self.assertEqual([r["runbook_id"] for r in out["runbooks"]], ["RB-W-02@1"])
        contract(self, "runbooks_response", out)

    def test_events_shape(self):
        ecs = mock.MagicMock()
        ecs.describe_services.return_value = {"services": [{"serviceName": "worker", "events": [{"createdAt": NOW - timedelta(minutes=2), "message": "(service worker) has reached a steady state."}]}]}
        ecs.list_tasks.return_value = {"taskArns": ["t1"]}
        ecs.describe_tasks.return_value = {"tasks": [{"stoppedAt": NOW - timedelta(minutes=3), "stopCode": "EssentialContainerExited", "stoppedReason": "Essential container in task exited",
                                                      "containers": [{"exitCode": 137, "reason": "OutOfMemoryError: Container killed due to memory usage"}]}]}
        impl._clients["ecs"] = ecs
        out = call("events", service="worker")
        types = sorted(e["event_type"] for e in out["events"])
        self.assertEqual(types, ["ecs_service_event", "ecs_task_state_change"])
        oom = [e for e in out["events"] if e["event_type"] == "ecs_task_state_change"][0]
        self.assertEqual(oom["detail"]["exit_code"], 137)
        contract(self, "events_response", out)

    def test_internal_errors_do_not_leak(self):
        cw = mock.MagicMock()
        cw.get_metric_data.side_effect = RuntimeError("arn:aws:iam::123456789012:role/secret-internal-name AccessDenied")
        impl._clients["cloudwatch"] = cw
        out = call("metrics", service="storefront", metric="latency_p99_ms")
        self.assertEqual(out["error"]["code"], "upstream_error")
        self.assertNotIn("arn:", json.dumps(out))

    def test_result_size_cap(self):
        impl._clients["logs"] = FakeLogs([{"@timestamp": "2026-12-08 10:00:00.000", "level": "ERROR", "msg": "x" * 500} for _ in range(200)])
        out = call("logs", service="storefront", template="error_samples", page={"limit": 200})
        self.assertEqual(out["error"]["code"], "result_too_large")

    def test_audit_line_without_payload(self):
        impl._clients["logs"] = FakeLogs([])
        with mock.patch("builtins.print") as p:
            h.handler({"tenant_id": "tenant-a", "service": "storefront", "template": "error_samples", "contains": "secret-word"}, Ctx("logs"))
        line = json.loads(p.call_args.args[0])
        self.assertEqual((line["audit"], line["tool"], line["tenant"], line["outcome"]), ("tool_call", "logs", "tenant-a", "ok"))
        self.assertNotIn("secret-word", p.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
