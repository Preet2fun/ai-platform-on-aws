"""Process entry point: builds the dependencies from the environment. Run with `uvicorn app.server:app`."""
from __future__ import annotations
from .config import Settings
from .main import Deps, create_app
from .oidc import CognitoClient, TokenVerifier
from .sessions import DynamoKV, SessionManager
from .tenant_store import TenantCredentials, TenantStore
from .supervisor_client import SupervisorClient

settings = Settings.from_env()
app = create_app(Deps(
    settings=settings,
    sessions=SessionManager(DynamoKV(settings.sessions_table, settings.region), settings.idle_timeout_s, settings.absolute_timeout_s, settings.login_ttl_s),
    verifier=TokenVerifier(settings), cognito=CognitoClient(settings),
    store=TenantStore(settings, TenantCredentials(settings)), supervisor=SupervisorClient(settings),
))
