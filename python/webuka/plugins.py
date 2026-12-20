"""Explicit, lifecycle-managed plugin registration for Webot."""
from __future__ import annotations

import importlib
from typing import Any


class PluginManager:
    __slots__ = ("bot", "_plugins", "_active", "_starting", "_stopping", "_shutting_down")

    def __init__(self, bot: Any) -> None:
        self.bot = bot
        self._plugins: dict[str, Any] = {}
        self._active: set[str] = set()
        self._starting: set[str] = set()
        self._stopping: set[str] = set()
        self._shutting_down = False

    @staticmethod
    def _plugin_name(plugin: Any) -> str:
        name = getattr(plugin, "name", None) or getattr(plugin, "__name__", None)
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ValueError(
                "plugin must expose a non-empty name or module __name__ "
                "without surrounding whitespace"
            )
        return name

    async def _cleanup_failed_setup(self, plugin: Any) -> None:
        shutdown = getattr(plugin, "shutdown", None)
        if callable(shutdown):
            try:
                await self.bot._invoke(shutdown, self.bot)
            except BaseException:
                # Preserve the setup/cancellation exception that triggered cleanup.
                pass

    async def load(self, plugin: Any, *, name: str | None = None) -> str:
        if getattr(self.bot, "_background_tasks_closing", False) or self._shutting_down:
            raise RuntimeError("cannot load plugins while Webot is shutting down")
        if isinstance(plugin, str):
            # Importing a plugin executes its module code; only load trusted modules.
            plugin = importlib.import_module(plugin)
        if name is None:
            plugin_name = self._plugin_name(plugin)
        else:
            if not isinstance(name, str):
                raise TypeError("plugin name override must be a string")
            if not name.strip() or name != name.strip():
                raise ValueError("plugin name override must be non-empty and have no surrounding whitespace")
            plugin_name = name
        if plugin_name in self._plugins:
            raise ValueError(f"plugin '{plugin_name}' is already loaded")
        setup = getattr(plugin, "setup", None)
        if setup is not None and not callable(setup):
            raise TypeError(f"plugin '{plugin_name}' setup attribute must be callable")
        self._plugins[plugin_name] = plugin
        if self.bot.is_running:
            self._starting.add(plugin_name)
            try:
                if setup is not None:
                    await self.bot._invoke(setup, self.bot)
                self._active.add(plugin_name)
            except BaseException:
                self._plugins.pop(plugin_name, None)
                await self._cleanup_failed_setup(plugin)
                raise
            finally:
                self._starting.discard(plugin_name)
        return plugin_name

    async def unload(self, name: str) -> bool:
        if self._shutting_down:
            raise RuntimeError("cannot unload plugins while plugin shutdown_all is running")
        if name in self._starting:
            raise RuntimeError(f"cannot unload plugin '{name}' while setup is running")
        if name in self._stopping:
            raise RuntimeError(f"cannot unload plugin '{name}' while shutdown is running")
        plugin = self._plugins.get(name)
        if plugin is None:
            return False
        if name in self._active:
            self._stopping.add(name)
            completed = False
            try:
                shutdown = getattr(plugin, "shutdown", None)
                if shutdown is not None:
                    if not callable(shutdown):
                        raise TypeError(f"plugin '{name}' shutdown attribute must be callable")
                    await self.bot._invoke(shutdown, self.bot)
                completed = True
            finally:
                self._stopping.discard(name)
            if completed:
                self._active.discard(name)
        self._plugins.pop(name, None)
        return True

    async def setup_all(self) -> None:
        if self._shutting_down:
            raise RuntimeError("cannot set up plugins while plugin shutdown_all is running")
        if self._stopping:
            raise RuntimeError("cannot set up plugins while a plugin shutdown is running")
        for name, plugin in tuple(self._plugins.items()):
            if name in self._active:
                continue
            if name in self._starting:
                raise RuntimeError(f"plugin '{name}' setup is already running")
            self._starting.add(name)
            setup = getattr(plugin, "setup", None)
            try:
                if setup is not None:
                    if not callable(setup):
                        raise TypeError(f"plugin '{name}' setup attribute must be callable")
                    try:
                        await self.bot._invoke(setup, self.bot)
                    except BaseException:
                        await self._cleanup_failed_setup(plugin)
                        raise
                self._active.add(name)
            finally:
                self._starting.discard(name)

    async def shutdown_all(self) -> None:
        if self._shutting_down:
            raise RuntimeError("plugin shutdown_all is already running")
        if self._starting:
            names = ", ".join(sorted(self._starting))
            raise RuntimeError(f"cannot shut down plugins while setup is running: {names}")
        self._shutting_down = True
        first_error: BaseException | None = None
        try:
            for name, plugin in reversed(tuple(self._plugins.items())):
                if name not in self._active:
                    continue
                self._stopping.add(name)
                try:
                    shutdown = getattr(plugin, "shutdown", None)
                    if shutdown is not None:
                        if not callable(shutdown):
                            raise TypeError(f"plugin '{name}' shutdown attribute must be callable")
                        await self.bot._invoke(shutdown, self.bot)
                except BaseException as exc:
                    if first_error is None:
                        first_error = exc
                finally:
                    self._stopping.discard(name)
                    self._active.discard(name)
        finally:
            self._shutting_down = False
        if first_error is not None:
            raise first_error
    def list_plugins(self) -> list[str]:
        return list(self._plugins)

    def is_active(self, name: str) -> bool:
        return name in self._active
