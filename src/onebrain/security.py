"""Security primitives: sensitivity hierarchy, provenance gating, secret redaction, and bind policy."""

from __future__ import annotations

import ipaddress
import re

SENSITIVITY_ORDER: dict[str, int] = {
    "normal": 0,
    "private": 1,
    "confidential": 2,
}

VALID_ORIGINS: frozenset[str] = frozenset({"owner", "agent", "untrusted", "cron"})
PROMOTION_BLOCKED_ORIGINS: frozenset[str] = frozenset({"untrusted", "cron"})

_SENSITIVITY_ANNOTATION_RE = re.compile(
    r"<!--\s*sensitivity:\s*(normal|private|confidential)\s*-->",
    re.IGNORECASE,
)

# Secret patterns to scrub from inbox / logs / memory snapshots
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-\.=]{16,}"),
    re.compile(
        r"(?i)(?:api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.]{12,}['\"]?"
    ),
)

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def normalize_sensitivity(level: str) -> str:
    lvl = level.strip().lower()
    if lvl not in SENSITIVITY_ORDER:
        raise ValueError(
            f"Invalid sensitivity '{level}'. Expected one of: normal, private, confidential"
        )
    return lvl


def sensitivity_allowed(item_level: str, max_level: str) -> bool:
    return (
        SENSITIVITY_ORDER[normalize_sensitivity(item_level)]
        <= SENSITIVITY_ORDER[normalize_sensitivity(max_level)]
    )


def normalize_origin(origin: str) -> str:
    val = origin.strip().lower()
    if val not in VALID_ORIGINS:
        raise ValueError(f"Invalid origin '{origin}'. Expected one of: {sorted(VALID_ORIGINS)}")
    return val


def filter_markdown_by_sensitivity(text: str, max_sensitivity: str) -> str:
    """Filter Markdown lines carrying trailing `<!-- sensitivity: ... -->` annotations."""
    max_lvl = normalize_sensitivity(max_sensitivity)
    kept: list[str] = []
    for line in text.splitlines():
        match = _SENSITIVITY_ANNOTATION_RE.search(line)
        line_lvl = match.group(1).lower() if match else "normal"
        if sensitivity_allowed(line_lvl, max_lvl):
            kept.append(line)
    return "\n".join(kept)


def scrub_secrets(text: str) -> str:
    """Redact common API keys, bearer tokens, and credentials from text."""
    if not text:
        return text
    found_tokens: set[str] = set()
    scrubbed = text
    for pat in _SECRET_PATTERNS:
        for match in pat.finditer(scrubbed):
            matched_str = match.group(0)
            if len(matched_str) >= 16:
                found_tokens.add(matched_str)
        scrubbed = pat.sub("[REDACTED]", scrubbed)
    # Second pass: mask any learned literal secret repeated elsewhere in prose
    for token in sorted(found_tokens, key=len, reverse=True):
        if token in scrubbed:
            scrubbed = scrubbed.replace(token, "[REDACTED]")
    return scrubbed


def is_loopback_host(host: str) -> bool:
    h = host.strip().lower()
    if h in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def is_loop_guarded(headers: dict[str, str] | None) -> bool:
    if not headers:
        return False
    for k, v in headers.items():
        if k.lower() == "x-onebrain-loop-guard" and str(v).strip().lower() in {"1", "true", "yes"}:
            return True
    return False
