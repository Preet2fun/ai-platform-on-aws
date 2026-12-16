import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
os.environ.update(SRE2_ENV="dev", CHANGES_TABLE="t", CLUSTER_NAME="sre2-dev")
import handler as h  # noqa: E402


def ct(source, name, rp, identity=None, error=None):
    d = {"eventSource": source, "eventName": name, "requestParameters": rp, "eventTime": "2026-12-05T10:00:00Z",
         "eventID": "evt-1", "userIdentity": identity or {"type": "AssumedRole"}}
    if error:
        d["errorCode"] = error
    return {"detail-type": "AWS API Call via CloudTrail", "detail": d, "time": "2026-12-05T10:00:01Z", "id": "eb-1"}


class FakeSsm:
    def get_parameter_history(self, Name, MaxResults):
        return {"Parameters": [{"Version": 2, "Value": "50"}, {"Version": 1, "Value": "2000"}]}


class FakeEcs:
    def describe_services(self, cluster, services):
        return {"services": [{"deployments": [{"status": "PRIMARY", "taskDefinition": "arn:...:task-definition/sre2-dev-storefront:5"},
                                              {"status": "ACTIVE", "taskDefinition": "arn:...:task-definition/sre2-dev-storefront:4"}]}]}


class LedgerTests(unittest.TestCase):
    def setUp(self):
        h._clients.clear()
        h._clients.update(ssm=FakeSsm(), ecs=FakeEcs())

    def test_tenant_config_change(self):
        r = h.normalize(ct("ssm.amazonaws.com", "PutParameter", {"name": "/sre2/dev/tenants/tenant-b/checkout_timeout_ms"}))
        self.assertEqual(r["scope_service"], "tenant-b#storefront")
        self.assertEqual(r["tenant_id"], "tenant-b")
        self.assertEqual((r["before"], r["after"]), ({"checkout_timeout_ms": "2000"}, {"checkout_timeout_ms": "50"}))
        self.assertEqual(r["change_type"], "config")

    def test_unknown_tenant_path_ignored(self):
        self.assertIsNone(h.normalize(ct("ssm.amazonaws.com", "PutParameter", {"name": "/sre2/dev/tenants/evil/x"})))
        self.assertIsNone(h.normalize(ct("ssm.amazonaws.com", "PutParameter", {"name": "/other/app/x"})))

    def test_failed_call_ignored(self):
        self.assertIsNone(h.normalize(ct("ssm.amazonaws.com", "PutParameter", {"name": "/sre2/dev/tenants/tenant-a/catalog_name"}, error="AccessDenied")))

    def test_deploy_marker_with_revisions(self):
        r = h.normalize(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "sre2-dev", "service": "storefront", "taskDefinition": "sre2-dev-storefront:5"}))
        self.assertEqual(r["scope_service"], "_shared#storefront")
        self.assertEqual(r["change_type"], "deploy")
        self.assertIn("sre2-dev-storefront:4 to sre2-dev-storefront:5", r["summary"])
        self.assertNotIn("tenant_id", r)

    def test_scale_change(self):
        r = h.normalize(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "arn:aws:ecs:us-east-1:1:cluster/sre2-dev", "service": "worker", "desiredCount": 0}))
        self.assertEqual((r["change_type"], r["after"]), ("scale", {"desired_count": 0}))

    def test_other_cluster_ignored(self):
        self.assertIsNone(h.normalize(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "someone-else", "service": "x", "desiredCount": 0})))

    def test_target_group_health_check(self):
        r = h.normalize(ct("elasticloadbalancing.amazonaws.com", "ModifyTargetGroup",
                           {"targetGroupArn": "arn:aws:elasticloadbalancing:us-east-1:1:targetgroup/sre2-dev-storefront/abc", "healthCheckPath": "/x"}))
        self.assertEqual((r["scope_service"], r["after"]), ("_shared#storefront", {"healthCheckPath": "/x"}))

    def test_actor_is_role_class_only(self):
        r = h.normalize(ct("ssm.amazonaws.com", "PutParameter", {"name": "/sre2/dev/tenants/tenant-a/catalog_name"},
                           identity={"type": "AssumedRole", "arn": "arn:aws:sts::1:assumed-role/sre2-dev-faults-injector/x"}))
        self.assertEqual(r["actor_role"], "automation")
        self.assertNotIn("fault", str(h.to_ddb(r)).lower())
        cf = h.normalize(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "sre2-dev", "service": "worker", "desiredCount": 1},
                            identity={"type": "AssumedRole", "invokedBy": "cloudformation.amazonaws.com"}))
        self.assertEqual(cf["actor_role"], "deployment-pipeline")

    def test_deployment_state_event(self):
        e = {"detail-type": "ECS Deployment State Change", "id": "e2", "time": "2026-12-05T10:02:00Z",
             "resources": ["arn:aws:ecs:us-east-1:1:service/sre2-dev/storefront"], "detail": {"eventName": "SERVICE_DEPLOYMENT_COMPLETED", "deploymentId": "ecs-svc/1"}}
        r = h.normalize(e)
        self.assertEqual((r["scope_service"], r["change_type"], r["summary"]), ("_shared#storefront", "deploy_state", "storefront deployment completed"))

    def test_idempotent_key(self):
        a = h.normalize(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "sre2-dev", "service": "worker", "desiredCount": 1}))
        b = h.normalize(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "sre2-dev", "service": "worker", "desiredCount": 1}))
        self.assertEqual(a["ts_change"], b["ts_change"])

    def test_handler_duplicate(self):
        class CCF(Exception):
            pass
        ddb = mock.MagicMock()
        ddb.exceptions.ConditionalCheckFailedException = CCF
        ddb.put_item.side_effect = CCF()
        h._clients["dynamodb"] = ddb
        out = h.handler(ct("ecs.amazonaws.com", "UpdateService", {"cluster": "sre2-dev", "service": "worker", "desiredCount": 1}), None)
        self.assertEqual(out, {"stored": False, "duplicate": True})


if __name__ == "__main__":
    unittest.main()
