"""Strict counts for source-pinned Brain experiment and failure memories.

A boolean is not a request, a float is not a completed attempt and textual
numbers are not trusted evidence. Malformed counts must never reserve or
exclude an otherwise executable candidate. Producer-side schemas must still
emit JSON integers; this reader does not grant execution authority.
"""
from __future__ import annotations


def trusted_count(value: object, *, maximum: int = 10000) -> int:
    """Return a bounded nonnegative JSON integer, never a coerced value."""
    if type(value) is not int or value <= 0:
        return 0
    return min(value, maximum)
