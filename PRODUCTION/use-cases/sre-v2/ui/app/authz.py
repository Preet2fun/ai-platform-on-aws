"""Role matrix (identity-and-access.md section 3). The role comes only from the verified token claim stored in the server-side session."""
from __future__ import annotations

RANK = {"viewer": 1, "operator": 2, "tenant-admin": 3}
# action -> minimum role. Cancel has an extra ownership rule for operators (see can_cancel).
ACTIONS = {
    "investigations.list": "viewer",
    "investigations.read": "viewer",
    "events.stream": "viewer",
    "chat.read": "viewer",
    "investigations.start": "operator",
    "chat.send": "operator",
    "investigations.cancel": "operator",
    "usage.read": "tenant-admin",
}


def is_human_role(role: str) -> bool:
    """Machine roles (trigger, eval) and unknown values never get a BFF session."""
    return role in RANK


def allowed(role: str, action: str) -> bool:
    need = ACTIONS.get(action)
    return need is not None and RANK.get(role, 0) >= RANK[need]


def can_cancel(role: str, user_sub: str, requested_by_sub: str | None) -> bool:
    """Operators cancel their own runs; tenant-admins cancel any run in the tenant."""
    if not allowed(role, "investigations.cancel"):
        return False
    if role == "tenant-admin":
        return True
    return bool(requested_by_sub) and requested_by_sub == user_sub


def capabilities(role: str) -> list[str]:
    return sorted(a for a in ACTIONS if allowed(role, a))
