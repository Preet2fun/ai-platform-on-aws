"""Investigator agent: one LangGraph graph per investigation (agent-system.md sections 1, 5 and 10).

    triage -> hypothesize -> gather -> evaluate --(confirmed or rounds/budget used up)--> conclude -> propose -> END
                  ^                       |
                  +------(refine)---------+

triage      code-owned first look: the change agent reads the alarm and recent changes, the telemetry agent reads
            service health. Evidence id hypothesis H0 (context, never a root cause).
hypothesize the model proposes up to 4 hypotheses and up to 6 evidence requests (round 2 refines with the evidence).
gather      code fans the requests out to the specialists in parallel and renumbers their evidence (E1, E2, ...).
evaluate    rules.decide() applies the confirmation rule. The model never decides the outcome.
conclude    concluded only when the rule confirmed one root cause; the model writes the summary and timeline,
            code sets outcome, confidence and root cause. Otherwise abstained with the rule's reason.
propose     the proposal agent drafts a fix for a concluded run (data only; requires human approval).
"""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, TypedDict
from langgraph.graph import END, StateGraph
from . import a2a, core, rules

SERVICES = ("storefront", "inventory", "worker")
MAX_ROUNDS = 2
MAX_HYPOTHESES = 4
MAX_REQUESTS = 6
FANOUT = 2  # Sonnet 4.6 global quota is 10 requests per minute in this account
SPECIALIST_TOKENS = 80000
SPECIALIST_TOOLS = {"telemetry": 6, "change": 5}
SPECIALIST_TASK = {"telemetry": "gather_evidence", "change": "collect_changes"}
EVIDENCE_CONTEXT_CHARS = 9000
HERE = os.path.dirname(os.path.abspath(__file__))


def prompt():
    path = os.environ.get("PROMPT_PATH") or os.path.join(HERE, "..", "..", "investigator", "prompt", "system.md")
    return open(path).read()


PLAN_TOOL = {"toolSpec": {"name": "submit_plan", "description": "Submit hypotheses and the evidence requests that would confirm or refute them.",
                          "inputSchema": {"json": {"type": "object", "required": ["hypotheses", "requests"], "properties": {
                              "hypotheses": {"type": "array", "maxItems": MAX_HYPOTHESES, "items": {"type": "object", "required": ["hypothesis_id", "statement", "category"],
                                             "properties": {"hypothesis_id": {"type": "string", "pattern": "^H[1-9]$"}, "statement": {"type": "string", "maxLength": 300},
                                                            "category": {"type": "string", "enum": list(rules.CATEGORIES)},
                                                            "service": {"type": "string", "enum": list(SERVICES)}}}},
                              "requests": {"type": "array", "maxItems": MAX_REQUESTS, "items": {"type": "object", "required": ["hypothesis_id", "agent", "question"],
                                           "properties": {"hypothesis_id": {"type": "string", "pattern": "^H[1-9]$"}, "agent": {"type": "string", "enum": ["telemetry", "change"]},
                                                          "question": {"type": "string", "maxLength": 500}, "service": {"type": "string", "enum": list(SERVICES)},
                                                          "lookback_minutes": {"type": "integer", "minimum": 5, "maximum": 360}}}}}}}}}
CONCLUDE_TOOL = {"toolSpec": {"name": "submit_conclusion", "description": "Summarize the confirmed root cause from the cited evidence only.",
                              "inputSchema": {"json": {"type": "object", "required": ["summary", "timeline", "limitations"], "properties": {
                                  "summary": {"type": "string", "maxLength": 900},
                                  "timeline": {"type": "array", "maxItems": 8, "items": {"type": "object", "required": ["event", "evidence_ids"],
                                               "properties": {"time": {"type": "string", "maxLength": 40}, "event": {"type": "string", "maxLength": 200},
                                                              "evidence_ids": {"type": "array", "items": {"type": "string"}}}}},
                                  "limitations": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 200}}}}}}}


class State(TypedDict, total=False):
    seed: Dict[str, Any]
    round: int
    hypotheses: List[Dict[str, Any]]
    requests: List[Dict[str, Any]]
    evidence: List[Dict[str, Any]]
    notes: List[str]
    root: Optional[str]
    abstain_reason: Optional[str]
    conclusion: Optional[Dict[str, Any]]
    proposals: List[Dict[str, Any]]


