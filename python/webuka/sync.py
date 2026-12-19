"""Synchronous facade for developers who prefer ordinary blocking code."""
from __future__ import annotations

import asyncio
import inspect
import math
import threading
from concurrent.futures import Future
from typing import Any, Callable

from .models import Message as AsyncMessage


class SyncScheduledTask:
    """Cancellable handle for a delayed operation scheduled by :class:`Bot`."""

    __slots__ = ("_future", "_timer")

    def __init__(self, delay: float, operation: Callable[[], Any]) -> None:
        self._future: Future[Any] = Future()

        def execute() -> None:
            if not self._future.set_running_or_notify_cancel():
                return
            try:
                self._future.set_result(operation())
            except BaseException as exc:
                self._future.set_exception(exc)

        self._timer = threading.Timer(delay, execute)
        self._timer.daemon = True
        self._timer.start()

    def cancel(self) -> bool:
        cancelled = self._future.cancel()
        if cancelled:
            self._timer.cancel()
        return cancelled

    def cancelled(self) -> bool:
        return self._future.cancelled()

    def done(self) -> bool:
        return self._future.done()

    def result(self, timeout: float | None = None) -> Any:
        return self._future.result(timeout)

    def exception(self, timeout: float | None = None) -> BaseException | None:
        return self._future.exception(timeout)


