"""Unit tests for the alarm trigger and sweeper (no AWS calls)."""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update(SRE2_ENV="dev", QUEUE_URL="q", USER_POOL_ID="p", COGNITO_DOMAIN="d", SUPERVISOR_RUNTIME_ARN="arn:aws:bedrock-agentcore:x",
                  TENANTS_TABLE="tenants", GUARD_TABLE="guard", INVESTIGATIONS_TABLE="inv")
import handler as h  # noqa: E402

REAL_SYMPTOM = h.metric_symptom
SYMPTOM = {"datapoints": 5, "breaching": 3, "max": 900.0, "threshold": 750.0, "minutes": 15}


class CondFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


def _has_float(o):
    if isinstance(o, float):
        return True
    if isinstance(o, dict):
        return any(_has_float(v) for v in o.values())
    if isinstance(o, list):
        return any(_has_float(v) for v in o)
    return False


class Table:
    def __init__(self):
        self.items, self.updates = {}, []

    def put_item(self, Item, ConditionExpression=None):
        if "float" in repr(type(Item)) or "float" in json.dumps(Item, default=lambda o: type(o).__name__) or _has_float(Item):
            raise TypeError("Float types are not supported. Use Decimal types instead.")   # same as boto3
        k = (Item.get("tenant_id"), Item.get("investigation_id"))
        if k in self.items:
            raise CondFailed()
        self.items[k] = Item

    def update_item(self, Key, ConditionExpression=None, UpdateExpression="", ExpressionAttributeValues=None, ExpressionAttributeNames=None):
        v = ExpressionAttributeValues or {}
        if Key.get("pk", "").startswith("RATE#"):
            k = (Key["pk"], Key["sk"])
            n = self.items.get(k, 0)
            if n >= v[":max"]:
                raise CondFailed()
            self.items[k] = n + 1
            return
        it = self.items[(Key["tenant_id"], Key["investigation_id"])]
        if ":cur" in v and it["status"] != v[":cur"]:
            raise CondFailed()
        if ":q" in v and it["status"] != v[":q"]:
            raise CondFailed()
        if ":to" in v:
            it.update(status=v[":to"], terminal_reason=v[":w"])
        if "related_alarms" in UpdateExpression:
            it.setdefault("related_alarms", []).extend(v[":a"])
        if "dispatch_attempts" in UpdateExpression:
            it["dispatch_attempts"] = int(it.get("dispatch_attempts", 1)) + 1
        self.updates.append(UpdateExpression)

    def get_item(self, Key):
        k = (Key["pk"], Key["sk"])
        return {"Item": {"n": self.items[k]}} if k in self.items else {}

    def query(self, **kw):
        v = kw["ExpressionAttributeValues"]
        if "IndexName" in kw:
            return {"Items": [i for i in self.items.values() if isinstance(i, dict) and i.get("tenant_id") == v[":t"] and i["status_created"].startswith(v[":s"])]}
        return {"Items": []}

    def delete_item(self, Key):
        pass


REG = {"tenant-a": {"tenant_id": "tenant-a", "status": "active", "machine_client_id": "mA"},
       "tenant-b": {"tenant_id": "tenant-b", "status": "active", "machine_client_id": "mB"},
       "tenant-c": {"tenant_id": "tenant-c", "status": "suspended", "machine_client_id": "mC"}}


def alarm_event(name, state="ALARM", ts="2026-12-14T10:15:00.000+0000"):
    return {"source": "aws.cloudwatch", "detail-type": "CloudWatch Alarm State Change",
            "detail": {"alarmName": name, "state": {"value": state, "timestamp": ts}}}


def sqs(*msgs):
    return {"Records": [{"body": json.dumps(m)} for m in msgs]}


