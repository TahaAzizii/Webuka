"""Synchronous facade for developers who prefer ordinary blocking code."""
from __future__ import annotations

import asyncio
import contextvars
import inspect
import threading
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from typing import Any, Callable

from .models import InlineMessage as AsyncInlineMessage, Message as AsyncMessage
from .validation import finite_number


_SYNC_HANDLER_ACTIVE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "webuka_sync_handler_active", default=False
)


class SyncScheduledTask:
    """Cancellable handle for a delayed operation scheduled by :class:`Bot`."""

    __slots__ = ("_future", "_timer")

    def __init__(self, delay: float, operation: Callable[[], Any]) -> None:
        delay = finite_number(delay, "delay")
        if delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        if not callable(operation):
            raise TypeError("operation must be callable")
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
        if timeout is not None:
            timeout = finite_number(timeout, "timeout")
            if timeout < 0:
                raise ValueError("timeout must be non-negative")
        try:
            return self._future.result(timeout)
        except FutureTimeoutError as exc:
            raise TimeoutError("scheduled task did not finish before the timeout") from exc

    def exception(self, timeout: float | None = None) -> BaseException | None:
        if timeout is not None:
            timeout = finite_number(timeout, "timeout")
            if timeout < 0:
                raise ValueError("timeout must be non-negative")
        try:
            return self._future.exception(timeout)
        except FutureTimeoutError as exc:
            raise TimeoutError("scheduled task did not finish before the timeout") from exc


class SyncMessage:
    """Blocking message context passed to handlers registered on Bot."""

    __slots__ = ("_bot", "_message")

    def __init__(self, bot: "Bot", message: AsyncMessage) -> None:
        self._bot = bot
        self._message = message

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._message, name)
        if inspect.isawaitable(target):
            return self._bot._run(target)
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


class SyncInlineMessage:
    """Blocking wrapper for callback/inline interaction updates."""

    __slots__ = ("_bot", "_message")

    def __init__(self, bot: "Bot", message: AsyncInlineMessage) -> None:
        self._bot = bot
        self._message = message

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._message, name)
        if inspect.isawaitable(target):
            return self._bot._run(target)
        if inspect.iscoroutinefunction(target):
            def blocking(*args: Any, **kwargs: Any) -> Any:
                return self._bot._run(target(*args, **kwargs))
            return blocking
        return target

    def reply(self, text: str, **options: Any) -> dict[str, Any]:
        return self._bot._run(self._message.reply(text, **options))

    answer = reply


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


class _SyncConversation:
    """Blocking context-manager facade for one async conversation."""

    __slots__ = ("_bot", "_conversation")

    def __init__(self, bot: "Bot", conversation: Any) -> None:
        self._bot = bot
        self._conversation = conversation

    def __enter__(self) -> "_SyncConversation":
        self._bot._run(self._conversation.__aenter__())
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        return self._bot._run(self._conversation.__aexit__(exc_type, exc, traceback))

    def send(self, text: str, **options: Any) -> dict[str, Any]:
        return self._bot._run(self._conversation.send(text, **options))

    def get_response(self, *, timeout: float | None = None, predicate: Any = None) -> SyncMessage:
        message = self._bot._run(self._conversation.get_response(timeout=timeout, predicate=predicate))
        return SyncMessage(self._bot, message)

    def ask(self, text: str, **options: Any) -> SyncMessage:
        message = self._bot._run(self._conversation.ask(text, **options))
        return SyncMessage(self._bot, message)


