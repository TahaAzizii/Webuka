"""Shared validation helpers for numeric configuration and delays."""
from __future__ import annotations


def finite_number(value: object, name: str) -> float:
    """Return a finite float or raise a stable ValueError for invalid inputs."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    try:
        normalized = float(value)
    except (OverflowError, ValueError):
        raise ValueError(f"{name} must be a finite number") from None
    if normalized != normalized or normalized in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number")
    return normalized
