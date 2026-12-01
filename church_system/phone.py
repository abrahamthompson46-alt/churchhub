"""Phone normalization for storage and duplicate checks."""

from __future__ import annotations

import re


def normalize_phone_storage(value: str | None) -> str:
    """
    Strip formatting for storage (spaces, parentheses, slashes, dashes).

    Example: ``(053) 790/1885`` → ``0537901885``.
    """
    if not value:
        return ""
    return re.sub(r"\D", "", str(value).strip())