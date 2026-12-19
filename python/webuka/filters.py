"""Small, allocation-light predicates for Webot message handlers."""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable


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
        actual = text[1:].split(maxsplit=1)[0].split("@", 1)[0]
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


def all_of(*predicates: Callable[[Any], bool]) -> Callable[[Any], bool]:
    return lambda message: all(predicate(message) for predicate in predicates)


def any_of(*predicates: Callable[[Any], bool]) -> Callable[[Any], bool]:
    return lambda message: any(predicate(message) for predicate in predicates)


def not_(predicate: Callable[[Any], bool]) -> Callable[[Any], bool]:
    return lambda message: not predicate(message)
