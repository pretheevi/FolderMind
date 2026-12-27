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
    # "Password - abc123": a dash is also ordinary punctuation, so only a value with
    # a digit is hidden, and "Reset password - Verify the user" stays readable
    re.compile(
        r"((?:client[_ ]?secret|secret|password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token)"
        r"\s*[-\u2013\u2014]\s*)(?=\S*\d)[^\s\"',;&<>]{6,}",
        re.IGNORECASE,
    ),
    re.compile(r"\b((?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"()\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"),  # JWT
]

# every pattern needs one of these, and most text has none, so checking is quicker
HINTS = ("secret", "passw", "key", "token", "bearer", "basic", "eyj")


def redact(text: str) -> str:
    folded = text.casefold()
    if not any(hint in folded for hint in HINTS):
        return text
    for pattern in PATTERNS:
        text = pattern.sub(r"\1[hidden]", text)
    return text