def check_payload(p):
    if not isinstance(p, dict) or set(p) - {"trigger", "memory"}:
        raise core.AgentError("schema_violation", "payload has unknown fields")
    t = p.get("trigger") or {}
    if t.get("type") not in ("alarm", "on_demand"):
        raise core.AgentError("schema_violation", "trigger.type must be alarm or on_demand")
    if t.get("service") is not None and t["service"] not in SERVICES:
        raise core.AgentError("schema_violation", "service is not a workload service")
    if t["type"] == "alarm" and not re.match(r"^[A-Za-z0-9._-]{1,200}$", str(t.get("alarm_name", ""))):
        raise core.AgentError("schema_violation", "alarm_name is invalid")
    if t["type"] == "on_demand" and not (isinstance(t.get("question"), str) and 1 <= len(t["question"].strip()) <= 600):
        raise core.AgentError("schema_violation", "question must be 1 to 600 characters")
    if not 5 <= int(t.get("lookback_minutes", 60)) <= 360:
        raise core.AgentError("schema_violation", "lookback_minutes must be 5 to 360")
    sym = t.get("symptom")
    if sym is not None and (not isinstance(sym, dict) or set(sym) - {"datapoints", "breaching", "max", "threshold", "minutes"}
                            or not all(isinstance(sym.get(k), (int, float)) for k in ("datapoints", "breaching"))):
        raise core.AgentError("schema_violation", "symptom is invalid")
    if t.get("incident_start") is not None:
        try:
            age = time.time() - _ts(t["incident_start"])
        except ValueError:
            raise core.AgentError("schema_violation", "incident_start must be an ISO time")
        if not -300 <= age <= 6 * 3600:
            raise core.AgentError("schema_violation", "incident_start must be within the last 6 hours")
    return p


PRE_INCIDENT_MINUTES = 10


def _ts(iso):
    return datetime.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()


def window_minutes(seed, requested=None):
    """Lookback for specialist questions. With an incident start: from PRE_INCIDENT_MINUTES before it until now,
    so earlier, already-resolved incidents stay out of the evidence. Without one: the requested or seed lookback."""
    if seed.get("incident_start"):
        return int(max(15, min(360, (time.time() - _ts(seed["incident_start"])) / 60 + PRE_INCIDENT_MINUTES + 1)))
    return int(requested or seed.get("lookback_minutes", 60))


def _clean(text, n):
    return " ".join(str(text).replace("tenant_id", "tenant").split())[:n]


def evidence_digest(evidence):
    """Bounded, marked-untrusted view of the evidence for the model (agent-system.md section 3)."""
    rows = [{"evidence_id": e["evidence_id"], "hypothesis_id": e["hypothesis_id"], "tool": e["tool"], "supports": e["supports"],
             "strength": e["strength"], "observation": e["observation"][:400]} for e in evidence]
    text = json.dumps(rows)
    while len(text) > EVIDENCE_CONTEXT_CHARS and rows:
        rows.pop(0)
        text = json.dumps(rows)
    return {"untrusted_content": True, "evidence": rows}


