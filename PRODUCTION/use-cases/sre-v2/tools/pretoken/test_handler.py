import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("TENANTS_TABLE", "t")
import handler as h  # noqa: E402

REG = [
    {"tenant_id": "tenant-a", "idp_name": "COGNITO", "status": "active", "machine_client_id": "mA", "agent_clients": {"agTA": "telemetry", "agCA": "change"},
     "group_map": {"tenant-a-viewer": "viewer", "tenant-a-operator": "operator", "tenant-a-admin": "tenant-admin"}},
    {"tenant_id": "tenant-b", "idp_name": "Okta", "status": "active", "machine_client_id": "mB",
     "group_map": {"sre-viewers": "viewer", "sre-ops": "operator"}},
    {"tenant_id": "tenant-c", "idp_name": "Entra", "status": "suspended", "machine_client_id": "mC",
     "group_map": {"11111111-aaaa": "tenant-admin"}},
]


def ev(source="TokenGeneration_Authentication", client="ui", attrs=None, groups=None):
    return {"triggerSource": source, "callerContext": {"clientId": client},
            "request": {"userAttributes": attrs or {}, "groupConfiguration": {"groupsToOverride": groups or []}}}


class ResolveTests(unittest.TestCase):
    def test_native_operator(self):
        self.assertEqual(h.resolve(ev(groups=["tenant-a-operator"]), REG), ("tenant-a", "operator"))

    def test_native_highest_role_wins(self):
        self.assertEqual(h.resolve(ev(groups=["tenant-a-viewer", "tenant-a-admin"]), REG), ("tenant-a", "tenant-admin"))

    def test_native_no_group_denied(self):
        with self.assertRaises(PermissionError):
            h.resolve(ev(groups=[]), REG)

    def test_native_unmapped_group_denied(self):
        with self.assertRaises(PermissionError):
            h.resolve(ev(groups=["something-else"]), REG)

    def test_okta_groups_mapped(self):
        a = {"identities": json.dumps([{"providerName": "Okta"}]), "custom:groups": "sre-ops, other"}
        self.assertEqual(h.resolve(ev(attrs=a), REG), ("tenant-b", "operator"))

    def test_okta_json_groups(self):
        a = {"identities": json.dumps([{"providerName": "Okta"}]), "custom:groups": json.dumps(["sre-viewers"])}
        self.assertEqual(h.resolve(ev(attrs=a), REG), ("tenant-b", "viewer"))

    def test_federated_without_mapped_group_denied(self):
        a = {"identities": json.dumps([{"providerName": "Okta"}]), "custom:groups": "random"}
        with self.assertRaises(PermissionError):
            h.resolve(ev(attrs=a), REG)

    def test_unknown_provider_denied(self):
        a = {"identities": json.dumps([{"providerName": "Evil"}]), "custom:groups": "sre-ops"}
        with self.assertRaises(PermissionError):
            h.resolve(ev(attrs=a), REG)

    def test_idp_cannot_assert_another_tenants_group(self):
        # Okta user claiming a native tenant-a group name must not become tenant-a
        a = {"identities": json.dumps([{"providerName": "Okta"}]), "custom:groups": "tenant-a-admin"}
        with self.assertRaises(PermissionError):
            h.resolve(ev(attrs=a), REG)

    def test_suspended_tenant_denied(self):
        a = {"identities": json.dumps([{"providerName": "Entra"}]), "custom:groups": "11111111-aaaa"}
        with self.assertRaises(PermissionError):
            h.resolve(ev(attrs=a), REG)

    def test_machine_client(self):
        self.assertEqual(h.resolve(ev(source="TokenGeneration_ClientCredentials", client="mB"), REG), ("tenant-b", "trigger"))

    def test_agent_client(self):
        e = {"triggerSource": "TokenGeneration_ClientCredentials", "callerContext": {"clientId": "agTA"}, "request": {}}
        self.assertEqual(h.resolve_full(e, REG), ("tenant-a", "agent", "telemetry"))

    def test_agent_claim_added(self):
        e = {"triggerSource": "TokenGeneration_ClientCredentials", "callerContext": {"clientId": "agCA"}, "request": {}}
        h._cache.update(at=9e18, items=REG)
        try:
            out = h.handler(e, None)
        finally:
            h._cache.update(at=0.0, items=[])
        self.assertEqual(out["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["claimsToAddOrOverride"],
                         {"tenant_id": "tenant-a", "role": "agent", "agent": "change"})

    def test_handler_every_path_returns_claims(self):
        """Regression: every resolve_full branch must return three values (platform branch broke sign-in once)."""
        events = [{"triggerSource": "TokenGeneration_Authentication", "callerContext": {"clientId": "ui"},
                   "request": {"userAttributes": {}, "groupConfiguration": {"groupsToOverride": ["platform"]}}},
                  {"triggerSource": "TokenGeneration_ClientCredentials", "callerContext": {"clientId": "mA"}, "request": {}},
                  {"triggerSource": "TokenGeneration_ClientCredentials", "callerContext": {"clientId": "agTA"}, "request": {}}]
        h._cache.update(at=9e18, items=REG)
        try:
            for e in events:
                claims = h.handler(e, None)["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["claimsToAddOrOverride"]
                self.assertIn("tenant_id", claims)
        finally:
            h._cache.update(at=0.0, items=[])

    def test_agent_client_invalid_agent_denied(self):
        reg = [{"tenant_id": "x", "idp_name": "none", "status": "active", "agent_clients": {"agX": "supervisor"}}]
        e = {"triggerSource": "TokenGeneration_ClientCredentials", "callerContext": {"clientId": "agX"}, "request": {}}
        with self.assertRaises(PermissionError):
            h.resolve_full(e, reg)

    def test_machine_unknown_client_denied(self):
        with self.assertRaises(PermissionError):
            h.resolve(ev(source="TokenGeneration_ClientCredentials", client="nope"), REG)

    def test_machine_suspended_denied(self):
        with self.assertRaises(PermissionError):
            h.resolve(ev(source="TokenGeneration_ClientCredentials", client="mC"), REG)

    def test_eval_client_role(self):
        reg = REG + [{"tenant_id": "eval", "idp_name": "none", "status": "active", "machine_client_id": "mE", "machine_role": "eval"}]
        self.assertEqual(h.resolve(ev(source="TokenGeneration_ClientCredentials", client="mE"), reg), ("eval", "eval"))

    def test_invalid_machine_role_denied(self):
        reg = [{"tenant_id": "x", "idp_name": "none", "status": "active", "machine_client_id": "mX", "machine_role": "platform-operator"}]
        with self.assertRaises(PermissionError):
            h.resolve(ev(source="TokenGeneration_ClientCredentials", client="mX"), reg)

    def test_platform_group(self):
        self.assertEqual(h.resolve(ev(groups=["platform"]), REG), ("_platform", "platform-operator"))

    def test_duplicate_registry_rows_denied(self):
        dup = REG + [dict(REG[0])]
        with self.assertRaises(PermissionError):
            h.resolve(ev(groups=["tenant-a-viewer"]), dup)


class HandlerTests(unittest.TestCase):
    def test_response_shape(self):
        h._cache.update(at=10**12, items=REG)
        out = h.handler(ev(groups=["tenant-a-viewer"]), None)
        c = out["response"]["claimsAndScopeOverrideDetails"]
        self.assertEqual(c["accessTokenGeneration"]["claimsToAddOrOverride"], {"tenant_id": "tenant-a", "role": "viewer"})
        self.assertEqual(c["idTokenGeneration"]["claimsToAddOrOverride"], {"tenant_id": "tenant-a", "role": "viewer"})

    def test_handler_fails_closed(self):
        h._cache.update(at=10**12, items=REG)
        with self.assertRaises(PermissionError):
            h.handler(ev(groups=[]), None)


if __name__ == "__main__":
    unittest.main()
