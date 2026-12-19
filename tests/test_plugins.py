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
