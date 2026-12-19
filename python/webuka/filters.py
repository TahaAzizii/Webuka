"""Composable, async-aware message predicates for Webot handlers."""
from __future__ import annotations

import inspect
import re
from typing import Any, Callable


def is_text(message: Any) -> bool:
    return bool(getattr(message, "text", ""))


def is_command(message: Any) -> bool:
    return str(getattr(message, "text", "")).lstrip().startswith("/")


def command(*names: str) -> Callable[[Any], bool]:
    allowed = frozenset(name.lstrip("/") for name in names)

    def predicate(message: Any) -> bool:
        text = str(getattr(message, "text", "")).strip()
        if not text.startswith("/"):
            return False
        parts = text[1:].split(maxsplit=1)
        if not parts:
            return False
        actual = parts[0].split("@", 1)[0]
        return not allowed or actual in allowed

    return predicate


def contains(value: str, *, case_sensitive: bool = False) -> Callable[[Any], bool]:
    needle = value if case_sensitive else value.casefold()

    def predicate(message: Any) -> bool:
        text = str(getattr(message, "text", ""))
        haystack = text if case_sensitive else text.casefold()
        return needle in haystack

    return predicate


def regex(pattern: str, flags: int = 0) -> Callable[[Any], bool]:
    compiled = re.compile(pattern, flags)
    return lambda message: bool(compiled.search(str(getattr(message, "text", ""))))


def sender(*sender_ids: str) -> Callable[[Any], bool]:
    allowed = frozenset(sender_ids)
    return lambda message: str(getattr(message, "sender_id", "")) in allowed


def chat(*chat_ids: str) -> Callable[[Any], bool]:
    allowed = frozenset(chat_ids)
    return lambda message: str(getattr(message, "chat_id", "")) in allowed


def chat_type(*types: str) -> Callable[[Any], bool]:
    allowed = frozenset(value.casefold() for value in types)
    return lambda message: str(getattr(message, "chat_type", "")).casefold() in allowed


def private(message: Any) -> bool:
    return bool(getattr(message, "is_private", False))


def group(message: Any) -> bool:
    return bool(getattr(message, "is_group", False))


def channel(message: Any) -> bool:
    return bool(getattr(message, "is_channel", False))


def has_file(message: Any) -> bool:
    return bool(getattr(message, "has_file", False))


def is_media(message: Any) -> bool:
    return bool(getattr(message, "is_media", False))


def is_sticker(message: Any) -> bool:
    return bool(getattr(message, "is_sticker", False))


def is_poll(message: Any) -> bool:
    return bool(getattr(message, "is_poll", False))


def is_contact(message: Any) -> bool:
    return bool(getattr(message, "is_contact", False))


def is_location(message: Any) -> bool:
    return bool(getattr(message, "is_location", False))


def is_reply(message: Any) -> bool:
    return bool(getattr(message, "is_reply", False))


def is_forwarded(message: Any) -> bool:
    return bool(getattr(message, "is_forwarded", False))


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
