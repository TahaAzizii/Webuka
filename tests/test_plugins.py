import asyncio

from webuka import Webot


def test_plugin_setup_and_shutdown_lifecycle():
    bot = Webot("test-token")
    calls = []
    class ExamplePlugin:
        name = "example"
        async def setup(self, instance):
            calls.append(("setup", instance is bot))
        async def shutdown(self, instance):
            calls.append(("shutdown", instance is bot))

    async def run():
        assert await bot.load_plugin(ExamplePlugin()) == "example"
        assert bot.get_plugins() == ["example"]
        assert not bot.plugins.is_active("example")
        await bot.plugins.setup_all()
        assert bot.plugins.is_active("example")
        await bot.plugins.shutdown_all()
        assert not bot.plugins.is_active("example")
        assert await bot.unload_plugin("example")
        assert not await bot.unload_plugin("example")
    asyncio.run(run())
    assert calls == [("setup", True), ("shutdown", True)]


def test_duplicate_plugin_names_are_rejected():
    bot = Webot("test-token")
    class Plugin:
        name = "same"
    async def run():
        await bot.load_plugin(Plugin())
        try:
            await bot.load_plugin(Plugin())
        except ValueError as exc:
            assert "already loaded" in str(exc)
        else:
            raise AssertionError("duplicate plugin should be rejected")
    asyncio.run(run())



def test_plugin_loaded_while_running_is_activated_immediately():
    bot = Webot("test-token")
    calls = []
    class Plugin:
        name = "live"
        def setup(self, instance):
            calls.append("setup")
        def shutdown(self, instance):
            calls.append("shutdown")
    async def run():
        bot._running = True
        await bot.load_plugin(Plugin())
        assert bot.plugins.is_active("live")
        bot._running = False
        await bot.unload_plugin("live")
    asyncio.run(run())
    assert calls == ["setup", "shutdown"]


def test_shutdown_all_attempts_every_plugin_when_one_fails():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        def __init__(self, name, fail=False):
            self.name = name
            self.fail = fail

        async def setup(self, bot):
            calls.append(("setup", self.name))

        async def shutdown(self, bot):
            calls.append(("shutdown", self.name))
            if self.fail:
                raise RuntimeError(f"{self.name} shutdown failed")

    async def run():
        await bot.plugins.load(Plugin("first"))
        await bot.plugins.load(Plugin("second", fail=True))
        bot._running = True
        await bot.plugins.setup_all()
        bot._running = False
        try:
            await bot.plugins.shutdown_all()
        except RuntimeError as exc:
            assert str(exc) == "second shutdown failed"
        else:
            raise AssertionError("plugin shutdown failure must propagate")
        assert ("shutdown", "second") in calls
        assert ("shutdown", "first") in calls
        assert not bot.plugins.is_active("first")
        assert not bot.plugins.is_active("second")

    asyncio.run(run())



def test_cancelled_plugin_setup_runs_cleanup_and_removes_live_plugin():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        name = "cancelled-load"

        def __init__(self):
            self.started = asyncio.Event()
            self.never = asyncio.Event()

        async def setup(self, instance):
            calls.append("setup")
            self.started.set()
            await self.never.wait()

        async def shutdown(self, instance):
            calls.append("shutdown")

    async def run():
        plugin = Plugin()
        bot._running = True
        task = asyncio.create_task(bot.load_plugin(plugin))
        await plugin.started.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancelled setup must propagate cancellation")
        assert bot.get_plugins() == []
        assert calls == ["setup", "shutdown"]
        bot._running = False

    asyncio.run(run())


def test_cancelled_setup_all_cleans_partially_started_plugin():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        name = "cancelled-setup-all"

        def __init__(self):
            self.started = asyncio.Event()
            self.never = asyncio.Event()

        async def setup(self, instance):
            calls.append("setup")
            self.started.set()
            await self.never.wait()

        async def shutdown(self, instance):
            calls.append("shutdown")

    async def run():
        plugin = Plugin()
        await bot.load_plugin(plugin)
        task = asyncio.create_task(bot.plugins.setup_all())
        await plugin.started.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancelled setup_all must propagate cancellation")
        assert calls == ["setup", "shutdown"]
        assert not bot.plugins.is_active(plugin.name)

    asyncio.run(run())


