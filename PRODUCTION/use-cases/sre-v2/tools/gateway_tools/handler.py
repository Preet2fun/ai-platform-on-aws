"""Tools Lambda (C23): the only reader of tenant telemetry. Invoked by the AgentCore Gateway Lambda target.

The Gateway passes the tool arguments as the event and the tool name in
context.client_context.custom["bedrockAgentCoreToolName"] as "<target>___<tool>". tenant_id in the arguments
was written by the request interceptor from the validated token and checked by Cedar; this function validates
everything again. One audit line per call; errors use the closed error set of the contract.
"""
import hashlib
import json
import time
import uuid

from impl import TOOLS
from validate import ToolError, check

MAX_BYTES = 60000


def tool_name(context):
    try:
        name = context.client_context.custom["bedrockAgentCoreToolName"]
    except Exception:
        name = ""
    return name.split("___", 1)[-1]


def handler(event, context):
    started = time.time()
    tool = tool_name(context) or (event or {}).pop("__tool", "")   # __tool: direct invocation in tests only
    args = dict(event or {})
    rc = args.get("request_context") if isinstance(args.get("request_context"), dict) else {}
    ctx = {"request_id": str(rc.get("request_id") or uuid.uuid4()), "agent": rc.get("caller_agent"), "investigation_id": rc.get("investigation_id")}
    audit = {"audit": "tool_call", "tool": tool, "request_id": ctx["request_id"], "agent": ctx["agent"], "investigation_id": ctx["investigation_id"],
             "tenant": args.get("tenant_id"), "args_hash": hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()[:16]}
    try:
        tenant, clean = check(tool, args)
        out = TOOLS[tool](tenant, clean, ctx)
        meta = out.pop("_meta", None)
        body = json.dumps(out, default=str)
        if len(body) > MAX_BYTES:
            raise ToolError("result_too_large", "result exceeds the size limit; narrow the window or lower the limit")
        audit.update(outcome="ok", rows=(out.get("page") or {}).get("returned"), bytes=len(body), meta=meta)
        return out
    except ToolError as e:
        audit.update(outcome=e.code)
        return e.as_dict()
    except Exception as e:  # never leak internals
        audit.update(outcome="upstream_error", exception=type(e).__name__)
        return {"error": {"code": "upstream_error", "message": "the data source failed; try again", "retryable": True}}
    finally:
        audit["duration_ms"] = int((time.time() - started) * 1000)
        print(json.dumps(audit, default=str))
