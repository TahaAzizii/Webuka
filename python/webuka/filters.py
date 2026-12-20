"""Composable native-backed filters with Rubka-style operators and shortcuts."""
from __future__ import annotations
import inspect
from typing import Any, Callable
from ._native import NativeRegexFilter, evaluate_message_filter

def _native(message: Any, kind: str, *values: str, case_sensitive: bool = False) -> bool:
    return evaluate_message_filter(message, kind, list(values), case_sensitive)

class Filter:
    """Callable predicate supporting &, | and ~ composition."""
    __slots__ = ("_predicate",)
    def __init__(self, predicate: Callable[[Any], Any]) -> None:
        if not callable(predicate): raise TypeError("predicate must be callable")
        self._predicate = predicate
    def __call__(self, message: Any) -> Any: return self._predicate(message)
    @staticmethod
    async def _resolve(predicate: Callable[[Any], Any], message: Any) -> bool:
        result = predicate(message)
        if inspect.isawaitable(result): result = await result
        return bool(result)
    def __and__(self, other: Callable[[Any], Any]):
        if not callable(other): return NotImplemented
        async def combined(message): return await self._resolve(self, message) and await self._resolve(other, message)
        return Filter(combined)
    def __or__(self, other: Callable[[Any], Any]):
        if not callable(other): return NotImplemented
        async def combined(message): return await self._resolve(self, message) or await self._resolve(other, message)
        return Filter(combined)
    def __invert__(self):
        async def combined(message): return not await self._resolve(self, message)
        return Filter(combined)

class _CommandFilter(Filter):
    def __init__(self): super().__init__(lambda message: _native(message, "is_command"))
    def __getattr__(self, name: str):
        if name.startswith("_"): raise AttributeError(name)
        return command(name)
    def __call__(self, value: Any):
        if hasattr(value, "text"): return _native(value, "is_command")
        if isinstance(value, str): return command(value)
        if isinstance(value, (list, tuple, set)): return command(*value)
        raise TypeError("is_command expects a Message or command name(s)")

class _TextFilter(Filter):
    def __init__(self): super().__init__(lambda message: _native(message, "is_text"))
    def __call__(self, value: Any):
        if hasattr(value, "text"): return _native(value, "is_text")
        if isinstance(value, str): return Filter(lambda message: _native(message, "is_text") and message.text == value)
        raise TypeError("is_text expects a Message or exact text string")

is_text = _TextFilter()
is_command = _CommandFilter()

def command(*names: str) -> Filter:
    if not names or any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("command requires one or more non-empty command names")
    allowed = tuple(name.strip().lstrip("/") for name in names)
    return Filter(lambda message: _native(message, "command", *allowed))

def contains(value: str, *, case_sensitive: bool = False) -> Filter:
    if not isinstance(value, str): raise TypeError("contains value must be a string")
    return Filter(lambda message: _native(message, "contains", value, case_sensitive=case_sensitive))

def regex(pattern: str, flags: int = 0) -> Callable[[Any], bool]:
    """Compile a linear-time Rust regex; look-around and backreferences are unsupported."""
    return NativeRegexFilter(pattern, flags)

def sender(*sender_ids: str) -> Filter: return Filter(lambda m: _native(m, "sender", *sender_ids))
def chat(*chat_ids: str) -> Filter: return Filter(lambda m: _native(m, "chat", *chat_ids))
def chat_type(*types: str) -> Filter: return Filter(lambda m: _native(m, "chat_type", *types))
def private(message: Any) -> bool: return _native(message, "private")
def group(message: Any) -> bool: return _native(message, "group")
def channel(message: Any) -> bool: return _native(message, "channel")
def has_file(message: Any) -> bool: return _native(message, "has_file")
def is_media(message: Any) -> bool: return _native(message, "is_media")
def is_sticker(message: Any) -> bool: return _native(message, "is_sticker")
def is_poll(message: Any) -> bool: return _native(message, "is_poll")
def is_contact(message: Any) -> bool: return _native(message, "is_contact")
def is_location(message: Any) -> bool: return _native(message, "is_location")
def is_reply(message: Any) -> bool: return _native(message, "is_reply")
def is_forwarded(message: Any) -> bool: return _native(message, "is_forwarded")

def all_of(*predicates: Callable[[Any], Any]) -> Filter:
    async def combined(message):
        for predicate in predicates:
            if not await Filter._resolve(predicate, message): return False
        return True
    return Filter(combined)

def any_of(*predicates: Callable[[Any], Any]) -> Filter:
    async def combined(message):
        for predicate in predicates:
            if await Filter._resolve(predicate, message): return True
        return False
    return Filter(combined)

def not_(predicate: Callable[[Any], Any]) -> Filter:
    async def combined(message): return not await Filter._resolve(predicate, message)
    return Filter(combined)
