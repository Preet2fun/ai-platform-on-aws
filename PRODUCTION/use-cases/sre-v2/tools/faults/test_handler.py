import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(__file__)
sys.path.insert(0, HERE)
os.environ.update(SRE2_ENV="dev", GROUNDTRUTH_BUCKET="gt", SCHEDULER_ROLE_ARN="arn:role/s")
import handler as h  # noqa: E402
from catalog import CATALOG  # noqa: E402

SCHEMA = json.load(open(os.path.join(HERE, "..", "..", "contracts", "ground-truth-manifest.schema.json")))
COMMON = json.load(open(os.path.join(HERE, "..", "..", "contracts", "common.schema.json")))


class CCF(Exception):
    pass


def check_manifest(tc, m):
    """Structural check against the schema (required fields, enums, patterns) without external packages."""
    import re
    for k in SCHEMA["required"]:
        tc.assertIn(k, m)
    tc.assertTrue(set(m) <= set(SCHEMA["properties"]), set(m) - set(SCHEMA["properties"]))
    tc.assertRegex(m["run_id"], SCHEMA["properties"]["run_id"]["pattern"])
    tc.assertRegex(m["fault_id"], SCHEMA["properties"]["fault_id"]["pattern"])
    tc.assertRegex(m["tenant_id"], COMMON["$defs"]["tenant_id"]["pattern"])
    tc.assertIn(m["mechanism"]["type"], SCHEMA["properties"]["mechanism"]["properties"]["type"]["enum"])
    tc.assertIn(m["root_cause"]["category"], SCHEMA["properties"]["root_cause"]["properties"]["category"]["enum"])
    tc.assertLessEqual(len(m["root_cause"]["statement"]), 300)
    tc.assertGreaterEqual(len(m["expected_alarms"]), 1)
    tc.assertLessEqual(len(m["must_reject"]), 6)
    for r in m["must_reject"]:
        tc.assertLessEqual(len(r["statement"]), 200)
    tc.assertTrue(re.match(r"^\d{4}-\d\d-\d\dT", m["injected_at"]))


class Fakes:
    def __init__(self):
        self.ddb, self.ecs, self.ssm, self.s3, self.cw, self.elb, self.sch, self.sts = (mock.MagicMock() for _ in range(8))
        self.ddb.exceptions.ConditionalCheckFailedException = CCF
        self.lock = None

        def put_item(TableName, Item, ConditionExpression=None):
            if TableName == h.GUARD_TABLE:
                if ConditionExpression and self.lock is not None:
                    raise CCF()
                self.lock = Item
        self.ddb.put_item.side_effect = put_item
        self.ddb.get_item.side_effect = lambda **k: {"Item": self.lock} if self.lock else {}

        def upd(TableName, Key, UpdateExpression, ExpressionAttributeValues, ExpressionAttributeNames=None):
            # model DynamoDB: reserved words used directly in an expression are rejected
            for word in ("restore", "status", "name", "value"):
                if f" {word} " in f" {UpdateExpression} ":
                    raise ValueError(f"reserved keyword: {word}")
            self.lock["restore"] = ExpressionAttributeValues[":r"]
        self.ddb.update_item.side_effect = upd

        def delete_item(TableName, Key):
            if TableName == h.GUARD_TABLE:
                self.lock = None
        self.ddb.delete_item.side_effect = delete_item
        self.ecs.describe_services.return_value = {"services": [{"taskDefinition": "arn:x:task-definition/sre2-dev-storefront:3", "desiredCount": 1,
                                                                  "runningCount": 1, "networkConfiguration": {"awsvpcConfiguration": {}}}]}
        self.ecs.list_tasks.return_value = {"taskArns": ["t1"]}
        self.ecs.describe_tasks.return_value = {"tasks": [{"startedAt": datetime.now(timezone.utc) - timedelta(hours=1)}]}
        self.ecs.describe_task_definition.return_value = {"taskDefinition": {"family": "sre2-dev-storefront", "containerDefinitions": [{"name": "storefront", "environment": [{"name": "CHECKOUT_EXTRA_WORK_MS", "value": "0"}]}], "cpu": "256", "memory": "512"}}
        self.ecs.register_task_definition.return_value = {"taskDefinition": {"taskDefinitionArn": "arn:x:task-definition/sre2-dev-storefront:4"}}
        self.ecs.run_task.return_value = {"tasks": [{"taskArn": "stress-1"}], "failures": []}
        self.ssm.get_parameter.return_value = {"Parameter": {"Value": "2000"}}
        self.cf = mock.MagicMock()
        self.cf.describe_stack_resource.return_value = {"StackResourceDetail": {"PhysicalResourceId": "arn:x:task-definition/sre2-dev-storefront:3"}}
        self.cw.describe_alarms.return_value = {"MetricAlarms": []}
        self.elb.describe_target_groups.return_value = {"TargetGroups": [{"TargetGroupArn": "tg", "HealthCheckPath": "/healthz"}]}
        self.manifests = {}
        self.s3.put_object.side_effect = lambda Bucket, Key, Body, ContentType: self.manifests.__setitem__(Key, json.loads(Body))
        self.s3.get_object.side_effect = lambda Bucket, Key: {"Body": mock.MagicMock(read=lambda: json.dumps(self.manifests[Key]).encode())}

    def install(self):
        h._clients.clear()
        h._clients.update(dynamodb=self.ddb, ecs=self.ecs, ssm=self.ssm, s3=self.s3, cloudwatch=self.cw, elbv2=self.elb, scheduler=self.sch, sts=self.sts, cloudformation=self.cf)


