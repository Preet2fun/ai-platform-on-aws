"""Code-owned decisions of the investigator (agent-system.md section 5). The model proposes; this module decides.
Evidence strength is 1 (weak) to 3 (strong), as accepted by the specialists."""

CATEGORIES = ("bad_deploy", "dependency_failure", "resource_exhaustion", "bad_config", "queue_backlog", "traffic_spike",
              "noisy_neighbor", "unhealthy_targets", "unknown")


# Which tools can refute a hypothesis of each category (code-owned domain knowledge). "No change recorded" from the
# change ledger or ECS events does not contradict a cause that does not involve a change (for example a slow
# dependency or a traffic spike), so those refutations are not counted for such categories. Runbooks are reference
# text and never count toward or against confirmation.
ALL_TOOLS = ("metrics", "logs", "traces", "changes", "events", "alarm_context")
REFUTING_TOOLS = {
    "bad_deploy": ALL_TOOLS, "bad_config": ALL_TOOLS, "unhealthy_targets": ALL_TOOLS, "queue_backlog": ALL_TOOLS,
    "dependency_failure": ("metrics", "logs", "traces", "alarm_context"),
    "traffic_spike": ("metrics", "logs", "traces", "alarm_context"),
    "noisy_neighbor": ("metrics", "logs", "traces", "alarm_context"),
    "resource_exhaustion": ("metrics", "logs", "traces", "events", "alarm_context"),
    "unknown": ALL_TOOLS,
}


# Causes that are a change must be backed by a record of that change (D33): a supporting item from the change ledger or
# ECS events. Logs and traces can show the symptom of a bad deploy and a bad setting alike; only the ledger tells them apart.
CHANGE_ANCHORED = {"bad_deploy": ("changes", "events"), "bad_config": ("changes",), "unhealthy_targets": ("changes", "events")}


def counted(evidence, category):
    """Evidence that counts for a hypothesis of this category."""
    refuters = REFUTING_TOOLS.get(category, ALL_TOOLS)
    return [e for e in evidence if e["tool"] != "runbooks" and (e["supports"] != "refutes" or e["tool"] in refuters)]


def assess(hypothesis_id, evidence, category=None):
    """Status of one hypothesis from its own evidence.
    confirmed:    supporting items of strength >= 2 from at least two different tools, at least one of strength 3,
                  at least twice as many strong (3) supporting items as strong refuting items, and a positive net score.
                  One mislabelled refutation no longer vetoes an otherwise well-supported cause (D30).
    rejected:     a refuting item of strength 3 and no supporting item of strength 3.
    inconclusive: evidence exists but meets neither rule.
    investigating: no evidence yet."""
    mine = counted([e for e in evidence if e["hypothesis_id"] == hypothesis_id], category)
    sup = [e for e in mine if e["supports"] == "supports" and e["strength"] >= 2]
    strong_ref = [e for e in mine if e["supports"] == "refutes" and e["strength"] == 3]
    strong_sup = [e for e in sup if e["strength"] == 3]
    score = sum(e["strength"] for e in sup) - sum(e["strength"] for e in mine if e["supports"] == "refutes")
    if not mine:
        return "investigating", 0
    anchors = CHANGE_ANCHORED.get(category)
    anchored = not anchors or any(e["tool"] in anchors for e in sup)
    if len({e["tool"] for e in sup}) >= 2 and strong_sup and len(strong_sup) >= 2 * len(strong_ref) and score > 0 and anchored:
        return "confirmed", score
    if strong_ref and not strong_sup:
        return "rejected", score
    return "inconclusive", score


def decide(hypotheses, evidence):
    """Apply assess() to every hypothesis. Returns (updated hypotheses, root cause id or None, abstention reason or None).
    One confirmed hypothesis concludes. Several confirmed with different categories is conflicting evidence;
    several with the same category conclude on the highest score."""
    out, confirmed = [], []
    for h in hypotheses:
        status, score = assess(h["hypothesis_id"], evidence, h.get("category"))
        ids = [e["evidence_id"] for e in evidence if e["hypothesis_id"] == h["hypothesis_id"]]
        h2 = {**h, "status": status, "evidence_ids": ids, "confidence": confidence(status, score)}
        if status == "rejected":
            h2["rejection_reason"] = "strong refuting evidence"
        out.append(h2)
        if status == "confirmed" and h["category"] != "unknown":   # "unknown" is not a root cause: nothing abnormal found
            confirmed.append((score, h2))
    if not confirmed:
        return out, None, "insufficient_evidence"
    if len({h["category"] for _, h in confirmed}) > 1:
        return out, None, "conflicting_evidence"
    return out, max(confirmed, key=lambda x: x[0])[1]["hypothesis_id"], None


def confidence(status, score):
    if status == "confirmed":
        return round(min(0.95, 0.6 + 0.05 * max(0, score - 5)), 2)
    if status == "rejected":
        return 0.05
    return round(max(0.1, min(0.5, 0.1 + 0.05 * max(0, score))), 2)