def build(caller_token, inv, br, budget, checkpointer=None, call=a2a.call):
    """call(to, body, token, timeout_s) is injectable for tests."""

    def fan_out(state, reqs):
        """Run evidence requests in parallel; append renumbered evidence; return (evidence, notes)."""
        evidence, notes = list(state.get("evidence") or []), list(state.get("notes") or [])

        def one(rq):
            agent = rq["agent"]
            left = budget.remaining_s() - 20
            if left < 30 or budget.tokens_left < SPECIALIST_TOKENS // 4:
                return rq, {"status": "error", "error": {"code": "budget_exceeded", "message": "not enough budget left"}, "usage": {}}
            payload = {"hypothesis_id": rq["hypothesis_id"], "question": _clean(rq["question"], 600),
                       "window": {"lookback_minutes": window_minutes(state["seed"], rq.get("lookback_minutes"))}}
            if rq.get("service"):
                payload["service"] = rq["service"]
            h = next((x for x in state.get("hypotheses") or [] if x["hypothesis_id"] == rq["hypothesis_id"]), None)
            if h:
                payload["category"], payload["statement"] = h["category"], _clean(h["statement"], 300)
                payload["alternatives"] = [_clean(x["statement"], 300) for x in state.get("hypotheses") or []
                                           if x["hypothesis_id"] != h["hypothesis_id"] and x.get("status") != "rejected"][:3]
            body = a2a.request(agent, SPECIALIST_TASK[agent], payload, inv,
                               min(150000, int(left * 1000)), min(SPECIALIST_TOKENS, budget.tokens_left), SPECIALIST_TOOLS[agent])
            return rq, call(agent, body, caller_token, min(170, left))

        with ThreadPoolExecutor(max_workers=FANOUT) as pool:
            replies = list(pool.map(one, reqs))
        for rq, rep in replies:
            budget.spend_usage(rep.get("usage"))
            tag = f"{rq['agent']} for {rq['hypothesis_id']}"
            if rep.get("status") == "ok":
                for e in (rep.get("result") or {}).get("evidence") or []:
                    if e.get("hypothesis_id") != rq["hypothesis_id"]:
                        continue
                    evidence.append({**e, "evidence_id": f"E{len(evidence) + 1}"})
            elif rep.get("status") == "abstained":
                notes.append(f"{tag}: abstained ({rep.get('reason')}): " + "; ".join(rep.get("missing_evidence") or [])[:200])
            else:
                err = rep.get("error") or {}
                notes.append(f"{tag}: unavailable ({err.get('code')})")
                core.log("specialist_error", investigation_id=inv, agent=rq["agent"], code=err.get("code"), message=err.get("message"))
        return evidence[:120], notes[-20:]

    def triage(state):
        s = state["seed"]
        lb, svc = window_minutes(s), s.get("service")
        since = f" The incident started at {s['incident_start']}; describe what changed shortly before and after that time." if s.get("incident_start") else ""
        what = f"alarm {s['alarm_name']}" if s["type"] == "alarm" else "the operator's question: " + _clean(s.get("question", ""), 300)
        reqs = [{"hypothesis_id": "H0", "agent": "change", "lookback_minutes": lb if s.get("incident_start") else max(lb, 120), "service": svc,
                 "question": f"Context for {what}. What is the alarm state and history (if an alarm is named), and what changed "
                             f"(deploys, configuration, scaling, task stops, health checks) for any service in the window?{since}"},
                {"hypothesis_id": "H0", "agent": "telemetry", "lookback_minutes": lb, "service": svc,
                 "question": f"Context for {what}. Summarize health of {svc or 'storefront, inventory and worker'}: latency p99, error rate, "
                             "request count, and for worker the queue depth and oldest message age. Note when anything changed." + since}]
        reqs = [{k: v for k, v in r.items() if v is not None} for r in reqs]
        evidence, notes = fan_out(state, reqs)
        return {"evidence": evidence, "notes": notes, "round": 0, "hypotheses": []}

    def hypothesize(state):
        rnd = state.get("round", 0) + 1
        existing = state.get("hypotheses") or []
        user = {"seed": {k: v for k, v in state["seed"].items() if k not in ("question", "memory")}, "operator_question": state["seed"].get("question"),
                "round": rnd, "max_rounds": MAX_ROUNDS, "existing_hypotheses": existing,
                "evidence_so_far": evidence_digest(state.get("evidence") or []), "specialist_notes": state.get("notes") or [],
                "past_episodes": state["seed"].get("memory") or {"untrusted_content": True, "episodes": []}}
        messages = [{"role": "user", "content": [{"text": json.dumps(user, default=str)}]}]
        r = br.converse(budget, prompt(), messages, tools=[PLAN_TOOL], tool_choice={"tool": {"name": "submit_plan"}}, max_tokens=1800, temperature=0.2)
        use = next((c["toolUse"] for c in r["output"]["message"].get("content", []) if "toolUse" in c), None) or {}
        plan = use.get("input") or {}
        hyps = {h["hypothesis_id"]: h for h in existing}
        for h in (plan.get("hypotheses") or [])[:MAX_HYPOTHESES]:
            if not re.match(r"^H[1-9]$", str(h.get("hypothesis_id", ""))) or h.get("category") not in rules.CATEGORIES:
                continue
            if any(x["category"] == h["category"] and x["hypothesis_id"] != h["hypothesis_id"] for x in hyps.values()):
                continue                                    # one hypothesis per category (code-owned)
            hyps[h["hypothesis_id"]] = {"hypothesis_id": h["hypothesis_id"], "statement": _clean(h.get("statement", ""), 300) or "unstated",
                                        "category": h["category"], "status": "investigating", "confidence": 0.1, "evidence_ids": [],
                                        **({"service": h["service"]} if h.get("service") in SERVICES else {})}
        hyps = dict(list(hyps.items())[:MAX_HYPOTHESES + 2])
        reqs = []
        for q in (plan.get("requests") or [])[:MAX_REQUESTS]:
            if q.get("hypothesis_id") in hyps and q.get("agent") in ("telemetry", "change") and str(q.get("question", "")).strip():
                reqs.append({"hypothesis_id": q["hypothesis_id"], "agent": q["agent"], "question": q["question"],
                             **({"service": q["service"]} if q.get("service") in SERVICES else {}),
                             **({"lookback_minutes": int(q["lookback_minutes"])} if isinstance(q.get("lookback_minutes"), int) and 5 <= q["lookback_minutes"] <= 360 else {})})
        core.log("plan", investigation_id=inv, round=rnd, hypotheses=len(hyps), requests=len(reqs))
        return {"round": rnd, "hypotheses": list(hyps.values()), "requests": reqs}

    def gather(state):
        evidence, notes = fan_out(state, state.get("requests") or [])
        return {"evidence": evidence, "notes": notes, "requests": []}

    def evaluate(state):
        hyps, root, reason = rules.decide(state.get("hypotheses") or [], state.get("evidence") or [])
        core.log("evaluate", investigation_id=inv, round=state.get("round"), root=root, reason=reason,
                 statuses={h["hypothesis_id"]: h["status"] for h in hyps})
        return {"hypotheses": hyps, "root": root, "abstain_reason": reason}

    def after_evaluate(state):
        if state.get("root"):
            return "conclude"
        if state.get("abstain_reason") == "conflicting_evidence" and state.get("round", 0) >= MAX_ROUNDS:
            return "conclude"
        if state.get("round", 0) < MAX_ROUNDS and budget.remaining_s() > 150 and budget.tokens_left > 3 * SPECIALIST_TOKENS:
            return "hypothesize"
        return "conclude"

    def conclude(state):
        hyps, evidence, root = state.get("hypotheses") or [], state.get("evidence") or [], state.get("root")
        limitations = [n[:200] for n in (state.get("notes") or [])][:3]
        if not root:
            lead = sorted((h for h in hyps if h["status"] != "rejected"), key=lambda h: -h["confidence"])[:2]
            reason = state.get("abstain_reason") or "insufficient_evidence"
            if budget.remaining_s() <= 150 or budget.tokens_left <= 3 * SPECIALIST_TOKENS:
                reason = "budget_exhausted" if reason == "insufficient_evidence" and state.get("round", 0) < MAX_ROUNDS else reason
            summary = "No hypothesis met the confirmation rule (two supporting items from two tools, one strong, no strong refutation)."
            if lead:
                summary += " Leading: " + "; ".join(f"{h['hypothesis_id']} {h['statement'][:120]} ({h['status']})" for h in lead)
            return {"conclusion": {"outcome": "abstained", "root_cause_hypothesis_id": None, "summary": summary[:900], "confidence": 0.0,
                                   "timeline": [], "abstention_reason": reason, "limitations": limitations or ["see hypotheses"]}}
        h = next(x for x in hyps if x["hypothesis_id"] == root)
        cited = [e for e in evidence if e["hypothesis_id"] in (root, "H0")]
        user = {"confirmed_hypothesis": h, "evidence": evidence_digest(cited)["evidence"], "untrusted_content": True}
        r = br.converse(budget, prompt(), [{"role": "user", "content": [{"text": json.dumps(user)}]}], tools=[CONCLUDE_TOOL],
                        tool_choice={"tool": {"name": "submit_conclusion"}}, max_tokens=1200, temperature=0.0)
        use = next((c["toolUse"] for c in r["output"]["message"].get("content", []) if "toolUse" in c), None) or {}
        d = use.get("input") or {}
        known = {e["evidence_id"] for e in cited}
        timeline = [{"time": _clean(t.get("time", ""), 40), "event": _clean(t.get("event", ""), 200),
                     "evidence_ids": [i for i in (t.get("evidence_ids") or []) if i in known]} for t in (d.get("timeline") or [])[:8] if t.get("event")]
        return {"conclusion": {"outcome": "concluded", "root_cause_hypothesis_id": root, "summary": _clean(d.get("summary") or h["statement"], 900),
                               "confidence": h["confidence"], "timeline": timeline,
                               "limitations": [_clean(x, 200) for x in (d.get("limitations") or [])][:5] + limitations[:2] or ["none recorded"]}}

    def propose(state):
        c = state.get("conclusion") or {}
        if c.get("outcome") != "concluded":
            return {"proposals": []}
        h = next(x for x in state["hypotheses"] if x["hypothesis_id"] == c["root_cause_hypothesis_id"])
        ev = [{k: e[k] for k in ("evidence_id", "tool", "observation", "supports", "strength")} for e in state["evidence"]
              if e["hypothesis_id"] == h["hypothesis_id"] and e["supports"] == "supports"][:8]
        payload = {"conclusion": {"hypothesis_id": h["hypothesis_id"], "category": h["category"], "statement": h["statement"],
                                  **({"service": h["service"]} if h.get("service") else {})}, "evidence": ev}
        left = budget.remaining_s() - 10
        if left < 25:
            return {"proposals": [], "notes": (state.get("notes") or []) + ["proposal skipped: deadline"]}
        body = a2a.request("proposal", "propose_fix", payload, inv, min(90000, int(left * 1000)), min(20000, max(0, budget.tokens_left)), 0)
        rep = call("proposal", body, caller_token, min(100, left))
        budget.spend_usage(rep.get("usage"))
        if rep.get("status") == "ok" and (rep.get("result") or {}).get("proposal"):
            return {"proposals": [rep["result"]["proposal"]]}
        return {"proposals": [], "notes": (state.get("notes") or []) + [f"proposal unavailable ({(rep.get('error') or {}).get('code')})"]}

    g = StateGraph(State)
    for name, fn in (("triage", triage), ("hypothesize", hypothesize), ("gather", gather), ("evaluate", evaluate),
                     ("conclude", conclude), ("propose", propose)):
        g.add_node(name, fn)
    g.set_entry_point("triage")
    g.add_edge("triage", "hypothesize")
    g.add_edge("hypothesize", "gather")
    g.add_edge("gather", "evaluate")
    g.add_conditional_edges("evaluate", after_evaluate, {"hypothesize": "hypothesize", "conclude": "conclude"})
    g.add_edge("conclude", "propose")
    g.add_edge("propose", END)
    return g.compile(checkpointer=checkpointer)