def test_plugin_name_override_rejects_non_string_values():
    bot = Webot("test-token")

    class Plugin:
        name = "valid-default"

    async def run():
        for invalid in ([], {}, 42, True):
            try:
                await bot.load_plugin(Plugin(), name=invalid)
            except TypeError as exc:
                assert "must be a string" in str(exc)
            else:
                raise AssertionError(f"invalid plugin name accepted: {invalid!r}")
        assert bot.get_plugins() == []

    asyncio.run(run())


def test_plugin_name_override_rejects_empty_or_padded_values():
    bot = Webot("test-token")

    class Plugin:
        name = "valid-default"

    async def run():
        for invalid in ("", "   ", " padded ", "\\tname"):
            try:
                await bot.load_plugin(Plugin(), name=invalid)
            except ValueError as exc:
                assert "non-empty" in str(exc)
            else:
                raise AssertionError(f"invalid plugin name accepted: {invalid!r}")
        assert bot.get_plugins() == []

    asyncio.run(run())


def test_plugin_name_override_is_used_when_valid():
    bot = Webot("test-token")

    class Plugin:
        name = "plugin-default"

    async def run():
        assert await bot.load_plugin(Plugin(), name="custom-name") == "custom-name"
        assert bot.get_plugins() == ["custom-name"]

    asyncio.run(run())


def test_plugin_derived_name_rejects_empty_or_padded_values():
    bot = Webot("test-token")

    class Plugin:
        def __init__(self, name):
            self.name = name

    async def run():
        for invalid in ("", "   ", " padded "):
            try:
                await bot.load_plugin(Plugin(invalid))
            except ValueError as exc:
                assert "without surrounding whitespace" in str(exc)
            else:
                raise AssertionError(f"invalid derived plugin name accepted: {invalid!r}")
        assert bot.get_plugins() == []

    asyncio.run(run())


def test_plugin_derived_name_accepts_clean_name():
    bot = Webot("test-token")

    class Plugin:
        name = "clean-plugin"

    async def run():
        assert await bot.load_plugin(Plugin()) == "clean-plugin"
        assert bot.get_plugins() == ["clean-plugin"]

    asyncio.run(run())


def test_startup_failure_shuts_down_active_plugins_without_masking_error():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        name = "startup-cleanup"

        async def setup(self, instance):
            calls.append("plugin-setup")

        async def shutdown(self, instance):
            calls.append("plugin-shutdown")
            raise RuntimeError("secondary plugin shutdown failure")

    async def broken_startup():
        calls.append("startup-hook")
        raise ValueError("primary startup failure")

    async def run():
        await bot.load_plugin(Plugin())
        bot.on_startup()(broken_startup)
        try:
            await bot.start()
        except ValueError as exc:
            assert str(exc) == "primary startup failure"
        else:
            raise AssertionError("startup failure must propagate")
        assert calls == ["plugin-setup", "startup-hook", "plugin-shutdown"]
        assert not bot.plugins.is_active("startup-cleanup")
        assert not bot.is_running
        assert bot._stop_event is None

    asyncio.run(run())


