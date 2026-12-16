"""Replay harness (evaluation-and-quality.md section 7): stands in for the Gateway and answers tool calls from a capture.
match_key = sha256 of the tool plus canonical arguments, with absolute times rewritten relative to the alarm time."""
from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone

TIME_KEYS = {"end_time", "start_time", "time", "since", "until"}


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def _rewrite(value, alarm: datetime):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in TIME_KEYS and isinstance(v, str):
                try:
                    out[k] = {"rel_s": int((_parse(v) - alarm).total_seconds())}
                    continue
                except ValueError:
                    pass
            out[k] = _rewrite(v, alarm)
        return out
    if isinstance(value, list):
        return [_rewrite(v, alarm) for v in value]
    return value


def match_key(tool: str, arguments: dict, alarm_time: str) -> str:
    canon = json.dumps({"tool": tool, "arguments": _rewrite(arguments, _parse(alarm_time))}, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canon.encode()).hexdigest()


class ReplayHarness:
    def __init__(self, capture: dict):
        if not capture.get("redaction", {}).get("applied"):
            raise ValueError("capture is not redacted; refusing to use it")
        self.tenant_id = capture["tenant_id"]
        self.alarm_time = capture["alarm_time"]
        self._by_key: dict[str, list[dict]] = {}
        for c in sorted(capture["calls"], key=lambda c: c["seq"]):
            self._by_key.setdefault(c["match_key"], []).append(c)
        self._used: dict[str, int] = {}
        self.misses: list[dict] = []
        self.calls: list[dict] = []

    def call(self, tool: str, arguments: dict) -> dict:
        """Return the recorded response, or a structured replay miss. Repeated identical calls walk the recorded list, then repeat the last."""
        key = match_key(tool, arguments, self.alarm_time)
        recorded = self._by_key.get(key)
        self.calls.append({"tool": tool, "arguments": arguments, "match_key": key})
        if not recorded:
            self.misses.append({"tool": tool, "arguments": arguments})
            return {"error": {"code": "not_found", "message": "no recorded response", "retryable": False, "replay_miss": True}}
        i = min(self._used.get(key, 0), len(recorded) - 1)
        self._used[key] = i + 1
        rec = recorded[i]
        return {"error": rec["error"]} if rec.get("error") else rec["response"]
