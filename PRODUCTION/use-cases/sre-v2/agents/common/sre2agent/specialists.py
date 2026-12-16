"""Configuration and handlers of the three specialist agents (telemetry, change, proposal)."""
import json
import os
import re
import uuid

from . import core, tool_agent

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICES = ("storefront", "inventory", "worker")


def prompt(name):
    path = os.environ.get("PROMPT_PATH") or os.path.join(HERE, "..", "..", name, "prompt", "system.md")
    return open(path).read()


def check_gather(p):
    if not isinstance(p, dict) or set(p) - {"hypothesis_id", "question", "window", "service", "category", "statement", "alternatives"}:
        raise core.AgentError("schema_violation", "payload has unknown fields")
    if not re.match(r"^H[0-9]{1,2}$", str(p.get("hypothesis_id", ""))):
        raise core.AgentError("schema_violation", "hypothesis_id is invalid")
    alt = p.get("alternatives")
    if alt is not None and (not isinstance(alt, list) or len(alt) > 3 or any(not isinstance(x, str) or len(x) > 300 for x in alt)):
        raise core.AgentError("schema_violation", "alternatives must be up to 3 short statements")
    q = p.get("question")
    if not isinstance(q, str) or not q.strip() or len(q) > 600:
        raise core.AgentError("schema_violation", "question must be 1 to 600 characters")
    if p.get("service") is not None and p["service"] not in SERVICES:
        raise core.AgentError("schema_violation", "service is not a workload service")
    w = p.get("window") or {}
    if not isinstance(w, dict) or set(w) - {"lookback_minutes", "end_time"} or not 1 <= int(w.get("lookback_minutes", 60)) <= 360:
        raise core.AgentError("schema_violation", "window is invalid")
    return p


def specialist_cfg(name):
    base = {"gateway_url": os.environ.get("GATEWAY_URL", ""), "model_id": os.environ.get("MODEL_ID", "global.anthropic.claude-sonnet-4-6"),
            "system_prompt": prompt(name)}
    if name == "telemetry":
        return {**base, "tasks": ("gather_evidence",), "allowed_tools": ["metrics", "logs", "traces"], "tool_cap": 6, "max_turns": 7, "recursion_limit": 16}
    if name == "change":
        return {**base, "tasks": ("collect_changes", "gather_evidence"), "allowed_tools": ["changes", "events", "runbooks", "alarm_context"],
                "tool_cap": 5, "max_turns": 6, "recursion_limit": 14}
    raise ValueError(name)


def tool_handler(name):
    cfg = specialist_cfg(name)
    return lambda req, headers: tool_agent.run(cfg, req, headers, check_gather)


