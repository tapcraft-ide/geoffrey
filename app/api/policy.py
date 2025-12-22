"""Command policy enforcement and redaction helpers."""
from __future__ import annotations

import re
from typing import Iterable


DENYLIST = [
    r"rm\s+-rf\s+/",
    r"kubectl\s+delete\s+namespace\s+",
    r"\s+-A\s+.*(apply|delete|patch|replace)",
    r"-n\s+(kube-system|kube-public|kube-node-lease)",
    r"kubectl\s+create\s+clusterrolebinding",
    r"secrets?\s+get\s+-o\s+jsonpath=.*",
]

REDACTION_KEYS = re.compile(r"token|password|secret|key|aws_access|ghp_", re.IGNORECASE)
REDACTION_VALUE = re.compile(r"([A-Za-z0-9_\-/]{16,})")


def is_command_allowed(cmd: str) -> bool:
    for pattern in DENYLIST:
        if re.search(pattern, cmd):
            return False
    return True


def redact(text: str) -> str:
    redacted = text
    for key_match in REDACTION_KEYS.finditer(text):
        start = max(0, key_match.start() - 40)
        end = min(len(text), key_match.end() + 80)
        snippet = text[start:end]
        redacted_snippet = REDACTION_VALUE.sub(lambda _: "\u2022\u2022\u2022", snippet)
        redacted = redacted.replace(snippet, redacted_snippet)
    return redacted
