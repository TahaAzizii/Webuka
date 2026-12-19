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
