"""Composable message predicates backed by the native Rust runtime.

Only composition of user-defined predicates remains in Python because those
callbacks must execute in the interpreter that owns them.
"""
from __future__ import annotations

import inspect
from typing import Any, Callable

from ._native import NativeRegexFilter, evaluate_message_filter


def _native(message: Any, kind: str, *values: str, case_sensitive: bool = False) -> bool:
    return evaluate_message_filter(message, kind, list(values), case_sensitive)


def is_text(message: Any) -> bool:
    return _native(message, "is_text")


def is_command(message: Any) -> bool:
    return _native(message, "is_command")


def command(*names: str) -> Callable[[Any], bool]:
    allowed = tuple(name.lstrip("/") for name in names)
    return lambda message: _native(message, "command", *allowed)


def contains(value: str, *, case_sensitive: bool = False) -> Callable[[Any], bool]:
    if not isinstance(value, str):
        raise TypeError("contains value must be a string")
    return lambda message: _native(message, "contains", value, case_sensitive=case_sensitive)


def regex(pattern: str, flags: int = 0) -> Callable[[Any], bool]:
    """Compile a linear-time Rust regex.

    Uses Rust's regex syntax (no look-around or backreferences). Unsupported
    Python-only flags are rejected instead of being silently ignored.
    """
    return NativeRegexFilter(pattern, flags)


def sender(*sender_ids: str) -> Callable[[Any], bool]:
    return lambda message: _native(message, "sender", *sender_ids)


def chat(*chat_ids: str) -> Callable[[Any], bool]:
    return lambda message: _native(message, "chat", *chat_ids)


def chat_type(*types: str) -> Callable[[Any], bool]:
    return lambda message: _native(message, "chat_type", *types)


def private(message: Any) -> bool:
    return _native(message, "private")


def group(message: Any) -> bool:
    return _native(message, "group")


def channel(message: Any) -> bool:
    return _native(message, "channel")


def has_file(message: Any) -> bool:
    return _native(message, "has_file")


def is_media(message: Any) -> bool:
    return _native(message, "is_media")


def is_sticker(message: Any) -> bool:
    return _native(message, "is_sticker")


def is_poll(message: Any) -> bool:
    return _native(message, "is_poll")


def is_contact(message: Any) -> bool:
    return _native(message, "is_contact")


def is_location(message: Any) -> bool:
    return _native(message, "is_location")


def is_reply(message: Any) -> bool:
    return _native(message, "is_reply")


def is_forwarded(message: Any) -> bool:
    return _native(message, "is_forwarded")


def all_of(*predicates: Callable[[Any], Any]) -> Callable[[Any], Any]:
    async def combined(message: Any) -> bool:
        for predicate in predicates:
            result = predicate(message)
            if inspect.isawaitable(result):
                result = await result
            if not result:
                return False
        return True
    return combined


def any_of(*predicates: Callable[[Any], Any]) -> Callable[[Any], Any]:
    async def combined(message: Any) -> bool:
        for predicate in predicates:
            result = predicate(message)
            if inspect.isawaitable(result):
                result = await result
            if result:
                return True
        return False
    return combined


def not_(predicate: Callable[[Any], Any]) -> Callable[[Any], Any]:
    async def combined(message: Any) -> bool:
        result = predicate(message)
        if inspect.isawaitable(result):
            result = await result
        return not result
    return combined
