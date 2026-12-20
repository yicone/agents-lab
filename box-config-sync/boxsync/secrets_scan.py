"""Secret findings contain rule, line and digest only; never matched text."""
import hashlib
import math
import re
from collections import Counter

from .instructions import SECRET_PATTERNS

# Specific rules from Board redact, plus its assignment rule. Its broad hex and
# base64 rules are applied separately with the design's explicit SHA exemption.
_PATTERNS = [("instructions_%d" % i, pattern) for i, pattern in enumerate(SECRET_PATTERNS)]
_PATTERNS += [
    ("multica_key", re.compile(r"\bm[a-z]{2}_[A-Za-z0-9_-]{16,}")),
    ("assignment", re.compile(r'(?i)\b(token|api[_-]?key|secret|password|passwd|authorization|cookie)("?\s*[=:]\s*"?)[^\s"\x27,;]+')),
    ("long_hex", re.compile(r"\b[A-Fa-f0-9]{40,}\b")),
    ("long_base64", re.compile(r"\b[A-Za-z0-9+/]{48,}={0,2}")),
]
_ENTROPY = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
# A readable outer path cannot certify an embedded token-shaped run.
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/=]{32,}")
_HASH = re.compile(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})\Z")


def _entropy(value):
    size = len(value)
    return -sum((count / size) * math.log2(count / size) for count in Counter(value).values())


def _local_path(value):
    # Require multiple readable lowercase components, checking each separately:
    # a random token embedded in a path must not inherit a path-wide exemption.
    parts = value.strip("/").split("/")
    # Do not grant an outer separator's exemption to an internal token-sized
    # base64 run, even when that run consists of several readable path segments.
    if _BASE64_RUN.search(value):
        return False
    return (any(mark in value for mark in ("-", "_")) and len(parts) >= 2 and all(
        re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", part)
        and all(re.fullmatch(r"[a-z]{1,16}|[0-9]{1,8}", word) and _entropy(word) <= 3.5
                for word in re.split("[-_]", part))
        for part in parts))


def _slash_identifiers(value):
    # Exactly three CamelCase identifiers; ordinary base64 stays eligible.
    return re.fullmatch(r"(?:[A-Z][a-z]+){2,}/(?:[A-Z][a-z]+){2,}/(?:[A-Z][a-z]+){2,}",
                        value) is not None


def scan(text):
    findings = []
    for line_number, line in enumerate(text.splitlines(), 1):
        for rule, pattern in _PATTERNS + [("high_entropy", _ENTROPY)]:
            for match in pattern.finditer(line):
                value = match.group()
                if rule in ("long_hex", "long_base64", "high_entropy") and _HASH.fullmatch(value):
                    continue
                if rule == "assignment":
                    rhs = re.split(r"[=:]", value, maxsplit=1)[1].strip().strip('"')
                    if re.fullmatch(r"<[^<>\s]+>", rhs):
                        continue
                if rule == "long_base64" and (_local_path(value) or _slash_identifiers(value)):
                    continue
                if rule == "high_entropy" and (_local_path(value) or _slash_identifiers(value)
                                               or _entropy(value) <= 4.5):
                    continue
                findings.append({"rule": rule, "line": line_number,
                                 "finding_id": hashlib.sha256(value.encode()).hexdigest()[:12]})
    return findings


def contains_secret(text):
    return bool(scan(text))
