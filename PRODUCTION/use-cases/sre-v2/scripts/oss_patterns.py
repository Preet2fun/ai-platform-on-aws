"""Patterns for finding identifiers and secrets that must not reach a public repository. Shared by oss_scan.py and build_guide.py.
Generic patterns live here. Names of people, employers and customers live in a private denylist file that is never committed:
one entry per line, case-insensitive, '#' starts a comment. Default location ~/.rootline-oss-denylist.txt, or set OSS_DENYLIST."""
from __future__ import annotations
import os
import re
from pathlib import Path

PATTERNS = {
    # category: (severity, regex)
    "private_key": ("high", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    "aws_access_key": ("high", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    "token": ("high", re.compile(r"\b(?:ghp_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{40,}|xox[baprs]-[0-9A-Za-z-]{10,}|sk-[A-Za-z0-9]{32,})\b")),
    "secret_assignment": ("high", re.compile(r"(?i)\b(?:api[_-]?key|secret|passwd|password|token)\b\s*[:=]\s*['\"][A-Za-z0-9/+=_-]{20,}['\"]")),
    "aws_account_in_arn": ("medium", re.compile(r"arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:(\d{12}):")),
    "aws_account_id": ("medium", re.compile(r"(?<![\d-])\d{12}(?![\d-])")),
    "email": ("medium", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    "local_path": ("medium", re.compile(r"/Users/[A-Za-z0-9._-]+")),
    "cloudfront_domain": ("low", re.compile(r"\b[a-z0-9]{12,14}\.cloudfront\.net\b")),
    "cognito_pool_id": ("low", re.compile(r"\b[a-z]{2}-[a-z]+-\d_[A-Za-z0-9]{9}\b")),
    "okta_org": ("low", re.compile(r"\b[a-z0-9-]+\.okta\.com\b")),
}
ALLOW_VALUES = {"AKIAIOSFODNN7EXAMPLE", "123456789012", "000000000000", "987654321098", "901920570463", "127311923021", "<account-id>", "us-east-1_XXXXXXXXX", "okta.com", "developer.okta.com", "login.okta.com"}
ALLOW_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "users.noreply.github.com", "amazonaws.com", "sns.amazonaws.com", "anthropic.com", "github.com")
ALLOW_EMAIL_USERS = {"no-reply", "noreply", "git", "user", "you", "name"}
ACCOUNT_CONTEXT = re.compile(r"(?i)account|acct|\.dkr\.ecr\.|arn:|aws_account|AccountId|principal")


def load_denylist() -> list[str]:
    p = Path(os.environ.get("OSS_DENYLIST", Path.home() / ".rootline-oss-denylist.txt"))
    if not p.exists():
        return []
    return [l.strip().lower() for l in p.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]


def scan_text(text: str, denylist: list[str] | None = None):
    """Yield (category, severity, value, line_number). Allowed placeholders and example values are skipped."""
    deny = load_denylist() if denylist is None else denylist
    for n, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        for cat, (sev, rx) in PATTERNS.items():
            for m in rx.finditer(line):
                val = m.group(1) if cat == "aws_account_in_arn" else m.group(0)
                if val in ALLOW_VALUES or val.endswith("EXAMPLE"):
                    continue
                if cat == "aws_account_id" and (not ACCOUNT_CONTEXT.search(line) or val in ALLOW_VALUES):
                    continue
                if cat == "email":
                    user, _, dom = val.partition("@")
                    if dom.lower().endswith(ALLOW_EMAIL_DOMAINS) or user.lower() in ALLOW_EMAIL_USERS or dom.endswith((".invalid", ".example")):
                        continue
                if cat == "aws_account_in_arn" and val in ALLOW_VALUES:
                    continue
                yield cat, sev, val, n
        for d in deny:
            if d and d in low:
                yield "denylist", "medium", d, n


def redact(cat: str, val: str) -> str:
    return (val[:4] + "..." + val[-2:]) if cat in ("aws_access_key", "token", "secret_assignment", "private_key") else val
