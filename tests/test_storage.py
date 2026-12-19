import asyncio

from webuka import MemoryStateStore, SQLiteStateStore, StateCapacityError, Webot


def test_memory_state_store_namespace_ttl_and_capacity():
    store = MemoryStateStore(max_entries=3)

    async def run():
        await store.set("key", {"step": 1}, namespace="flow")
        await store.set("temp", "value", ttl=0.01)
        assert await store.get("key", namespace="flow") == {"step": 1}
        assert await store.get("key") is None
        await asyncio.sleep(0.02)
        assert await store.get("temp") is None

        await store.set("other", 2)
        await store.set("third", 3)
        try:
            await store.set("fourth", 4)
        except StateCapacityError:
            pass
        else:
            raise AssertionError("state capacity must be enforced")

        assert await store.delete("other")
        assert await store.clear(namespace="flow") == 1

    asyncio.run(run())


def test_sqlite_state_persists_between_instances(tmp_path):
    path = str(tmp_path / "state.sqlite3")
    first = SQLiteStateStore(path)
    second = SQLiteStateStore(path)

    async def run():
        await first.set("user:1", {"step": "confirm"}, namespace="signup")
        assert await second.get("user:1", namespace="signup") == {"step": "confirm"}
        assert await second.delete("user:1", namespace="signup")
        assert await first.get("user:1", namespace="signup") is None

    asyncio.run(run())


def test_webot_defaults_to_memory_state_store():
    bot = Webot("test-token")
    assert isinstance(bot.state, MemoryStateStore)


def test_sqlite_busy_timeout_uses_configured_value(tmp_path):
    store = SQLiteStateStore(str(tmp_path / "timeout.sqlite3"), timeout=1.25)
    connection = store._connect()
    try:
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 1250
    finally:
        connection.close()



def test_state_stores_reject_non_json_numbers_and_invalid_ttls(tmp_path):
    stores = [
        MemoryStateStore(),
        SQLiteStateStore(str(tmp_path / "strict-json.sqlite3")),
    ]

    async def run():
        for store in stores:
            for value in (float("nan"), float("inf"), float("-inf")):
                try:
                    await store.set("bad-number", value)
                except ValueError:
                    pass
                else:
                    raise AssertionError("non-standard JSON numbers must be rejected")

            for ttl in (True, False, "1", float("nan"), float("inf"), 0, -1):
                try:
                    await store.set("bad-ttl", "value", ttl=ttl)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"invalid TTL must be rejected: {ttl!r}")

    asyncio.run(run())


def test_state_store_clear_validates_namespace(tmp_path):
    stores = [
        MemoryStateStore(),
        SQLiteStateStore(str(tmp_path / "namespace.sqlite3")),
    ]

    async def run():
        for store in stores:
            for namespace in ("", 1, False):
                try:
                    await store.clear(namespace=namespace)
                except ValueError:
                    pass
                else:
                    raise AssertionError("invalid namespace must be rejected")

    asyncio.run(run())
