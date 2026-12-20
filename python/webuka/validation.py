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



def normalize_commands(value: object) -> set[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
    else:
        raise TypeError("commands must be a string or an iterable of strings")
    normalized: set[str] = set()
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("commands must contain non-empty strings")
        command = item.strip().lstrip("/")
        if not command:
            raise ValueError("commands must contain non-empty command names")
        normalized.add(command)
    return normalized or None


def normalize_event_types(value: object) -> frozenset[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
    else:
        raise TypeError("event_type must be a string or an iterable of strings")
    normalized: set[str] = set()
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("event types must contain non-empty strings")
        normalized.add(item.strip())
    return frozenset(normalized) or None


def optional_nonempty_string(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be None or a non-empty string")
    return value.strip()