class _SyncConversationManager:
    """Synchronous access to Webot's existing conversation registry."""

    __slots__ = ("_bot",)

    def __init__(self, bot: "Bot") -> None:
        self._bot = bot

    def wait_for_message(self, chat_id: str, **options: Any) -> SyncMessage:
        result = self._bot._run(self._bot._webot.conversations.wait_for_message(chat_id, **options))
        return SyncMessage(self._bot, result)

    def ask(self, chat_id: str, text: str, **options: Any) -> SyncMessage:
        result = self._bot._run(self._bot._webot.conversations.ask(chat_id, text, **options))
        return SyncMessage(self._bot, result)

    def wait_for_callback(self, chat_id: str, **options: Any) -> SyncInlineMessage:
        result = self._bot._run(self._bot._webot.conversations.wait_for_callback(chat_id, **options))
        return SyncInlineMessage(self._bot, result)

    def ask_choice(self, chat_id: str, text: str, choices: list[str], **options: Any) -> str:
        return self._bot._run(self._bot._webot.conversations.ask_choice(chat_id, text, choices, **options))

    def ask_confirm(self, chat_id: str, text: str, **options: Any) -> bool:
        return self._bot._run(self._bot._webot.conversations.ask_confirm(chat_id, text, **options))

    def _call_on_loop(self, function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        async def invoke() -> Any:
            return function(*args, **kwargs)
        return self._bot._run(invoke())

    def cancel_ask(self, chat_id: str, **options: Any) -> int:
        return self._call_on_loop(
            self._bot._webot.conversations.cancel_ask, chat_id, **options
        )

    def get_pending_asks(self) -> list[dict[str, Any]]:
        return self._call_on_loop(self._bot._webot.conversations.get_pending_asks)

    def clear_pending_asks(self) -> int:
        return self._bot._run(self._bot._webot.conversations.aclose())

    def conversation(self, chat_id: str, **options: Any) -> _SyncConversation:
        return _SyncConversation(self._bot, self._bot._webot.conversations.conversation(chat_id, **options))


class Bot:
    """Synchronous counterpart to Webot; use Webot inside asyncio applications."""

    __slots__ = ("_webot", "_loop", "_loop_thread", "_loop_ready", "_loop_lock", "_closed")

    def __init__(self, token: str, **options: Any) -> None:
        from . import Webot
        self._webot = Webot(token, **options)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None
        self._loop_ready = threading.Event()
        self._loop_lock = threading.Lock()
        self._closed = False

    @property
    def api(self) -> _SyncAPIProxy:
        return _SyncAPIProxy(self)

    @property
    def state(self) -> _SyncStateProxy:
        return _SyncStateProxy(self)

    @property
    def conversations(self) -> _SyncConversationManager:
        return _SyncConversationManager(self)

    def conversation(self, chat_id: str, **options: Any) -> _SyncConversation:
        return self.conversations.conversation(chat_id, **options)

    def _loop_worker(self, ready: threading.Event) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()
            self._loop = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._loop_lock:
            if self._closed:
                raise RuntimeError("Webuka Bot has been closed")
            thread = self._loop_thread
            if thread is None or not thread.is_alive():
                self._loop_ready = threading.Event()
                thread = threading.Thread(
                    target=self._loop_worker,
                    args=(self._loop_ready,),
                    name="webuka-sync-loop",
                    daemon=True,
                )
                self._loop_thread = thread
                thread.start()
            ready = self._loop_ready
        if not ready.wait(timeout=10):
            raise RuntimeError("Webuka Sync event loop did not start within 10 seconds")
        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("Webuka Sync event loop failed to initialize")
        return loop

    def _run(self, awaitable: Any) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise RuntimeError(
                "Synchronous Bot methods cannot run inside an active asyncio event loop; use Webot instead"
            )
        if threading.current_thread() is self._loop_thread:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise RuntimeError("Cannot block the Webuka Sync event-loop thread")
        if not inspect.isawaitable(awaitable):
            raise TypeError("Bot._run expected an awaitable")
        try:
            loop = self._ensure_loop()
        except BaseException:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise
        async def wait_for_result():
            return await awaitable
        return asyncio.run_coroutine_threadsafe(wait_for_result(), loop).result()

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._webot, name)
        if inspect.iscoroutinefunction(target):
            def blocking(*args: Any, **kwargs: Any) -> Any:
                return self._run(target(*args, **kwargs))
            return blocking
        return target

    async def _invoke_sync_handler(self, function: Callable[..., Any], *args: Any) -> Any:
        token = _SYNC_HANDLER_ACTIVE.set(True)
        try:
            result = await asyncio.to_thread(function, *args)
        finally:
            _SYNC_HANDLER_ACTIVE.reset(token)
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise TypeError(
                "Bot handlers must return synchronously; use Webot for async handlers"
            )
        return result

    def on_message(self, filters: Any = None, commands: Any = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: AsyncMessage) -> None:
                await self._invoke_sync_handler(function, self, SyncMessage(self, message))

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
                await self._invoke_sync_handler(function, self, SyncMessage(self, message))

            self._webot.on_edited_message(filters=filters, commands=commands)(dispatch)
            return function
        return decorator

    def on_callback(self, button_id: str | None = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: Any) -> None:
                await self._invoke_sync_handler(function, self, SyncInlineMessage(self, message))

            self._webot.on_callback(button_id)(dispatch)
            return function
        return decorator

    on_callback_query = on_callback

    def on_inline_query(self, button_id: str | None = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, message: Any) -> None:
                await self._invoke_sync_handler(function, self, SyncInlineMessage(self, message))

            self._webot.on_inline_query(button_id)(dispatch)
            return function
        return decorator

    def on_event(self, event_type: Any = None):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, update: dict[str, Any]) -> None:
                await self._invoke_sync_handler(function, self, update)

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
                await self._invoke_sync_handler(function)

            self._webot.on_startup()(dispatch)
            return function
        return decorator

    def on_shutdown(self):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot lifecycle handlers must be regular def functions; use Webot for async handlers")

            async def dispatch() -> None:
                await self._invoke_sync_handler(function)

            self._webot.on_shutdown()(dispatch)
            return function
        return decorator

    def on_error(self):
        def decorator(function: Callable[..., Any]):
            if inspect.iscoroutinefunction(function):
                raise TypeError("Bot error handlers must be regular def functions; use Webot for async handlers")

            async def dispatch(_webot: Any, error: BaseException) -> None:
                await self._invoke_sync_handler(function, self, error)

            self._webot.on_error()(dispatch)
            return function
        return decorator

    def add_task(self, awaitable: Any) -> Future[Any]:
        """Schedule an awaitable on the dedicated loop and return a thread-safe Future."""
        if not inspect.isawaitable(awaitable):
            raise TypeError("add_task expects an awaitable object")
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise RuntimeError(
                "Synchronous Bot methods cannot run inside an active asyncio event loop; use Webot instead"
            )

        async def register_and_wait():
            task = self._webot.add_task(awaitable)
            return await task

        try:
            loop = self._ensure_loop()
        except BaseException:
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            raise
        return asyncio.run_coroutine_threadsafe(register_and_wait(), loop)

    def send_scheduled_message(
        self, chat_id: str, text: str, *, delay: float, **options: Any
    ) -> SyncScheduledTask:
        """Schedule a blocking send; return a cancellable, result-bearing handle."""
        delay = finite_number(delay, "delay")
        if delay < 0:
            raise ValueError("delay must be a finite non-negative number")
        return SyncScheduledTask(
            delay, lambda: self.send_message(chat_id, text, **options)
        )

    def run(
        self, *, poll_interval: float = 1.0, update_limit: int = 100,
        retry_initial_delay: float = 0.5, retry_max_delay: float = 30.0,
    ) -> None:
        if _SYNC_HANDLER_ACTIVE.get():
            raise RuntimeError("Bot.run() cannot be called from inside a synchronous handler")
        self._run(self._webot.start(
            poll_interval=poll_interval,
            update_limit=update_limit,
            retry_initial_delay=retry_initial_delay,
            retry_max_delay=retry_max_delay,
        ))

    start = run

    def stop(self) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(self._webot._request_stop)
        else:
            self._webot._request_stop()

    def close(self, timeout: float = 30.0) -> None:
        """Stop the bot, cancel remaining tasks and close its dedicated event loop."""
        if _SYNC_HANDLER_ACTIVE.get():
            raise RuntimeError(
                "Bot.close() cannot be called from inside a synchronous handler; call Bot.stop() instead"
            )
        timeout = finite_number(timeout, "timeout")
        if timeout <= 0:
            raise ValueError("timeout must be a finite number greater than zero")
        thread = self._loop_thread
        loop = self._loop
        if self._closed:
            if thread is not None and thread.is_alive():
                thread.join(timeout=timeout)
                if thread.is_alive():
                    raise TimeoutError("Webuka Sync event loop did not close before the timeout")
            self._loop_thread = None
            self._loop = None
            return
        if thread is None or loop is None or not thread.is_alive():
            self._closed = True
            self._loop_thread = None
            self._loop = None
            return
        if threading.current_thread() is thread:
            raise RuntimeError("Bot.close() cannot run on its own event-loop thread")
        if not loop.is_running():
            thread.join(timeout=timeout)
            if thread.is_alive():
                raise TimeoutError("Webuka Sync event loop did not close before the timeout")
            self._closed = True
            self._loop_thread = None
            self._loop = None
            return
        self.stop()

        async def wait_until_stopped() -> None:
            while self._webot.is_running:
                await asyncio.sleep(0.01)

        future = asyncio.run_coroutine_threadsafe(wait_until_stopped(), loop)
        try:
            future.result(timeout=timeout)
        except FutureTimeoutError:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=timeout)
            self._closed = True
            raise TimeoutError("Webuka Bot did not stop before the close timeout")

        # Conversation futures belong to this loop; cancel them on-loop before
        # stopping it so callers receive cancellation rather than abandoned waits.
        cleanup = asyncio.run_coroutine_threadsafe(self._webot.conversations.aclose(), loop)
        try:
            cleanup.result(timeout=timeout)
        except FutureTimeoutError as exc:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=timeout)
            self._closed = True
            raise TimeoutError("Webuka conversations did not close before the timeout") from exc
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=timeout)
        if thread.is_alive():
            self._closed = True
            raise TimeoutError("Webuka Sync event loop did not close before the timeout")
        self._closed = True
        self._loop_thread = None
        self._loop = None

    def __enter__(self) -> "Bot":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
