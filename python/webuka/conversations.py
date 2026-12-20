"""Cancellable, bounded async conversations for Webot."""
from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from ._native import NativeConversationRegistry
from .keyboards import InlineBuilder
from .validation import finite_number


if asyncio.TimeoutError is TimeoutError:
    class _ConversationTimeoutError(TimeoutError):
        """Timeout type compatible with asyncio and built-in handlers."""
else:
    class _ConversationTimeoutError(TimeoutError, asyncio.TimeoutError):
        """Timeout type compatible with asyncio and built-in handlers."""


def _validate_timeout(timeout: float | None) -> None:
    if timeout is None:
        return
    timeout = finite_number(timeout, "timeout")
    if timeout <= 0:
        raise ValueError("timeout must be None or a finite number greater than zero")


@dataclass(slots=True)
class _Waiter:
    future: asyncio.Future
    chat_id: str
    user_id: str | None
    kind: str
    predicate: Callable[[Any], bool] | None
    created_at: float
    native_id: int


class ConversationManager:
    __slots__ = ("bot", "_waiters", "_max_pending", "_native")

    def __init__(self, bot: Any, *, max_pending: int = 1024) -> None:
        if isinstance(max_pending, bool) or not isinstance(max_pending, int) or max_pending < 1:
            raise ValueError("max_pending must be a positive integer")
        self.bot = bot
        self._waiters: dict[int, _Waiter] = {}
        self._max_pending = max_pending
        self._native = NativeConversationRegistry(max_pending)

    @property
    def _pending_count(self) -> int:
        return len(self._native)

    def _add(self, chat_id, user_id, kind, predicate=None):
        if not chat_id:
            raise ValueError("chat_id must not be empty")
        if predicate is not None and not callable(predicate):
            raise TypeError("predicate must be callable or None")
        if predicate is not None and inspect.iscoroutinefunction(predicate):
            raise TypeError("conversation predicates must be synchronous")
        loop = asyncio.get_running_loop()
        normalized_user = None if user_id is None else str(user_id)
        native_id = self._native.register(str(chat_id), normalized_user, kind)
        waiter = _Waiter(
            loop.create_future(), str(chat_id), normalized_user,
            kind, predicate, time.monotonic(), native_id,
        )
        self._waiters[native_id] = waiter
        return waiter

    def _remove(self, waiter):
        existing = self._waiters.pop(waiter.native_id, None)
        if existing is not None:
            self._native.remove(waiter.native_id)

    async def _wait(self, waiter, timeout):
        try:
            _validate_timeout(timeout)
            # A response may arrive while ask() is awaiting send_message().
            # In that case _resolve() has already removed the native waiter
            # and completed its Future; never turn that successful result
            # into a timeout merely because the registry entry is gone.
            if waiter.future.done():
                return await waiter.future

            registered = self._native.set_deadline(
                waiter.native_id, None if timeout is None else float(timeout)
            )
            if not registered:
                if waiter.future.done():
                    return await waiter.future
                waiter.future.cancel()
                raise asyncio.CancelledError

            if timeout is None:
                return await waiter.future
            remaining = self._native.remaining_time(waiter.native_id)
            if remaining is None:
                if waiter.future.done():
                    return await waiter.future
                raise asyncio.TimeoutError
            return await asyncio.wait_for(waiter.future, remaining)
        except asyncio.TimeoutError as exc:
            raise _ConversationTimeoutError("conversation timed out") from exc
        finally:
            self._remove(waiter)
            if not waiter.future.done():
                waiter.future.cancel()

    def _resolve(self, kind, chat_id, user_id, value):
        for expired_id in self._native.expire_due():
            expired = self._waiters.pop(expired_id, None)
            if expired is not None and not expired.future.done():
                expired.future.set_exception(asyncio.TimeoutError())
        candidate_ids = self._native.candidates(
            str(chat_id), None if user_id is None else str(user_id), kind
        )
        for waiter_id in candidate_ids:
            waiter = self._waiters.get(waiter_id)
            if waiter is None:
                continue
            try:
                matched = waiter.predicate is None or waiter.predicate(value)
                if inspect.isawaitable(matched):
                    if inspect.iscoroutine(matched):
                        matched.close()
                    raise TypeError("conversation predicates must return a boolean synchronously")
            except Exception as exc:
                if not waiter.future.done():
                    waiter.future.set_exception(exc)
                self._remove(waiter)
                continue
            if matched:
                if not waiter.future.done():
                    waiter.future.set_result(value)
                self._remove(waiter)
                return True
        return False

    def resolve_message(self, message):
        return self._resolve("message", message.chat_id, message.sender_id, message)

    def resolve_callback(self, message):
        return self._resolve("callback", message.chat_id, message.sender_id, message)

    async def wait_for_message(self, chat_id, *, user_id=None, timeout=60, predicate=None):
        _validate_timeout(timeout)
        return await self._wait(self._add(chat_id, user_id, "message", predicate), timeout)

    async def ask(self, chat_id, text, *, user_id=None, timeout=60, predicate=None, **send_options):
        _validate_timeout(timeout)
        waiter = self._add(chat_id, user_id, "message", predicate)
        try:
            await self.bot.send_message(chat_id, text, **send_options)
            return await self._wait(waiter, timeout)
        except BaseException:
            self._remove(waiter)
            if not waiter.future.done():
                waiter.future.cancel()
            raise

    async def wait_for_callback(self, chat_id, *, user_id=None, timeout=60, button_id=None):
        _validate_timeout(timeout)
        predicate = None if button_id is None else lambda item: item.button_id == button_id
        return await self._wait(self._add(chat_id, user_id, "callback", predicate), timeout)

    async def ask_choice(self, chat_id, text, choices, *, user_id=None, timeout=60):
        _validate_timeout(timeout)
        if not choices or any(not isinstance(item, str) or not item for item in choices):
            raise ValueError("choices must contain non-empty strings")
        ids = {uuid.uuid4().hex: item for item in choices}
        builder = InlineBuilder()
        for button_id, label in ids.items():
            builder.row(InlineBuilder.button_simple(button_id, label))
        waiter = self._add(
            chat_id, user_id, "callback",
            lambda item: item.button_id in ids,
        )
        try:
            await self.bot.send_message(chat_id, text, inline_keypad=builder.build())
            result = await self._wait(waiter, timeout)
            return ids[result.button_id]
        except BaseException:
            self._remove(waiter)
            if not waiter.future.done():
                waiter.future.cancel()
            raise

    async def ask_confirm(self, chat_id, text, *, user_id=None, timeout=60,
                          yes_text="Yes", no_text="No"):
        _validate_timeout(timeout)
        if yes_text == no_text:
            raise ValueError("yes_text and no_text must be different")
        answer = await self.ask_choice(
            chat_id, text, [yes_text, no_text], user_id=user_id, timeout=timeout
        )
        return answer == yes_text

    def cancel_ask(self, chat_id, *, user_id=None):
        removed_ids = self._native.remove_chat(
            str(chat_id), None if user_id is None else str(user_id)
        )
        cancelled = 0
        for waiter_id in removed_ids:
            waiter = self._waiters.pop(waiter_id, None)
            if waiter is not None:
                cancelled += 1
                if not waiter.future.done():
                    waiter.future.cancel()
        return cancelled

    def get_pending_asks(self):
        now = time.monotonic()
        return [
            {"chat_id": w.chat_id, "user_id": w.user_id, "kind": w.kind,
             "age_seconds": max(0.0, now - w.created_at)}
            for w in self._waiters.values()
        ]

    def clear_pending_asks(self):
        removed_ids = self._native.clear()
        cleared = 0
        for waiter_id in removed_ids:
            waiter = self._waiters.pop(waiter_id, None)
            if waiter is not None:
                cleared += 1
                if not waiter.future.done():
                    waiter.future.cancel()
        return cleared

    async def aclose(self) -> int:
        """Cancel every outstanding conversation waiter before the owner closes."""
        return self.clear_pending_asks()

    def conversation(self, chat_id, *, user_id=None, timeout=60):
        _validate_timeout(timeout)
        return Conversation(self, chat_id, user_id=user_id, timeout=timeout)


class Conversation:
    __slots__ = ("manager", "chat_id", "user_id", "timeout")

    def __init__(self, manager, chat_id, *, user_id=None, timeout=60):
        _validate_timeout(timeout)
        if not chat_id:
            raise ValueError("chat_id must not be empty")
        self.manager = manager
        self.chat_id = str(chat_id)
        self.user_id = None if user_id is None else str(user_id)
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def send(self, text, **options):
        return await self.manager.bot.send_message(self.chat_id, text, **options)

    async def get_response(self, *, timeout=None, predicate=None):
        return await self.manager.wait_for_message(
            self.chat_id, user_id=self.user_id,
            timeout=self.timeout if timeout is None else timeout,
            predicate=predicate,
        )

    async def ask(self, text, **options):
        options.setdefault("user_id", self.user_id)
        options.setdefault("timeout", self.timeout)
        return await self.manager.ask(self.chat_id, text, **options)