class TriggerTests(unittest.TestCase):
    def setUp(self):
        self.inv, self.guard, self.sent, self.calls = Table(), Table(), [], []
        tables = {"INVESTIGATIONS_TABLE": self.inv, "GUARD_TABLE": self.guard}

        class SQS:
            def send_message(s, QueueUrl, MessageBody, **kw):
                self.sent.append(json.loads(MessageBody))

        def call(token, inv, trigger, timeout_s):
            self.calls.append((inv, trigger))
            return {"status": "ok", "result": {"status": "concluded"}}
        self.alarms = {}

        def describe(name):
            if name.startswith("sre2-dev-tenant-z") or name == "other-project-alarm":
                return None
            return self.alarms.get(name, {"AlarmName": name, "StateValue": "ALARM"})
        self.p = [mock.patch.object(h, "describe_alarm", describe), mock.patch.object(h, "metric_symptom", lambda a: dict(SYMPTOM)),
                  mock.patch.object(h, "table", lambda n: tables[n]), mock.patch.object(h, "registry", lambda: REG),
                  mock.patch.object(h, "machine_token", lambda row: "tok"), mock.patch.object(h, "call_supervisor", call),
                  mock.patch.object(h, "client", lambda n: SQS()), mock.patch("builtins.print")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_tenant_alarm_starts_one_investigation_with_incident_start(self):
        out = h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99")))
        self.assertEqual(out["results"], ["concluded"])
        inv, trig = self.calls[0]
        self.assertTrue(inv.startswith("inv-") and len(inv) == 28)
        self.assertEqual(trig, {"type": "alarm", "alarm_name": "sre2-dev-tenant-a-storefront-latency-p99", "lookback_minutes": 60,
                                "incident_start": "2026-12-14T10:12:00Z", "service": "storefront", "symptom": SYMPTOM})
        self.assertEqual(self.inv.items[("tenant-a", inv)]["status"], "queued")

    def test_same_alarm_same_bucket_is_deduplicated(self):
        h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99")))
        out = h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99", ts="2026-12-14T10:16:30.000+0000")))
        self.assertEqual(out["results"], ["duplicate"])
        self.assertEqual(len(self.calls), 1)

    def test_shared_alarm_fans_out_to_active_tenants_only(self):
        out = h.handler(sqs(alarm_event("sre2-dev-shared-worker-queue-age")))
        self.assertEqual(out["results"], ["fanned_out"])
        self.assertEqual(sorted(m["tenant"] for m in self.sent), ["tenant-a", "tenant-b"])
        out = h.handler(sqs(*self.sent))
        self.assertEqual(out["results"], ["concluded", "concluded"])

    def test_non_alarm_states_ignored_and_bad_events_quarantined(self):
        out = h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99", state="OK"), {"source": "evil"},
                            alarm_event("other-project-alarm"), alarm_event("sre2-dev-tenant-z-storefront-errors")))
        self.assertEqual(out["results"], [], "all four refused before any start: OK state, wrong source, foreign name, alarm that does not exist")
        self.assertEqual(self.calls, [])

    def test_rate_limit_per_tenant(self):
        results = []
        for i in range(8):
            ts = f"2026-12-14T{10 + i:02d}:15:00.000+0000"     # distinct buckets
            results += h.handler(sqs(alarm_event(f"sre2-dev-tenant-a-storefront-sig{i}", ts=ts)))["results"]
            for it in self.inv.items.values():           # each run finished before the next alarm
                if isinstance(it, dict):
                    it.update(status="concluded", status_created="concluded#x", created_at="2026-01-01T00:00:00Z")   # long ago: no correlation
        self.assertEqual(results.count("rate_limited"), 2)

    def test_rate_limit_slides_across_the_hour_boundary(self):
        base = 1797300000 - 1797300000 % 3600            # start of an hour
        late = base + 3300                               # 55 minutes in
        self.assertEqual(sum(h.rate_ok("tenant-a", now=late) for _ in range(8)), 6)
        early_next = base + 3600 + 300                   # 5 minutes into the next hour: most of the 6 still count
        self.assertEqual(sum(h.rate_ok("tenant-a", now=early_next) for _ in range(8)), 0)
        later = base + 3600 + 3000                       # 50 minutes in: only a sixth of the previous hour counts
        self.assertEqual(sum(h.rate_ok("tenant-a", now=later) for _ in range(8)), 5)

    def test_alarm_not_in_alarm_state_is_skipped(self):
        self.alarms["sre2-dev-tenant-a-storefront-latency-p99"] = {"StateValue": "OK"}
        self.assertEqual(h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99")))["results"], ["not_alarming"])
        self.assertEqual(self.calls, [])

    def test_metric_symptom_counts_breaching_points(self):
        class CW:
            def get_metric_data(self, **kw):
                return {"MetricDataResults": [{"Id": "m", "Values": [100.0, 800.0, 900.0, 200.0]}]}
        with mock.patch.object(h, "client", lambda n: CW()):
            s = REAL_SYMPTOM({"ComparisonOperator": "GreaterThanThreshold", "Threshold": 750.0, "Namespace": "N", "MetricName": "M",
                              "Period": 60, "ExtendedStatistic": "p99"})
        self.assertEqual((s["datapoints"], s["breaching"], s["max"]), (4, 2, 900.0))

    def test_second_alarm_of_the_same_incident_is_correlated(self):
        def slow(token, inv, trigger, timeout_s):        # first investigation is still running when the next alarm arrives
            self.calls.append((inv, trigger))
            return {"status": "ok", "result": {"status": "running"}}
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000+0000", time.gmtime())
        with mock.patch.object(h, "call_supervisor", slow):
            h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99", ts=now)))
            first = next(iter(self.inv.items.values()))
            first["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            out = h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-error-rate", ts=now), alarm_event("sre2-dev-tenant-b-storefront-error-rate", ts=now)))
        self.assertEqual(out["results"], ["correlated", "running"], "tenant-a correlated; tenant-b is a different tenant")
        self.assertEqual(first["related_alarms"], ["sre2-dev-tenant-a-storefront-error-rate"])

    def test_finished_investigation_still_correlates(self):
        h.handler(sqs(alarm_event("sre2-dev-tenant-a-inventory-latency-p99")))
        first = next(iter(self.inv.items.values()))
        first.update(status="concluded", status_created="concluded#x", created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        self.assertEqual(h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99")))["results"], ["correlated"])

    def test_busy_slot_requeues_with_delay(self):
        replies = [{"result": {"status": "rejected", "terminal_reason": "concurrency", "retryable": True}}, {"result": {"status": "concluded"}}]

        def call(token, inv, trigger, timeout_s):
            self.calls.append(inv)
            return replies.pop(0)
        with mock.patch.object(h, "call_supervisor", call):
            out = h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99")))
            self.assertEqual(out["results"], ["requeued"])
            self.assertTrue(self.sent[0]["retry"])
            out = h.handler(sqs(self.sent[0]))
        self.assertEqual(out["results"], ["concluded"])
        self.assertEqual(self.calls[0], self.calls[1], "same investigation id")

    def test_supervisor_failure_leaves_record_queued(self):
        def boom(*a):
            raise TimeoutError()
        with mock.patch.object(h, "call_supervisor", boom):
            out = h.handler(sqs(alarm_event("sre2-dev-tenant-a-storefront-latency-p99")))
        self.assertEqual(out["results"], ["dispatch_failed"])
        self.assertEqual(next(iter(self.inv.items.values()))["status"], "queued")

    def test_sweeper_retries_queued_once_then_rejects(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))
        self.inv.items[("tenant-a", "inv-q1")] = {"tenant_id": "tenant-a", "investigation_id": "inv-q1", "status": "queued", "created_at": old,
                                                 "status_created": f"queued#{old}", "dispatch_attempts": 1,
                                                 "trigger": {"alarm_name": "sre2-dev-tenant-a-x", "incident_start": old}}
        self.assertEqual(h.sweep()["retried"], 1)
        self.assertTrue(self.sent[0]["retry"])
        self.assertEqual(h.sweep()["retried"], 0, "only one retry")
        very_old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 2000))
        self.inv.items[("tenant-a", "inv-q1")]["created_at"] = very_old
        self.assertEqual(h.sweep()["timed_out"], 1)
        self.assertEqual((self.inv.items[("tenant-a", "inv-q1")]["status"], self.inv.items[("tenant-a", "inv-q1")]["terminal_reason"]), ("rejected", "concurrency"))

    def test_sweeper_times_out_stalled_running(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1000))
        self.inv.items[("tenant-b", "inv-r1")] = {"tenant_id": "tenant-b", "investigation_id": "inv-r1", "status": "running", "created_at": old,
                                                 "started_at": old, "status_created": f"running#{old}"}
        self.assertEqual(h.sweep()["timed_out"], 1)
        self.assertEqual(self.inv.items[("tenant-b", "inv-r1")]["terminal_reason"], "wall_clock")


if __name__ == "__main__":
    unittest.main()
