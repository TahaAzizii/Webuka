import asyncio

from webuka.router import Router


class StubBot:
    def __init__(self):
        self.calls = []
        self.errors = []

    async def _run_registered_handler(self, handler, context, *_args):
        await handler(self, context)

    async def _report_handler_error(self, error):
        self.errors.append(error)


def test_router_caches_native_registration_table_and_invalidates_on_register():
    router = Router()
    bot = StubBot()
    seen = []

    @router.event("FirstEvent")
    async def first(_bot, update):
        seen.append(update["type"])

    asyncio.run(router.dispatch(bot, {"type": "FirstEvent"}))
    first_table = router._native_table
    assert first_table is not None
    assert seen == ["FirstEvent"]

    @router.event("SecondEvent")
    async def second(_bot, update):
        seen.append(update["type"])

    assert router._native_table is None
    asyncio.run(router.dispatch(bot, {"type": "SecondEvent"}))
    assert router._native_table is not first_table
    assert seen == ["FirstEvent", "SecondEvent"]


def test_router_invalidates_native_registration_table_on_remove():
    router = Router()
    bot = StubBot()

    @router.event("CustomEvent")
    async def handler(_bot, _update):
        return None

    asyncio.run(router.dispatch(bot, {"type": "CustomEvent"}))
    assert router._native_table is not None

    assert router.remove_handler(handler) is True
    assert router._native_table is None
    assert router.remove_handler(handler) is False
    assert asyncio.run(router.dispatch(bot, {"type": "CustomEvent"})) == 0
