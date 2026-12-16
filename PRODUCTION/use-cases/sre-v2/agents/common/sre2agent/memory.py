"""Long-term memory wrapper (memory-system.md section 5). Every call is bound to the verified tenant.
recall(tenant, inv, trigger)  -> (episodes block marked untrusted, flag or None)
remember(tenant, inv, trigger, result) -> writes one structured record for a concluded run
Disabled when MEMORY_ID is not set: recall returns no episodes and no flag, remember does nothing.
The AgentCore Memory backend is added in Day 8 part 3 (see docs/DECISIONS.md)."""
import os

MAX_EPISODES = 5


def enabled():
    return bool(os.environ.get("MEMORY_ID"))


def recall(tenant, inv, trigger):
    if not enabled():
        return {"untrusted_content": True, "episodes": []}, None
    return {"untrusted_content": True, "episodes": []}, "memory_unavailable"


def remember(tenant, inv, trigger, result):
    return None