class SyncMessage:
    """Blocking message context passed to handlers registered on Bot."""

    __slots__ = ("_bot", "_message")

    def __init__(self, bot: "Bot", message: AsyncMessage) -> None:
        self._bot = bot
        self._message = message

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._message, name)
        if inspect.iscoroutinefunction(target):
            def blocking(*args: Any, **kwargs: Any) -> Any:
                return self._bot._run(target(*args, **kwargs))
            return blocking
        return target

    def reply(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id:
            raise ValueError("Cannot reply: this update has no chat_id")
        if self.message_id:
            options.setdefault("reply_to_message_id", self.message_id)
        return self._bot.send_message(self.chat_id, text, **options)

    answer = reply

    def edit(self, text: str, **options: Any) -> dict[str, Any]:
        if not self.chat_id or not self.message_id:
            raise ValueError("Cannot edit: message context is missing chat_id or message_id")
        return self._bot.edit_message_text(self.chat_id, self.message_id, text, **options)

    def delete(self) -> dict[str, Any]:
        if not self.chat_id or not self.message_id:
            raise ValueError("Cannot delete: message context is missing chat_id or message_id")
        return self._bot.delete_message(self.chat_id, self.message_id)


class _SyncAPIProxy:
    __slots__ = ("_bot",)

    def __init__(self, bot: "Bot") -> None:
        self._bot = bot

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        return self._bot._run(self._bot._webot.api.call(method, **params))

    def __getattr__(self, name: str):
        target = getattr(self._bot._webot.api, name)
        if not callable(target):
            return target

        def blocking(**params: Any):
            return self._bot._run(target(**params))

        return blocking


class _SyncStateProxy:
    __slots__ = ("_bot",)

    def __init__(self, bot: "Bot") -> None:
        self._bot = bot

    def get(self, key: str, *, namespace: str = "default", default: Any = None) -> Any:
        return self._bot._run(self._bot._webot.state.get(key, namespace=namespace, default=default))

    def set(self, key: str, value: Any, *, namespace: str = "default", ttl: float | None = None) -> None:
        self._bot._run(self._bot._webot.state.set(key, value, namespace=namespace, ttl=ttl))

    def delete(self, key: str, *, namespace: str = "default") -> bool:
        return self._bot._run(self._bot._webot.state.delete(key, namespace=namespace))

    def clear(self, *, namespace: str | None = None) -> int:
        return self._bot._run(self._bot._webot.state.clear(namespace=namespace))

    def ttl(self, key: str, *, namespace: str = "default") -> float | None:
        return self._bot._run(self._bot._webot.state.ttl(key, namespace=namespace))


class Bot:
    """Synchronous counterpart to Webot; use Webot inside asyncio applications."""

    __slots__ = ("_webot",)

    def __init__(self, token: str, **options: Any) -> None:
        from . import Webot
        self._webot = Webot(token, **options)

    @property
    def api(self) -> _SyncAPIProxy:
        return _SyncAPIProxy(self)

    @property
    def state(self) -> _SyncStateProxy:
        return _SyncStateProxy(self)

    @staticmethod
    def _run(awaitable: Any) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(awaitable)
        if inspect.iscoroutine(awaitable):
            awaitable.close()
        raise RuntimeError(
            "Synchronous Bot methods cannot run inside an active asyncio event loop; use Webot instead"
        )

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._webot, name)
        if inspect.iscoroutinefunction(target):
            def blocking(*args: Any, **kwargs: Any) -> Any:
                return self._run(target(*args, **kwargs))
            return blocking
        return target

    def on_message(self, filters: Any = None, commands: Any = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: AsyncMessage) -> None:
                await asyncio.to_thread(function, self, SyncMessage(self, message))

            self._webot.on_message(filters=filters, commands=commands)(dispatch)
            return function
        return decorator

    def _on_message_type(self, required, filters=None, commands=None):
        async def combined(message):
            if not required(message):
                return False
            if filters is None:
                return True
            result = filters(message)
            if inspect.isawaitable(result):
                result = await result
            return bool(result)
        return self.on_message(filters=combined, commands=commands)

    def on_message_text(self, filters=None, commands=None):
        from .filters import is_text
        return self._on_message_type(is_text, filters, commands)

    def on_message_file(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.has_file, filters, commands)

    def on_message_media(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_media, filters, commands)

    def on_message_sticker(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_sticker, filters, commands)

    def on_message_contact(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_contact, filters, commands)

    def on_message_location(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_location, filters, commands)

    def on_message_poll(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_poll, filters, commands)

    def on_message_forwarded(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_forwarded, filters, commands)

    def on_message_reply(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_reply, filters, commands)

    def on_message_private(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_private, filters, commands)

    def on_message_group(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_group, filters, commands)

    def on_message_channel(self, filters=None, commands=None):
        return self._on_message_type(lambda m: m.is_channel, filters, commands)

    def on_edited_message(self, filters: Any = None, commands: Any = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: AsyncMessage) -> None:
                await asyncio.to_thread(function, self, SyncMessage(self, message))

            self._webot.on_edited_message(filters=filters, commands=commands)(dispatch)
            return function
        return decorator

    def on_callback(self, button_id: str | None = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: Any) -> None:
                await asyncio.to_thread(function, self, SyncMessage(self, message))

            self._webot.on_callback(button_id)(dispatch)
            return function
        return decorator

    on_callback_query = on_callback

    def on_inline_query(self, button_id: str | None = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: Any) -> None:
                await asyncio.to_thread(function, self, SyncMessage(self, message))

            self._webot.on_inline_query(button_id)(dispatch)
            return function
        return decorator

    def on_event(self, event_type: Any = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, update: dict[str, Any]) -> None:
                await asyncio.to_thread(function, self, update)

            self._webot.on_event(event_type)(dispatch)
            return function
        return decorator

    def on_update(self, event_type: Any = None):
        return self.on_event(event_type)

    def on_startup(self):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot lifecycle handlers must be regular def functions; use Webot for async handlers")

            async def dispatch() -> None:
                await asyncio.to_thread(function)

            self._webot.on_startup()(dispatch)
            return function
        return decorator

    def on_shutdown(self):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot lifecycle handlers must be regular def functions; use Webot for async handlers")

            async def dispatch() -> None:
                await asyncio.to_thread(function)

            self._webot.on_shutdown()(dispatch)
            return function
        return decorator

    def on_error(self):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot error handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, error: BaseException) -> None:
                await asyncio.to_thread(function, self, error)

            self._webot.on_error()(dispatch)
            return function
        return decorator

    def send_scheduled_message(
        self, chat_id: str, text: str, *, delay: float, **options: Any
    ) -> SyncScheduledTask:
        """Schedule a blocking send; return a cancellable, result-bearing handle."""
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        return SyncScheduledTask(
            delay, lambda: self.send_message(chat_id, text, **options)
        )

    def run(self, *, poll_interval: float = 1.0, update_limit: int = 100) -> None:
        self._run(self._webot.start(
            poll_interval=poll_interval, update_limit=update_limit
        ))

    start = run

    def stop(self) -> None:
        self._webot._running = False
