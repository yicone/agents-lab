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
    ("assignment", re.compile(r'(?i)\b(token|api[_-]?key|secret|password|passwd|authorization|cookie)("?\s*[=:]\s*"?)[^\s"\x27,;`]+')),
    ("long_hex", re.compile(r"\b[A-Fa-f0-9]{40,}\b")),
    ("long_base64", re.compile(r"\b[A-Za-z0-9+/]{48,}={0,2}")),
]
_ENTROPY = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
# Only recognized directory vocabulary certifies a path exemption. Unknown
# names remain eligible for scanning, regardless of their length or entropy.
_PATH_WORDS = frozenset("""
    workspace local project archive notes backup quick brown fox jumps over lazy
    dog trading agents internationalization configuration management application
    controller workflow dispatcher ensure cloud function mode container set callback
""".split())
_READABLE_WORD = re.compile(r"(?:[a-z]+|[A-Z][a-z]+)(?:[A-Z][a-z]+)*\Z")
_HASH = re.compile(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})\Z")


def _entropy(value):
    size = len(value)
    return -sum((count / size) * math.log2(count / size) for count in Counter(value).values())


def _readable_word(value):
    # Alternating random case can match camelCase syntax; readable words have
    # longer lowercase runs rather than a capital every other character.
    return (_READABLE_WORD.fullmatch(value) is not None
            and sum(char.isupper() for char in value) * 3 <= len(value))


def _directory_word(value):
    if not _readable_word(value):
        return False
    # Recognize compounds (including CamelCase) without accepting arbitrary
    # lowercase strings as words. No token-length threshold is involved.
    value = value.lower()
    ends = {0}
    for end in range(1, len(value) + 1):
        if any(start in ends and value[start:end] in _PATH_WORDS
               for start in range(max(0, end - max(map(len, _PATH_WORDS))), end)):
            ends.add(end)
    return len(value) in ends


def _local_path(value):
    # Certify every component, so readable neighbours cannot hide a token.
    parts = value.strip("/").split("/")
    if len(parts) < 2:
        return False
    for part in parts:
        # Bare numeric components are ambiguous base64, except ISO dates.
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", part):
            continue
        words = re.split("[-_]", part)
        if not any(_directory_word(word) for word in words):
            return False
        for word in words:
            if re.fullmatch(r"[0-9]{1,8}", word):
                continue
            if not _directory_word(word):
                return False
    return True


def _slash_identifiers(value):
    # Two or more camelCase/PascalCase identifiers, with no base64 suffix.
    identifier = r"(?:[a-z]+(?:[A-Z][a-z]+)+|(?:[A-Z][a-z]+){2,})"
    return (re.fullmatch(identifier + r"(?:/" + identifier + r")+", value) is not None
            and all(_readable_word(part) for part in value.split("/")))


def scan(text):
    findings = []
    for line_number, line in enumerate(text.splitlines(), 1):
        for rule, pattern in _PATTERNS + [("high_entropy", _ENTROPY)]:
            for match in pattern.finditer(line):
                value = match.group()
                if rule in ("long_hex", "long_base64", "high_entropy") and _HASH.fullmatch(value):
                    continue
                if rule == "assignment":
                    rhs = re.split(r"[=:]", value, maxsplit=1)[1].strip()
                    # Strip only surrounding Markdown/argument delimiters;
                    # text appended to a placeholder must still be reported.
                    rhs = rhs.lstrip('`"\x27([{').rstrip('`"\x27)]}')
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
