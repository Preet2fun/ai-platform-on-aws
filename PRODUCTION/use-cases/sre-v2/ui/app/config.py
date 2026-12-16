"""BFF settings, read once from the environment. No secrets: the UI app client is public (PKCE) and AWS access uses the task role."""
from __future__ import annotations
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    env: str = "dev"
    region: str = "us-east-1"
    public_base_url: str = "https://example.invalid"   # the UI CloudFront name; redirect URIs and origin checks use this, never the Host header
    cognito_domain: str = ""                            # <prefix>.auth.<region>.amazoncognito.com
    issuer: str = ""
    ui_client_id: str = ""
    sessions_table: str = "sessions"
    investigations_table: str = "investigations"
    chat_table: str = "chat"
    tenants_table: str = "tenants"
    guard_table: str = "guard"
    tenant_data_role_arn: str = ""
    supervisor_runtime_arn: str = ""                    # ARN of the supervisor runtime; the invocation URL is built from it. Empty means the investigation API is off
    supervisor_url: str = ""                            # optional full invocation URL (overrides the ARN, used in tests)
    supervisor_tasks: tuple = ("start_investigation",)  # tasks the deployed supervisor accepts today; follow-up chat and cancel are added when Day 8 ships them
    followup_timeout_s: float = 120.0                  # follow-ups run in a background thread, so they may exceed the CloudFront limit
    supervisor_timeout_s: float = 25.0                  # for quick calls (cancel)
    start_timeout_s: float = 660.0                      # a whole investigation runs inside this call (the supervisor deadline is 9 minutes)
    idle_timeout_s: int = 30 * 60
    absolute_timeout_s: int = 8 * 3600
    login_ttl_s: int = 600
    max_body_bytes: int = 16 * 1024
    sse_max_seconds: int = 300
    sse_poll_seconds: float = 3.0
    sse_max_per_session: int = 2
    sse_max_total: int = 100
    rate_user_per_min: int = 120
    rate_start_user_per_min: int = 6
    rate_start_tenant_per_min: int = 20
    scopes: tuple = field(default=("openid", "email", "profile", "sre-api/investigate:read", "sre-api/investigate:start", "sre-api/investigate:chat", "sre-api/admin:tenant"))

    @property
    def origin(self) -> str:
        return self.public_base_url.rstrip("/")

    @property
    def redirect_uri(self) -> str:
        return f"{self.origin}/auth/callback"

    @property
    def logout_uri(self) -> str:
        return f"{self.origin}/signed-out"

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ
        env = e.get("SRE2_ENV", "dev")
        return cls(
            env=env, region=e.get("AWS_REGION", "us-east-1"),
            public_base_url=e["PUBLIC_BASE_URL"], cognito_domain=e["COGNITO_DOMAIN"], issuer=e["ISSUER_URL"], ui_client_id=e["UI_CLIENT_ID"],
            sessions_table=e["SESSIONS_TABLE"], investigations_table=e["INVESTIGATIONS_TABLE"], chat_table=e["CHAT_TABLE"],
            tenants_table=e["TENANTS_TABLE"], guard_table=e["GUARD_TABLE"], tenant_data_role_arn=e["TENANT_DATA_ROLE_ARN"],
            supervisor_runtime_arn=e.get("SUPERVISOR_RUNTIME_ARN", ""), supervisor_url=e.get("SUPERVISOR_URL", ""),
            supervisor_tasks=tuple(x for x in e.get("SUPERVISOR_TASKS", "start_investigation").split(",") if x),
        )