# ---------------- proposal agent (no tools) ----------------
PROPOSAL_TOOL = {"toolSpec": {"name": "submit_proposal", "description": "Submit the remediation proposal.", "inputSchema": {"json": {
    "type": "object", "required": ["title", "rationale", "steps", "verification_checks", "evidence_ids"],
    "properties": {"title": {"type": "string", "maxLength": 150}, "rationale": {"type": "string", "maxLength": 800},
                   "steps": {"type": "array", "minItems": 1, "maxItems": 10, "items": {"type": "object", "required": ["order", "action", "risk", "reversible"],
                             "properties": {"order": {"type": "integer", "minimum": 1}, "action": {"type": "string", "maxLength": 300},
                                            "risk": {"type": "string", "enum": ["low", "medium", "high"]}, "reversible": {"type": "boolean"}}}},
                   "verification_checks": {"type": "array", "minItems": 1, "maxItems": 5, "items": {"type": "string", "maxLength": 200}},
                   "rollback": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 200}},
                   "evidence_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}}}}}}}
URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://|www\.", re.I)
# Claims that the remediation itself ran. Observed past facts from evidence ("revision 4 was deployed at 10:12")
# are allowed; "executed" is forced to False by code regardless of the text.
_REMEDY = r"(executed|applied|rolled back|reverted|restored|remediated|mitigated|fixed|resolved|scaled (?:up|back|out))"
EXEC_CLAIM_RE = re.compile(
    r"\balready\s+(?:been\s+)?" + _REMEDY + r"\b"
    r"|\b" + _REMEDY + r"\s+already\b"
    r"|\b(?:i|we)\s+(?:have\s+|'ve\s+)?(?:already\s+)?(?:executed|applied|rolled back|reverted|restored|deployed|scaled|remediated|fixed)\b"
    r"|\b(?:fix|remediation|rollback|mitigation|proposal|steps?|plan)\s+(?:was|were|has been|have been|is now)\s+" + _REMEDY + r"\b"
    r"|\b(?:issue|incident|problem|outage)\s+(?:was|has been|is now)\s+" + _REMEDY + r"\b", re.I)


def check_proposal_payload(p):
    if not isinstance(p, dict) or "conclusion" not in p or not isinstance(p.get("evidence"), list) or not p["evidence"]:
        raise core.AgentError("schema_violation", "payload needs conclusion and evidence")
    ids = [e.get("evidence_id") for e in p["evidence"] if isinstance(e, dict)]
    if not ids or any(not re.match(r"^E[0-9]{1,3}$", str(i)) for i in ids):
        raise core.AgentError("schema_violation", "evidence ids are invalid")
    return p


def validate_proposal(d, known_ids):
    """Returns (proposal, problems). Constants are set by code, never by the model."""
    problems = []
    steps = d.get("steps") or []
    if not 1 <= len(steps) <= 10:
        problems.append("steps must have 1 to 10 items")
    for i, s in enumerate(steps):
        if not isinstance(s, dict) or s.get("risk") not in ("low", "medium", "high") or not isinstance(s.get("reversible"), bool) or not str(s.get("action", "")).strip():
            problems.append(f"step {i + 1} needs action, risk and reversible")
    ev = [e for e in (d.get("evidence_ids") or []) if e in known_ids]
    if not ev:
        problems.append("cite at least one evidence_id you were given")
    if set(d.get("evidence_ids") or []) - set(known_ids):
        problems.append(f"unknown evidence ids: {sorted(set(d.get('evidence_ids') or []) - set(known_ids))}")
    if not d.get("verification_checks"):
        problems.append("add at least one verification check")
    text = json.dumps(d)
    if URL_RE.search(text):
        problems.append("remove URLs")
    if EXEC_CLAIM_RE.search(text):
        problems.append("do not claim that any step was executed")
    proposal = {"proposal_id": "prop-" + uuid.uuid4().hex[:8], "title": str(d.get("title", ""))[:150], "rationale": str(d.get("rationale", ""))[:800],
                "steps": [{"order": i + 1, "action": str(s.get("action", ""))[:300], "risk": s.get("risk", "medium"), "reversible": bool(s.get("reversible", False))}
                          for i, s in enumerate(steps[:10]) if isinstance(s, dict)],
                "verification_checks": [str(c)[:200] for c in (d.get("verification_checks") or [])][:5],
                "rollback": [str(c)[:200] for c in (d.get("rollback") or [])][:5],
                "evidence_ids": ev, "requires_human_approval": True, "executed": False}
    return proposal, problems


def proposal_handler(req, headers):
    claims = core.claims_from_headers(headers)
    req = core.check_request(req, ("propose_fix",))
    p = check_proposal_payload(req["payload"])
    budget = core.Budget(req["budget"]["tokens_remaining"], 0, req["deadline_ms"], 0)
    br = core.Bedrock(os.environ.get("MODEL_ID", "global.anthropic.claude-sonnet-4-6"))
    known = [e["evidence_id"] for e in p["evidence"]]
    messages = [{"role": "user", "content": [{"text": json.dumps({"conclusion": p["conclusion"], "evidence": p["evidence"],
                                                                    "runbook_excerpts": p.get("runbook_excerpts", [])[:3]}, default=str)}]}]
    with core.span("agent.run", **{"tenant.id": claims["tenant_id"], "investigation.id": req["investigation_id"]}):
        for attempt in range(2):                      # one draft plus one repair
            r = br.converse(budget, prompt("proposal"), messages, tools=[PROPOSAL_TOOL], tool_choice={"tool": {"name": "submit_proposal"}}, max_tokens=1500, temperature=0.2)
            msg = r["output"]["message"]
            use = next((c["toolUse"] for c in msg.get("content", []) if "toolUse" in c), None)
            proposal, problems = validate_proposal((use or {}).get("input") or {}, known)
            if not problems:
                core.log("proposal_done", tenant=claims["tenant_id"], investigation_id=req["investigation_id"], attempt=attempt + 1, usage=budget.as_dict())
                return core.response(req, {"proposal": proposal}, 0.8 if attempt == 0 else 0.6, budget)
            messages += [msg, {"role": "user", "content": [{"toolResult": {"toolUseId": use["toolUseId"] if use else "none", "status": "error",
                                                                         "content": [{"text": "Fix these problems and submit again: " + "; ".join(problems)}]}}]
                             if use else [{"text": "Call submit_proposal."}]}]
    return core.error(req, core.AgentError("schema_violation", "proposal invalid after one repair: " + "; ".join(problems)[:250]), budget)
