"""Composable event routers for modular Webot applications."""
from __future__ import annotations

import inspect
from typing import Any, Callable

from .models import InlineMessage, Message
from .errors import ProtocolError
from ._native import NativeHandlerTable
from .validation import normalize_commands, normalize_event_types, optional_nonempty_string


class Router:
    """Group message, edited-message, callback and event handlers."""

    __slots__ = ("name", "_handlers", "_routers", "_native_table")

    def __init__(self, *, name: str | None = None) -> None:
        self.name = name or "router"
        self._handlers: list[dict[str, Any]] = []
        self._routers: list["Router"] = []
        self._native_table: NativeHandlerTable | None = None

    def _register(self, kind, *, predicates=(), commands=None, button_id=None, event_types=None):
        for predicate in predicates:
            if not callable(predicate):
                raise TypeError("router filters must be callable")
        normalized_commands = normalize_commands(commands)
        normalized_events = normalize_event_types(event_types)
        button_id = optional_nonempty_string(button_id, "button_id")
        def decorator(function):
            if not callable(function):
                raise TypeError("router handler must be callable")
            self._handlers.append({
                "kind": kind, "function": function, "predicates": predicates,
                "commands": normalized_commands, "button_id": button_id,
                "event_types": normalized_events,
            })
            self._native_table = None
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
        changed = len(self._handlers) != original_size
        if changed:
            self._native_table = None
        return changed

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
        if not isinstance(update_type, str) or not update_type.strip():
            raise ValueError("router update must contain a non-empty type field")
        if update_type == "NewMessage":
            kind, context = "message", Message(bot, update)
        elif update_type == "UpdatedMessage":
            kind, context = "edited_message", Message(bot, update)
        elif update_type == "ReceiveQuery":
            if "inline_message" not in update or not isinstance(update["inline_message"], dict):
                raise ProtocolError("ReceiveQuery update must contain an inline_message object")
            kind, context = "callback", InlineMessage(bot, update["inline_message"], update)
        else:
            kind, context = "event", update

        routing_update = dict(update)
        if update_type == "ReceiveQuery":
            routing_update["inline_message"] = context.raw_data
        elif update_type == "NewMessage":
            routing_update["new_message"] = context.raw_data
        elif update_type == "UpdatedMessage":
            routing_update["updated_message"] = context.raw_data

        invoked = 0
        for router in self._walk():
            entries = tuple(router._handlers)
            if router._native_table is None or len(router._native_table) != len(entries):
                registrations = [
                    {
                        "kind": entry["kind"],
                        "commands": sorted(entry["commands"]) if entry["commands"] is not None else None,
                        "button_id": entry["button_id"],
                        "event_types": sorted(entry["event_types"], key=str) if entry["event_types"] is not None else None,
                    }
                    for entry in entries
                ]
                router._native_table = NativeHandlerTable(registrations)
            for index in router._native_table.match_indices(routing_update):
                entry = entries[index]
                try:
                    if entry["commands"] is not None:
                        normalized = context.text.lstrip()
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