def test_plugin_shutdown_cannot_load_an_uninitialized_plugin():
    bot = Webot("test-token")
    calls = []
    rejected = []

    class LatePlugin:
        name = "late-plugin"

        async def setup(self, instance):
            calls.append("late-setup")

    class ShuttingDownPlugin:
        name = "shutting-down-plugin"

        async def setup(self, instance):
            calls.append("main-setup")

        async def shutdown(self, instance):
            try:
                await instance.load_plugin(LatePlugin())
            except RuntimeError as error:
                assert "shutting down" in str(error)
                rejected.append(True)

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [{
                    "type": "NewMessage",
                    "chat_id": "chat",
                    "new_message": {
                        "message_id": "message",
                        "sender_id": "user",
                        "text": "/stop",
                    },
                }]
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message(commands=["stop"])
    async def stop_handler(instance, message):
        await instance.stop()

    async def run():
        await bot.load_plugin(ShuttingDownPlugin())
        await bot.start()
        assert calls == ["main-setup"]
        assert rejected == [True]
        assert bot.get_plugins() == ["shutting-down-plugin"]
        assert not bot.plugins.is_active("shutting-down-plugin")

    asyncio.run(run())



def test_unload_is_rejected_while_plugin_setup_is_in_flight():
    bot = Webot("test-token")

    class Plugin:
        name = "setup-in-flight"

        def __init__(self):
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def setup(self, instance):
            self.started.set()
            await self.release.wait()

    async def run():
        plugin = Plugin()
        bot._running = True
        loading = asyncio.create_task(bot.load_plugin(plugin))
        await plugin.started.wait()
        try:
            await bot.unload_plugin(plugin.name)
        except RuntimeError as exc:
            assert "setup is running" in str(exc)
        else:
            raise AssertionError("unload must not race an in-flight setup")
        assert bot.get_plugins() == [plugin.name]
        plugin.release.set()
        assert await loading == plugin.name
        assert bot.plugins.is_active(plugin.name)
        bot._running = False

    asyncio.run(run())


def test_duplicate_unload_is_rejected_while_plugin_shutdown_is_in_flight():
    bot = Webot("test-token")

    class Plugin:
        name = "shutdown-in-flight"

        def __init__(self):
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def setup(self, instance):
            pass

        async def shutdown(self, instance):
            self.started.set()
            await self.release.wait()

    async def run():
        plugin = Plugin()
        await bot.load_plugin(plugin)
        bot._running = True
        await bot.plugins.setup_all()
        unloading = asyncio.create_task(bot.unload_plugin(plugin.name))
        await plugin.started.wait()
        try:
            await bot.unload_plugin(plugin.name)
        except RuntimeError as exc:
            assert "shutdown is running" in str(exc)
        else:
            raise AssertionError("a second unload must not run shutdown twice")
        plugin.release.set()
        assert await unloading is True
        assert bot.get_plugins() == []
        assert not bot.plugins.is_active(plugin.name)
        bot._running = False

    asyncio.run(run())



def test_shutdown_all_rejects_in_flight_setup_and_can_retry_after_setup():
    bot = Webot("test-token")

    class Plugin:
        name = "setup-shutdown-race"

        def __init__(self):
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def setup(self, instance):
            self.started.set()
            await self.release.wait()

    async def run():
        plugin = Plugin()
        await bot.load_plugin(plugin)
        setup_task = asyncio.create_task(bot.plugins.setup_all())
        await plugin.started.wait()
        try:
            await bot.plugins.shutdown_all()
        except RuntimeError as exc:
            assert "setup is running" in str(exc)
        else:
            raise AssertionError("shutdown_all must reject an in-flight setup")
        plugin.release.set()
        await setup_task
        assert bot.plugins.is_active(plugin.name)
        await bot.plugins.shutdown_all()
        assert not bot.plugins.is_active(plugin.name)

    asyncio.run(run())


def test_setup_and_unload_are_rejected_during_global_plugin_shutdown():
    bot = Webot("test-token")

    class Plugin:
        name = "global-shutdown-race"

        def __init__(self):
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def setup(self, instance):
            pass

        async def shutdown(self, instance):
            self.started.set()
            await self.release.wait()

    async def run():
        plugin = Plugin()
        await bot.load_plugin(plugin)
        await bot.plugins.setup_all()
        shutdown_task = asyncio.create_task(bot.plugins.shutdown_all())
        await plugin.started.wait()
        try:
            await bot.plugins.setup_all()
        except RuntimeError as exc:
            assert "shutdown_all is running" in str(exc)
        else:
            raise AssertionError("setup_all must not overlap shutdown_all")
        try:
            await bot.unload_plugin(plugin.name)
        except RuntimeError as exc:
            assert "shutdown_all is running" in str(exc)
        else:
            raise AssertionError("unload must not overlap shutdown_all")
        plugin.release.set()
        await shutdown_task
        assert not bot.plugins.is_active(plugin.name)

    asyncio.run(run())


