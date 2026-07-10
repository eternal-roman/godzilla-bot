"""Shared security helpers (constant-time compares, bind checks)."""

from __future__ import annotations

import hmac


def tokens_equal(provided: str | None, expected: str | None) -> bool:
    """Constant-time equality for auth tokens.

    Unequal lengths return False (do not raise). Empty expected is never a match.
    """
    p = (provided or "").encode("utf-8")
    e = (expected or "").encode("utf-8")
    if not e or len(p) != len(e):
        return False
    return hmac.compare_digest(p, e)


def is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower()
    return h in ("127.0.0.1", "localhost", "::1")
