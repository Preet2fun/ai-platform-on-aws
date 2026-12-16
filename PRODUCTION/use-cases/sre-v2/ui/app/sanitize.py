"""Model output is untrusted (ui-and-bff.md section 4). The BFF removes every channel that could carry data out of the page:
external URLs, markdown links and images, HTML tags, and invisible or direction-changing characters. The browser then renders the
result as plain text (textContent). References to evidence (E1) and hypotheses (H1) stay as text and are linked inside the page only."""
from __future__ import annotations
import re
from decimal import Decimal

LINK_REMOVED = "[link removed]"
_SCHEMES = r"(?:https?|ftps?|sftp|data|javascript|vbscript|file|mailto|tel|wss?|blob|about|gopher|ldaps?|smb|ssh|git)"
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|!\[[^\]]*\]\[[^\]]*\]")
_MD_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")
_URL = re.compile(
    rf"(?i)(?:\b{_SCHEMES}:[^\s<>\"'`)\]]*|\bwww\.[^\s<>\"'`)\]]+|(?<![\w.:/])//[\w-]+(?:\.[\w-]+)+[^\s<>\"'`)\]]*)"
)
_HTML_TAG = re.compile(r"</?[A-Za-z!][^>]*>?")
_HIDDEN = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")


class Counter:
    def __init__(self) -> None:
        self.links_removed = 0
        self.html_removed = 0


def sanitize_text(text: str, counter: Counter | None = None) -> str:
    counter = counter or Counter()
    text = _HIDDEN.sub("", text)
    text, n = _MD_IMAGE.subn(LINK_REMOVED, text); counter.links_removed += n
    text, n = _MD_LINK.subn(LINK_REMOVED, text); counter.links_removed += n
    text, n = _URL.subn(LINK_REMOVED, text); counter.links_removed += n
    text, n = _HTML_TAG.subn("", text); counter.html_removed += n
    return text


def sanitize_tree(value, counter: Counter):
    """Sanitize every string in a JSON-like structure and turn DynamoDB Decimals into numbers."""
    if isinstance(value, str):
        return sanitize_text(value, counter)
    if isinstance(value, dict):
        return {str(k): sanitize_tree(v, counter) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_tree(v, counter) for v in value]
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


_TOP_LEVEL = ("investigation_id", "trigger", "status", "terminal_reason", "created_at", "started_at", "ended_at",
              "hypotheses", "evidence", "conclusion", "proposals", "usage", "versions")


def public_record(item: dict, role: str, counter: Counter) -> dict:
    """Turn a stored investigations item into what the UI may see. Allow-list of fields; tenant id, TTL and storage keys never leave."""
    record = dict(item.get("record") or {})
    for key in ("investigation_id", "status", "terminal_reason", "created_at", "started_at", "ended_at", "phase"):
        if item.get(key) is not None:
            record[key] = item[key]            # top-level attributes are the current ones (conditional status writes)
    if "trigger" not in record:
        trig = {"type": item.get("trigger_type") or "on_demand"}
        if item.get("alarm_name"):
            trig["alarm_name"] = item["alarm_name"]
        record["trigger"] = trig
    if "usage" not in record and item.get("usage") is not None:
        record["usage"] = item["usage"]
    if "versions" not in record and item.get("versions") is not None:
        record["versions"] = item["versions"]
    out = {k: record[k] for k in _TOP_LEVEL + ("phase",) if k in record}
    # the contract fixes these two constants; a proposal that breaks them is withheld, not shown
    safe, withheld = [], 0
    for p in out.get("proposals") or []:
        if isinstance(p, dict) and p.get("requires_human_approval") is True and p.get("executed") is False:
            safe.append(p)
        else:
            withheld += 1
    if "proposals" in out:
        out["proposals"] = safe
    if withheld:
        out["proposals_withheld"] = withheld
    out = sanitize_tree(out, counter)
    trig = out.get("trigger")
    if isinstance(trig, dict) and role != "tenant-admin":
        trig.pop("requested_by_sub", None)
    if role != "tenant-admin" and isinstance(out.get("usage"), dict):
        out["usage"].pop("cost_usd_estimate", None)
    return out


def summary_row(item: dict, role: str, counter: Counter) -> dict:
    full = public_record(item, role, counter)
    concl = full.get("conclusion") or {}
    trig = full.get("trigger") or {}
    return {k: v for k, v in {
        "investigation_id": full.get("investigation_id"), "status": full.get("status"), "terminal_reason": full.get("terminal_reason"),
        "phase": full.get("phase"), "trigger_type": trig.get("type"), "alarm_name": trig.get("alarm_name"), "question": trig.get("question"),
        "created_at": full.get("created_at"), "ended_at": full.get("ended_at"),
        "outcome": concl.get("outcome"), "summary": concl.get("summary"),
    }.items() if v is not None}
