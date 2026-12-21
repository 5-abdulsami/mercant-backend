"""Helpers for user-supplied search terms."""

from __future__ import annotations


def contains_pattern(term: str) -> str:
    """``%term%`` for (I)LIKE with ``escape='\'``, treating % and _ in input literally."""
    escaped = term.strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escaped}%"