CTX = mock.MagicMock(invoked_function_arn="arn:lambda:faults")


class FaultTests(unittest.TestCase):
    def setUp(self):
        self.f = Fakes()
        self.f.install()

    def inject(self, **ev):
        return h.handler(dict(action="inject", **ev), CTX)

    def test_every_catalog_fault_builds_a_valid_manifest(self):
        for fid, f in CATALOG.items():
            tenant = "tenant-b" if f["tenant_scoped"] else "all"
            m = h.build_manifest(fid, tenant, dict(f["defaults"]), "run-abc123def456", "2026-12-05T10:00:00Z", "x:1")
            check_manifest(self, m)
            for a in m["expected_alarms"]:
                self.assertTrue(a.startswith("sre2-dev-"), a)

    def test_inject_f06_writes_manifest_before_change_and_schedules_recovery(self):
        order = []
        self.f.s3.put_object.side_effect = lambda **k: (order.append("manifest"), self.f.manifests.__setitem__(k["Key"], json.loads(k["Body"])))
        self.f.ssm.put_parameter.side_effect = lambda **k: order.append("change")
        out = self.inject(fault_id="F-06", tenant="tenant-c")
        self.assertTrue(out["ok"], out)
        self.assertEqual(order[:2], ["manifest", "change"])
        self.assertEqual(self.f.ssm.put_parameter.call_args.kwargs["Value"], "5")
        self.assertEqual(out["expected_alarms"], ["sre2-dev-tenant-c-storefront-error-rate"])
        sched = self.f.sch.create_schedule.call_args.kwargs
        self.assertEqual(json.loads(sched["Target"]["Input"])["action"], "recover")
        self.assertEqual(sched["ActionAfterCompletion"], "DELETE")
        self.assertIsNotNone(self.f.lock)

    def test_one_fault_at_a_time(self):
        self.assertTrue(self.inject(fault_id="F-02")["ok"])
        out = self.inject(fault_id="F-07")
        self.assertFalse(out["ok"])
        self.assertIn("one fault at a time", out["refused"])

    def test_tenant_required_for_tenant_faults(self):
        out = self.inject(fault_id="F-03")
        self.assertFalse(out["ok"])
        self.assertIn("needs a tenant", out["refused"])

    def test_service_level_fault_uses_all(self):
        out = self.inject(fault_id="F-07", tenant="tenant-a")
        self.assertEqual(out["tenant"], "all")
        self.assertEqual(self.f.ecs.update_service.call_args.kwargs, {"cluster": "sre2-dev", "service": "worker", "desiredCount": 0})

    def test_preflight_refuses_when_alarm_active(self):
        self.f.cw.describe_alarms.return_value = {"MetricAlarms": [{"AlarmName": "sre2-dev-tenant-a-storefront-error-rate"}]}
        out = self.inject(fault_id="F-02")
        self.assertFalse(out["ok"])
        self.assertIn("already in ALARM", out["refused"])
        self.assertIsNone(self.f.lock)

    def test_preflight_ignores_platform_alarms(self):
        self.f.cw.describe_alarms.return_value = {"MetricAlarms": [{"AlarmName": "sre2-dev-platform-ledger-errors"}]}
        self.assertTrue(self.inject(fault_id="F-02")["ok"])

    def test_baseline_not_ready(self):
        self.f.ecs.describe_tasks.return_value = {"tasks": [{"startedAt": datetime.now(timezone.utc) - timedelta(seconds=60)}]}
        out = self.inject(fault_id="F-02")
        self.assertIn("baseline not ready", out["refused"])

    def test_env_guard(self):
        with mock.patch.object(h, "ENV", "prod"):
            out = self.inject(fault_id="F-02")
        self.assertIn("only in the dev", out["refused"])

    def test_f01_registers_revision_and_recovers(self):
        out = self.inject(fault_id="F-01", params={"added_latency_ms": 99999})
        env = self.f.ecs.register_task_definition.call_args.kwargs["containerDefinitions"][0]["environment"]
        self.assertIn({"name": "CHECKOUT_EXTRA_WORK_MS", "value": "1500"}, env)   # capped
        self.assertEqual(self.f.manifests[f"manifests/{out['run_id']}.json"]["software_version"], "sre2-dev-storefront:4")
        rec = h.handler({"action": "recover", "run_id": out["run_id"]}, CTX)
        self.assertTrue(rec["recovered"])
        self.assertEqual(self.f.ecs.update_service.call_args.kwargs["taskDefinition"], "arn:x:task-definition/sre2-dev-storefront:3")
        m = self.f.manifests[f"manifests/{out['run_id']}.json"]
        self.assertIn("recovered_at", m["recovery"])
        self.assertIsNone(self.f.lock)
        self.f.sch.delete_schedule.assert_called()

    def test_failed_apply_reverts_and_releases_lock(self):
        self.f.elb.modify_target_group.side_effect = RuntimeError("api down")
        with self.assertRaises(RuntimeError):
            self.inject(fault_id="F-08")
        self.assertIsNone(self.f.lock)

    def test_failure_after_apply_reverts_from_memory(self):
        """Regression: saving the restore state failed after the change was applied (Day 4 live run)."""
        self.f.ddb.update_item.side_effect = RuntimeError("cannot save restore state")
        with self.assertRaises(RuntimeError):
            self.inject(fault_id="F-06", tenant="tenant-c")
        last = self.f.ssm.put_parameter.call_args.kwargs
        self.assertEqual((last["Name"], last["Value"]), ("/sre2/dev/tenants/tenant-c/checkout_timeout_ms", "2000"))
        self.assertIsNone(self.f.lock)

    def test_failure_after_f01_deploy_restores_revision(self):
        self.f.ddb.update_item.side_effect = RuntimeError("cannot save restore state")
        with self.assertRaises(RuntimeError):
            self.inject(fault_id="F-01")
        self.assertEqual(self.f.ecs.update_service.call_args.kwargs["taskDefinition"], "arn:x:task-definition/sre2-dev-storefront:3")

    def test_recover_all_restores_storefront_revision_without_lock(self):
        self.f.ecs.describe_services.return_value = {"services": [{"taskDefinition": "arn:x:task-definition/sre2-dev-storefront:4", "desiredCount": 1}]}
        self.f.ddb.scan.return_value = {"Items": []}
        self.f.ecs.list_tasks.return_value = {"taskArns": []}
        out = h.handler({"action": "recover_all"}, CTX)
        self.assertEqual(out["storefront_restored_to"], "sre2-dev-storefront:3")
        self.f.ecs.update_service.assert_any_call(cluster="sre2-dev", service="storefront", taskDefinition="arn:x:task-definition/sre2-dev-storefront:3")

    def test_recover_wrong_run_id(self):
        out = self.inject(fault_id="F-02")
        rec = h.handler({"action": "recover", "run_id": "run-000000000000"}, CTX)
        self.assertFalse(rec["recovered"])
        self.assertIsNotNone(self.f.lock)

    def test_recover_all_restores_without_lock(self):
        self.f.ddb.scan.return_value = {"Items": [{"flag": {"S": "inventory.delay"}}]}
        self.f.ssm.get_parameter.return_value = {"Parameter": {"Value": "50"}}
        self.f.elb.describe_target_groups.return_value = {"TargetGroups": [{"TargetGroupArn": "tg", "HealthCheckPath": "/broken"}]}
        self.f.ecs.describe_services.return_value = {"services": [{"desiredCount": 0, "taskDefinition": "arn:x:task-definition/sre2-dev-storefront:3"}]}
        self.f.ecs.list_tasks.return_value = {"taskArns": ["stress-1"]}
        out = h.handler({"action": "recover_all"}, CTX)
        self.assertEqual(out["flags_cleared"], 1)
        self.assertEqual(self.f.elb.modify_target_group.call_args.kwargs["HealthCheckPath"], "/healthz")
        self.f.ecs.update_service.assert_called_with(cluster="sre2-dev", service="worker", desiredCount=1)
        self.assertEqual(out["stress_tasks_stopped"], 1)
        self.assertGreaterEqual(self.f.ssm.put_parameter.call_count, 6)

    def test_f05_runs_stress_task_with_bounded_duration(self):
        out = self.inject(fault_id="F-05", max_duration_s=99999)
        env = self.f.ecs.run_task.call_args.kwargs["overrides"]["containerOverrides"][0]["environment"]
        self.assertIn({"name": "DURATION_S", "value": "1200"}, env)
        self.assertEqual(self.f.ecs.run_task.call_args.kwargs["startedBy"], "sre2-faults")


if __name__ == "__main__":
    unittest.main()
