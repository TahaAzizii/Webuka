"""Ordered, lightweight middleware for Webot's handler pipeline."""
from __future__ import annotations

import inspect
from enum import IntEnum
from typing import Any, Callable


class MiddlewarePriority(IntEnum):
    HIGHEST = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3
    LOWEST = 4


async def _call(function: Callable[..., Any], *args: Any) -> Any:
    result = function(*args)
    if inspect.isawaitable(result):
        return await result
    return result


class MiddlewareManager:
    """Ordered before/after/error middleware with shared per-handler context."""

    __slots__ = ("_before", "_after", "_error", "_sequence")

    def __init__(self) -> None:
        self._before: list[tuple[int, int, Callable[..., Any]]] = []
        self._after: list[tuple[int, int, Callable[..., Any]]] = []
        self._error: list[tuple[int, int, Callable[..., Any]]] = []
        self._sequence = 0

    def _add(self, bucket, function, priority):
        if not callable(function):
            raise TypeError("middleware must be callable")
        try:
            level = int(MiddlewarePriority(priority))
        except (TypeError, ValueError) as exc:
            raise ValueError("priority must be between HIGHEST and LOWEST") from exc
        self._sequence += 1
        bucket.append((level, self._sequence, function))
        bucket.sort(key=lambda item: (item[0], item[1]))
        return function

    def add_before_middleware(self, function, priority=MiddlewarePriority.NORMAL):
        return self._add(self._before, function, priority)

    def add_after_middleware(self, function, priority=MiddlewarePriority.NORMAL):
        return self._add(self._after, function, priority)

    def add_error_middleware(self, function, priority=MiddlewarePriority.NORMAL):
        return self._add(self._error, function, priority)

    def before_middleware(self, priority=MiddlewarePriority.NORMAL):
        return lambda function: self.add_before_middleware(function, priority)

    def after_middleware(self, priority=MiddlewarePriority.NORMAL):
        return lambda function: self.add_after_middleware(function, priority)

    def error_middleware(self, priority=MiddlewarePriority.NORMAL):
        return lambda function: self.add_error_middleware(function, priority)

    def remove(self, function) -> bool:
        removed = False
        for bucket in (self._before, self._after, self._error):
            old_size = len(bucket)
            bucket[:] = [item for item in bucket if item[2] is not function]
            removed = removed or len(bucket) != old_size
        return removed

    async def run(self, bot, message, handler, *handler_args):
        context: dict[str, Any] = {}
        try:
            for _, _, middleware in tuple(self._before):
                allowed = await _call(middleware, bot, message, context)
                if allowed is False:
                    return None
            result = await _call(handler, *handler_args)
            for _, _, middleware in tuple(self._after):
                await _call(middleware, bot, message, context, result)
            return result
        except Exception as error:
            handled = False
            for _, _, middleware in tuple(self._error):
                handled = bool(await _call(middleware, bot, message, context, error)) or handled
            if not handled:
                raise
            return None