def test_shutdown_all_propagates_cancellation_after_cleaning_remaining_plugins():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        def __init__(self, name, block=False):
            self.name = name
            self.block = block
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def setup(self, instance):
            pass

        async def shutdown(self, instance):
            calls.append(self.name)
            if self.block:
                self.started.set()
                await self.release.wait()

    async def run():
        first = Plugin("first")
        second = Plugin("second", block=True)
        await bot.load_plugin(first)
        await bot.load_plugin(second)
        await bot.plugins.setup_all()

        shutdown_task = asyncio.create_task(bot.plugins.shutdown_all())
        await second.started.wait()
        shutdown_task.cancel()
        try:
            await shutdown_task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("shutdown_all must propagate cancellation")

        assert calls == ["second", "first"]
        assert not bot.plugins.is_active("first")
        assert not bot.plugins.is_active("second")
        assert not bot.plugins._shutting_down

    asyncio.run(run())


def test_setup_all_failure_preserves_primary_error_and_allows_retry():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        name = "retryable-setup"

        def __init__(self):
            self.fail = True

        async def setup(self, instance):
            calls.append("setup")
            if self.fail:
                raise ValueError("primary setup failure")

        async def shutdown(self, instance):
            calls.append("cleanup")
            raise RuntimeError("secondary cleanup failure")

    async def run():
        plugin = Plugin()
        await bot.load_plugin(plugin)
        try:
            await bot.plugins.setup_all()
        except ValueError as exc:
            assert str(exc) == "primary setup failure"
        else:
            raise AssertionError("setup failure must propagate")

        assert bot.get_plugins() == [plugin.name]
        assert not bot.plugins.is_active(plugin.name)
        assert plugin.name not in bot.plugins._starting
        assert calls == ["setup", "cleanup"]

        plugin.fail = False
        await bot.plugins.setup_all()
        assert bot.plugins.is_active(plugin.name)
        assert calls == ["setup", "cleanup", "setup"]

    asyncio.run(run())


def test_start_setup_failure_cleans_prior_plugins_and_preserves_primary_error():
    bot = Webot("test-token")
    calls = []

    class HealthyPlugin:
        name = "healthy-before-failure"

        async def setup(self, instance):
            calls.append("healthy-setup")

        async def shutdown(self, instance):
            calls.append("healthy-shutdown")
            raise RuntimeError("secondary active-plugin shutdown failure")

    class BrokenPlugin:
        name = "broken-during-start"

        async def setup(self, instance):
            calls.append("broken-setup")
            raise ValueError("primary plugin setup failure")

        async def shutdown(self, instance):
            calls.append("broken-cleanup")
            raise RuntimeError("secondary failed-plugin cleanup failure")

    async def run():
        await bot.load_plugin(HealthyPlugin())
        await bot.load_plugin(BrokenPlugin())

        try:
            await bot.start()
        except ValueError as exc:
            assert str(exc) == "primary plugin setup failure"
        else:
            raise AssertionError("start must preserve the plugin setup failure")

        assert calls == [
            "healthy-setup",
            "broken-setup",
            "broken-cleanup",
            "healthy-shutdown",
        ]
        assert bot.get_plugins() == ["healthy-before-failure", "broken-during-start"]
        assert not bot.plugins.is_active("healthy-before-failure")
        assert not bot.plugins.is_active("broken-during-start")
        assert not bot.is_running
        assert bot._stop_event is None
        assert not bot._ready_event.is_set()

    asyncio.run(run())
