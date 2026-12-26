"""Mask credentials before document text leaves the server. This hides them in
responses only: the stored file and the database still contain them."""
import re

PATTERNS = [
    # "tokenClientSecret: abc", "client_secret=abc", '"password": "abc"'
    re.compile(
        r"""((?:client[_ ]?secret|secret|password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token)"""
        r"""\\?["']?\s*[:=|]\s*\\?["']?)(?!\{\{)[^\s"'\\,;&<>]{6,}""",
        re.IGNORECASE,
    ),
    re.compile(r"\b((?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"()\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"),  # JWT
]


def redact(text: str) -> str:
    for pattern in PATTERNS:
        text = pattern.sub(r"\1[hidden]", text)
    return text
