"""Ordered, lightweight middleware for Webot's handler pipeline."""
from __future__ import annotations

import inspect
from enum import IntEnum
from typing import Any, Callable

from ._native import NativeMiddlewareTable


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


class MiddlewareExecutionError(RuntimeError):
    """Raised when error middleware itself fails while handling a handler error."""

    def __init__(self, original_error: Exception, middleware_errors: list[Exception]) -> None:
        self.original_error = original_error
        self.middleware_errors = tuple(middleware_errors)
        details = "; ".join(
            f"{type(error).__name__}: {error}" for error in middleware_errors
        )
        super().__init__(
            f"{len(middleware_errors)} error middleware callback(s) failed "
            f"while handling {type(original_error).__name__}: {details}"
        )


class MiddlewareManager:
    """Ordered before/after/error middleware with shared per-handler context."""

    __slots__ = ("_before", "_after", "_error", "_sequence", "_native_tables")

    def __init__(self) -> None:
        self._before: list[tuple[int, int, Callable[..., Any]]] = []
        self._after: list[tuple[int, int, Callable[..., Any]]] = []
        self._error: list[tuple[int, int, Callable[..., Any]]] = []
        self._sequence = 0
        self._native_tables: dict[str, tuple[tuple[tuple[int, int], ...], NativeMiddlewareTable]] = {}

    def __call__(self, priority=MiddlewarePriority.NORMAL):
        """Register Rubka-style middleware accepting either (bot, message) or context too."""
        def decorator(function):
            try:
                signature = inspect.signature(function)
            except (TypeError, ValueError):
                accepts_three = True
                accepts_two = False
            else:
                marker = object()
                try:
                    signature.bind(marker, marker, marker)
                    accepts_three = True
                except TypeError:
                    accepts_three = False
                try:
                    signature.bind(marker, marker)
                    accepts_two = True
                except TypeError:
                    accepts_two = False
                if not accepts_three and not accepts_two:
                    raise TypeError(
                        "middleware must accept (bot, message) or "
                        "(bot, message, context)"
                    )


            async def compatible(bot, message, context):
                args = (bot, message, context) if accepts_three else (bot, message)
                return await _call(function, *args)

            compatible.__wrapped__ = function
            self.add_before_middleware(compatible, priority)
            return function

        return decorator

    def _add(self, phase, bucket, function, priority):
        if not callable(function):
            raise TypeError("middleware must be callable")
        if isinstance(priority, bool) or not isinstance(priority, (int, MiddlewarePriority)):
            raise ValueError("priority must be an integer from HIGHEST through LOWEST")
        try:
            level = int(MiddlewarePriority(priority))
        except ValueError as exc:
            raise ValueError("priority must be between HIGHEST and LOWEST") from exc
        self._sequence += 1
        bucket.append((level, self._sequence, function))
        self._native_tables.pop(phase, None)
        return function

    def add_before_middleware(self, function, priority=MiddlewarePriority.NORMAL):
        return self._add("before", self._before, function, priority)

    def add_after_middleware(self, function, priority=MiddlewarePriority.NORMAL):
        return self._add("after", self._after, function, priority)

    def add_error_middleware(self, function, priority=MiddlewarePriority.NORMAL):
        return self._add("error", self._error, function, priority)

    def before_middleware(self, priority=MiddlewarePriority.NORMAL):
        return lambda function: self.add_before_middleware(function, priority)

    def after_middleware(self, priority=MiddlewarePriority.NORMAL):
        return lambda function: self.add_after_middleware(function, priority)

    def error_middleware(self, priority=MiddlewarePriority.NORMAL):
        return lambda function: self.add_error_middleware(function, priority)

    def remove(self, function) -> bool:
        removed = False
        for phase, bucket in (("before", self._before), ("after", self._after), ("error", self._error)):
            old_size = len(bucket)
            bucket[:] = [
                item for item in bucket
                if item[2] != function and getattr(item[2], "__wrapped__", None) != function
            ]
            if len(bucket) != old_size:
                self._native_tables.pop(phase, None)
                removed = True
        return removed

    def _ordered(self, phase: str, bucket):
        snapshot = tuple(bucket)
        signature = tuple((priority, sequence) for priority, sequence, _ in snapshot)
        cached = self._native_tables.get(phase)
        if cached is None or cached[0] != signature:
            registrations = [
                {"phase": phase, "priority": priority, "sequence": sequence}
                for priority, sequence, _ in snapshot
            ]
            table = NativeMiddlewareTable(registrations)
            self._native_tables[phase] = (signature, table)
        else:
            table = cached[1]
        return tuple(snapshot[index][2] for index in table.ordered_indices(phase))

    async def run(self, bot, message, handler, *handler_args):
        context: dict[str, Any] = {}
        try:
            for middleware in self._ordered("before", self._before):
                allowed = await _call(middleware, bot, message, context)
                if allowed is False:
                    return None
            result = await _call(handler, *handler_args)
            for middleware in self._ordered("after", self._after):
                await _call(middleware, bot, message, context, result)
            return result
        except Exception as error:
            context["error"] = error
            handled = False
            middleware_errors: list[Exception] = []
            # Continue through the error chain if an observer/recovery callback fails.
            for middleware in self._ordered("error", self._error):
                try:
                    result = await _call(middleware, bot, message, context, error)
                except Exception as middleware_error:
                    middleware_errors.append(middleware_error)
                    continue
                handled = bool(result) or handled

            if middleware_errors:
                raise MiddlewareExecutionError(error, middleware_errors) from error
            if not handled:
                raise
            return None