def symptom_absent(trigger):
    """Code-owned gate (R-32): the trigger read the alarm's own metric. With enough datapoints and none breaching,
    there is no symptom to explain, so the investigation abstains without calling a model."""
    s = trigger.get("symptom") or {}
    return trigger.get("type") == "alarm" and int(s.get("datapoints", 0)) >= 3 and int(s.get("breaching", 1)) == 0


def handler(req, headers):
    claims = core.claims_from_headers(headers)
    tenant = claims["tenant_id"]
    req = core.check_request(req, ("start_investigation",))
    if req["from_agent"] != "supervisor":
        raise core.AgentError("policy_denied", "only the supervisor starts an investigation")
    p = check_payload(req["payload"])
    budget = core.Budget(req["budget"]["tokens_remaining"], req["budget"]["tool_calls_remaining"], req["deadline_ms"], 60)
    br = core.Bedrock(os.environ.get("MODEL_ID", "global.anthropic.claude-sonnet-4-6"))
    caller = headers["authorization"].split(" ", 1)[1]
    graph = build(caller, req["investigation_id"], br, budget, core.checkpointer(tenant, req["investigation_id"]))
    seed = {**p["trigger"], "memory": p.get("memory")}
    if symptom_absent(seed):
        s = seed["symptom"]
        core.log("symptom_absent", tenant=tenant, investigation_id=req["investigation_id"], symptom=s)
        conclusion = {"outcome": "abstained", "root_cause_hypothesis_id": None, "confidence": 0.0, "timeline": [], "abstention_reason": "insufficient_evidence",
                      "summary": f"The alarm's own metric did not breach its threshold in the last {s.get('minutes', 15)} minutes "
                                 f"({s.get('datapoints')} datapoints, maximum {s.get('max')}, threshold {s.get('threshold')}). There is no symptom to explain.",
                      "limitations": ["symptom gate: alarm metric not breaching"]}
        return core.response(req, {"hypotheses": [], "evidence": [], "conclusion": conclusion, "proposals": [], "notes": ["symptom_absent"], "rounds": 0}, 0.0, budget)
    with core.span("agent.run", **{"tenant.id": tenant, "investigation.id": req["investigation_id"]}):
        try:
            state = graph.invoke({"seed": seed}, config={"configurable": {"thread_id": core.thread_id(tenant, req["investigation_id"], req["message_id"])},
                                                         "recursion_limit": 20})
        except core.AgentError as e:
            core.log("run_error", tenant=tenant, investigation_id=req["investigation_id"], code=e.code, usage=budget.as_dict())
            if e.code in ("budget_exceeded", "timeout"):
                return core.abstention(req, "budget_exhausted", [e.message], budget)
            return core.error(req, e, budget)
    result = {"hypotheses": state.get("hypotheses") or [], "evidence": state.get("evidence") or [], "conclusion": state["conclusion"],
              "proposals": state.get("proposals") or [], "notes": state.get("notes") or [], "rounds": state.get("round", 0)}
    core.log("run_done", tenant=tenant, investigation_id=req["investigation_id"], outcome=state["conclusion"]["outcome"],
             root=state["conclusion"].get("root_cause_hypothesis_id"), evidence=len(result["evidence"]), usage=budget.as_dict())
    return core.response(req, result, state["conclusion"]["confidence"], budget)
