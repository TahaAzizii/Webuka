"""Composable event routers for modular Webot applications."""
from __future__ import annotations

import inspect
from typing import Any, Callable

from .models import InlineMessage, Message


class Router:
    """Group message, edited-message, callback and event handlers."""

    __slots__ = ("name", "_handlers", "_routers")

    def __init__(self, *, name: str | None = None) -> None:
        self.name = name or "router"
        self._handlers: list[dict[str, Any]] = []
        self._routers: list["Router"] = []

    def _register(self, kind, *, predicates=(), commands=None, button_id=None, event_types=None):
        for predicate in predicates:
            if not callable(predicate):
                raise TypeError("router filters must be callable")
        normalized_commands = None if not commands else (
            frozenset({commands.lstrip("/")}) if isinstance(commands, str)
            else frozenset(str(item).lstrip("/") for item in commands)
        )
        normalized_events = None if event_types is None else (
            frozenset({event_types}) if isinstance(event_types, str)
            else frozenset(event_types)
        )
        def decorator(function):
            if not callable(function):
                raise TypeError("router handler must be callable")
            self._handlers.append({
                "kind": kind, "function": function, "predicates": predicates,
                "commands": normalized_commands, "button_id": button_id,
                "event_types": normalized_events,
            })
            return function
        return decorator

    def message(self, *predicates, commands=None):
        return self._register("message", predicates=predicates, commands=commands)

    def edited_message(self, *predicates, commands=None):
        return self._register("edited_message", predicates=predicates, commands=commands)

    def callback(self, button_id=None):
        return self._register("callback", button_id=button_id)

    def event(self, event_type=None):
        return self._register("event", event_types=event_type)

    def remove_handler(self, function) -> bool:
        """Remove a handler registered directly on this router."""
        original_size = len(self._handlers)
        self._handlers[:] = [
            entry for entry in self._handlers if entry["function"] != function
        ]
        return len(self._handlers) != original_size

    def include_router(self, router: "Router") -> "Router":
        if not isinstance(router, Router):
            raise TypeError("include_router expects a Router instance")
        if router is self or router._contains(self):
            raise ValueError("including this router would create a routing cycle")
        if router not in self._routers:
            self._routers.append(router)
        return self

    def _contains(self, target, seen=None):
        visited = seen if seen is not None else set()
        if id(self) in visited:
            return False
        visited.add(id(self))
        return self is target or any(child._contains(target, visited) for child in self._routers)

    def _walk(self, seen=None):
        visited = seen if seen is not None else set()
        if id(self) in visited:
            return
        visited.add(id(self))
        yield self
        for child in tuple(self._routers):
            yield from child._walk(visited)

    async def dispatch(self, bot, update: dict[str, Any]) -> int:
        if not isinstance(update, dict):
            raise TypeError("router update must be a dictionary")
        update_type = update.get("type")
        if update_type == "NewMessage":
            kind, context = "message", Message(bot, update)
        elif update_type == "UpdatedMessage":
            kind, context = "edited_message", Message(bot, update)
        elif update_type == "ReceiveQuery":
            kind, context = "callback", InlineMessage(bot, update.get("inline_message") or {})
        else:
            kind, context = "event", update

        invoked = 0
        for router in self._walk():
            for entry in tuple(router._handlers):
                if entry["kind"] != kind:
                    continue
                try:
                    if kind == "callback" and entry["button_id"] is not None:
                        if entry["button_id"] != context.button_id:
                            continue
                    if kind == "event" and entry["event_types"] is not None:
                        if update_type not in entry["event_types"]:
                            continue
                    commands = entry["commands"]
                    if commands is not None:
                        text = context.text
                        normalized = text.lstrip()
                        if not normalized.startswith("/"):
                            continue
                        parts = normalized[1:].split(maxsplit=1)
                        first = parts[0].split("@", 1)[0] if parts else ""
                        if first not in commands:
                            continue
                        context.args = normalized.split()[1:]
                    matched = True
                    for predicate in entry["predicates"]:
                        result = predicate(context)
                        if inspect.isawaitable(result):
                            result = await result
                        if not result:
                            matched = False
                            break
                    if not matched:
                        continue
                    await bot._run_registered_handler(entry["function"], context, bot, context)
                    invoked += 1
                except Exception as exc:
                    await bot._report_handler_error(exc)
        return invoked
