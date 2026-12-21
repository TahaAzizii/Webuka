import asyncio

import multiprocessing


def _acquire_lease_in_child_process(database_path, result_queue):
    async def acquire():
        store = SQLiteStateStore(database_path)
        token = await store.acquire_lease(
            "crash-recovery", "child-process", namespace="webuka.polling", ttl=0.25
        )
        result_queue.put(token)

    asyncio.run(acquire())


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



def test_state_stores_reject_invalid_ttl_values(tmp_path):
    stores = [
        MemoryStateStore(),
        SQLiteStateStore(str(tmp_path / "invalid-ttl.sqlite3")),
    ]
    invalid_values = (True, False, "1", 0, -1, 10**1000, float("nan"), float("inf"), float("-inf"))
    async def run():
        for store in stores:
            for ttl in invalid_values:
                try:
                    await store.set("key", "value", ttl=ttl)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"invalid ttl {ttl!r} should be rejected")

    asyncio.run(run())


def test_state_stores_reject_non_json_nan_values(tmp_path):
    stores = [
        MemoryStateStore(),
        SQLiteStateStore(str(tmp_path / "nan-state.sqlite3")),
    ]
    async def run():
        for store in stores:
            for value in (float("nan"), float("inf"), float("-inf")):
                try:
                    await store.set("key", value)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"non-standard JSON value {value!r} should be rejected")

    asyncio.run(run())



def test_sqlite_timeout_rejects_non_numeric_and_overflowing_values(tmp_path):
    for timeout in ("1", True, 10**1000, 0, -1, float("nan"), float("inf")):
        try:
            SQLiteStateStore(str(tmp_path / "bad-timeout.sqlite3"), timeout=timeout)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid SQLite timeout {timeout!r} must be rejected")


def test_state_clear_validates_namespace_for_both_backends(tmp_path):
    stores = [
        MemoryStateStore(),
        SQLiteStateStore(str(tmp_path / "clear-namespace.sqlite3")),
    ]

    async def run():
        for store in stores:
            for namespace in ("", 1):
                try:
                    await store.clear(namespace=namespace)
                except ValueError:
                    pass
                else:
                    raise AssertionError("invalid namespace must be rejected")

    asyncio.run(run())



def test_memory_store_stale_ttl_records_do_not_delete_replacements():
    store = MemoryStateStore(max_entries=2)

    async def run():
        await store.set("plain", "old", ttl=0.03)
        await store.set("plain", "new")
        await asyncio.sleep(0.05)
        assert await store.get("plain") == "new"
        assert await store.ttl("plain") is None

        await store.set("timed", "old", ttl=0.03)
        await store.set("timed", "new", ttl=0.20)
        await asyncio.sleep(0.05)
        assert await store.get("timed") == "new"
        remaining = await store.ttl("timed")
        assert remaining is not None and 0 < remaining <= 0.20

    asyncio.run(run())


def test_memory_store_none_default_and_capacity_reclamation():
    store = MemoryStateStore(max_entries=1)
    missing = {"missing": True}

    async def run():
        assert await store.get("absent", default=missing) is missing
        await store.set("present", None)
        assert await store.get("present", default=missing) is None
        assert len(store) == 1
        assert store.remaining_capacity == 0
        assert await store.delete("present")

        await store.set("expiring", "soon", ttl=0.03)
        await asyncio.sleep(0.05)
        assert await store.get("expiring") is None
        assert len(store) == 0
        assert store.remaining_capacity == 1
        await store.set("replacement", "available")
        assert await store.get("replacement") == "available"

    asyncio.run(run())


def test_memory_store_clear_namespace_and_global_clear():
    store = MemoryStateStore(max_entries=5)

    async def run():
        await store.set("one", 1, namespace="alpha")
        await store.set("two", 2, namespace="alpha", ttl=1)
        await store.set("three", 3, namespace="beta")
        assert await store.clear(namespace="alpha") == 2
        assert await store.get("one", namespace="alpha") is None
        assert await store.get("three", namespace="beta") == 3
        assert await store.clear() == 1
        assert len(store) == 0
        assert store.remaining_capacity == 5

    asyncio.run(run())


def test_sqlite_lease_is_exclusive_and_fencing_token_increases_after_release(tmp_path):
    path = str(tmp_path / "leases.sqlite3")
    first = SQLiteStateStore(path)
    second = SQLiteStateStore(path)

    async def run():
        token_a = await first.acquire_lease("poller", "worker-a", ttl=0.05)
        assert token_a == 1
        assert await second.acquire_lease("poller", "worker-b", ttl=10) is None

        assert await second.renew_lease("poller", "worker-b", token_a, ttl=10) is False
        assert await first.renew_lease("poller", "worker-a", token_a, ttl=10) is True
        assert await second.release_lease("poller", "worker-b", token_a) is False

        # Release retains the fencing counter; the next owner receives a new generation.
        assert await first.release_lease("poller", "worker-a", token_a) is True
        token_b = await second.acquire_lease("poller", "worker-b", ttl=10)
        assert token_b == 2
        assert await first.release_lease("poller", "worker-a", token_a) is False
        assert await second.release_lease("poller", "worker-b", token_b) is True

    asyncio.run(run())


def test_sqlite_lease_acquisition_is_atomic_across_store_instances(tmp_path):
    path = str(tmp_path / "atomic-leases.sqlite3")
    stores = [SQLiteStateStore(path) for _ in range(8)]

    async def run():
        results = await asyncio.gather(*(
            store.acquire_lease("same-poller", f"owner-{index}", ttl=30)
            for index, store in enumerate(stores)
        ))
        acquired = [token for token in results if token is not None]
        assert len(acquired) == 1
        assert acquired[0] == 1

    asyncio.run(run())


def test_sqlite_lease_rejects_invalid_owner_ttl_and_fencing_tokens(tmp_path):
    store = SQLiteStateStore(str(tmp_path / "invalid-leases.sqlite3"))

    async def run():
        for owner in ("", None, 1):
            try:
                await store.acquire_lease("poller", owner)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid lease owner accepted")
        for ttl in (True, 0, -1, float("inf")):
            try:
                await store.acquire_lease("poller", "worker", ttl=ttl)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid lease ttl accepted")
        for token in (True, 0, -1, "1"):
            try:
                await store.renew_lease("poller", "worker", token)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid fencing token accepted")

    asyncio.run(run())


def test_sqlite_expired_lease_can_be_acquired_with_new_fencing_token(tmp_path):
    store_a = SQLiteStateStore(str(tmp_path / "expired-lease.sqlite3"))
    store_b = SQLiteStateStore(str(tmp_path / "expired-lease.sqlite3"))

    async def run():
        first = await store_a.acquire_lease("poller", "owner-a", ttl=0.02)
        assert first == 1
        await asyncio.sleep(0.04)
        second = await store_b.acquire_lease("poller", "owner-b", ttl=10)
        assert second == 2
        assert await store_a.renew_lease("poller", "owner-a", first, ttl=10) is False
        assert await store_a.release_lease("poller", "owner-a", first) is False
        assert await store_b.release_lease("poller", "owner-b", second) is True

    asyncio.run(run())


def test_sqlite_lease_same_owner_reacquire_after_expiry_gets_new_fencing_token(tmp_path):
    store = SQLiteStateStore(str(tmp_path / "same-owner-expiry.sqlite3"))

    async def run():
        first = await store.acquire_lease("poller", "worker-a", ttl=0.02)
        assert first == 1
        await asyncio.sleep(0.04)
        second = await store.acquire_lease("poller", "worker-a", ttl=10)
        assert second == 2
        assert await store.release_lease("poller", "worker-a", first) is False
        assert await store.release_lease("poller", "worker-a", second) is True

    asyncio.run(run())


def test_sqlite_fenced_state_write_rejects_stale_owner_after_takeover(tmp_path):
    path = str(tmp_path / "fenced-state.sqlite3")
    old_owner = SQLiteStateStore(path)
    new_owner = SQLiteStateStore(path)

    async def run():
        old_token = await old_owner.acquire_lease("poller", "old", ttl=0.02)
        assert old_token == 1
        await asyncio.sleep(0.04)
        new_token = await new_owner.acquire_lease("poller", "new", ttl=30)
        assert new_token == 2

        assert await old_owner.set_with_lease(
            "cursor", "stale-cursor", "poller", "old", old_token,
            namespace="webuka.runtime",
        ) is False
        assert await new_owner.set_with_lease(
            "cursor", "current-cursor", "poller", "new", new_token,
            namespace="webuka.runtime",
        ) is True
        assert await old_owner.get("cursor", namespace="webuka.runtime") == "current-cursor"

    asyncio.run(run())


def test_sqlite_fenced_state_write_and_lease_takeover_are_serialized(tmp_path):
    path = str(tmp_path / "fenced-race.sqlite3")
    first = SQLiteStateStore(path)
    second = SQLiteStateStore(path)

    async def run():
        token = await first.acquire_lease("poller", "first", ttl=30)
        assert token == 1
        results = await asyncio.gather(
            first.set_with_lease(
                "cursor", "first-cursor", "poller", "first", token,
                namespace="webuka.runtime",
            ),
            second.acquire_lease("poller", "second", ttl=30),
        )
        # The atomic write either precedes takeover or is rejected after it;
        # it can never commit under a stale generation.
        assert results[1] is None
        assert results[0] is True
        assert await second.get("cursor", namespace="webuka.runtime") == "first-cursor"

    asyncio.run(run())


def test_sqlite_lease_recovers_after_owner_process_exits_without_release(tmp_path):
    database = str(tmp_path / "process-crash-recovery.sqlite3")
    context = multiprocessing.get_context("spawn")
    result_queue = context.Queue()
    process = context.Process(
        target=_acquire_lease_in_child_process,
        args=(database, result_queue),
    )
    process.start()
    try:
        child_token = result_queue.get(timeout=10)
        process.join(timeout=10)
        assert process.exitcode == 0
        assert child_token == 1

        # The child has exited without calling release_lease. The next process
        # can take over only after the persisted lease expiration.
        import time
        time.sleep(0.30)

        async def run():
            store = SQLiteStateStore(database)
            replacement_token = await store.acquire_lease(
                "crash-recovery", "replacement-process",
                namespace="webuka.polling", ttl=5,
            )
            assert replacement_token == 2

            assert await store.set_with_lease(
                "cursor", "stale", "crash-recovery", "child-process",
                child_token, namespace="webuka.runtime",
                lease_namespace="webuka.polling",
            ) is False
            assert await store.set_with_lease(
                "cursor", "fresh", "crash-recovery", "replacement-process",
                replacement_token, namespace="webuka.runtime",
                lease_namespace="webuka.polling",
            ) is True
            assert await store.get("cursor", namespace="webuka.runtime") == "fresh"

        asyncio.run(run())
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        result_queue.close()


def _race_for_sqlite_lease_in_child_process(database_path, start_event, result_queue, owner):
    if not start_event.wait(timeout=10):
        result_queue.put(("timeout", owner))
        return

    async def acquire():
        store = SQLiteStateStore(database_path)
        token = await store.acquire_lease(
            "process-race", owner, namespace="webuka.polling", ttl=5
        )
        result_queue.put((owner, token))

    asyncio.run(acquire())


def test_sqlite_lease_acquisition_is_exclusive_across_processes(tmp_path):
    database = str(tmp_path / "process-exclusive.sqlite3")
    context = multiprocessing.get_context("spawn")
    start_event = context.Event()
    result_queue = context.Queue()
    processes = [
        context.Process(
            target=_race_for_sqlite_lease_in_child_process,
            args=(database, start_event, result_queue, owner),
        )
        for owner in ("worker-a", "worker-b")
    ]
    for process in processes:
        process.start()

    try:
        start_event.set()
        results = [result_queue.get(timeout=15) for _ in processes]
        for process in processes:
            process.join(timeout=10)
            assert process.exitcode == 0

        assert {owner for owner, _ in results} == {"worker-a", "worker-b"}
        acquired = [(owner, token) for owner, token in results if token is not None]
        rejected = [(owner, token) for owner, token in results if token is None]
        assert len(acquired) == 1
        assert acquired[0][1] == 1
        assert len(rejected) == 1
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        result_queue.close()


def test_sqlite_lease_acquisition_surfaces_lock_timeout_and_recovers(tmp_path):
    import sqlite3

    path = str(tmp_path / "lease-lock-timeout.sqlite3")
    store = SQLiteStateStore(path, timeout=0.05)
    blocker = store._connect()
    blocker.execute("BEGIN IMMEDIATE")

    async def run():
        try:
            acquisition = asyncio.create_task(
                store.acquire_lease(
                    "locked", "worker", namespace="webuka.polling", ttl=5
                )
            )
            # SQLite waits in a worker thread; the asyncio event loop must
            # remain responsive while the database lock is held.
            await asyncio.wait_for(asyncio.sleep(0.01), timeout=0.03)
            try:
                await acquisition
            except sqlite3.OperationalError as exc:
                assert "locked" in str(exc).lower()
            else:
                raise AssertionError("lease acquisition unexpectedly bypassed SQLite write lock")
        finally:
            blocker.rollback()
            blocker.close()

        token = await store.acquire_lease(
            "locked", "worker", namespace="webuka.polling", ttl=5
        )
        assert token == 1

    asyncio.run(run())


def test_sqlite_fenced_write_surfaces_lock_timeout_without_partial_state(tmp_path):
    import sqlite3

    path = str(tmp_path / "fenced-write-lock.sqlite3")
    store = SQLiteStateStore(path, timeout=0.05)
    blocker = store._connect()
    blocker.execute("BEGIN IMMEDIATE")

    async def run():
        try:
            try:
                await store.set_with_lease(
                    "cursor", "should-not-write", "locked", "worker", 1,
                    namespace="webuka.runtime", lease_namespace="webuka.polling",
                )
            except sqlite3.OperationalError as exc:
                assert "locked" in str(exc).lower()
            else:
                raise AssertionError("fenced write unexpectedly bypassed SQLite write lock")
        finally:
            blocker.rollback()
            blocker.close()

        assert await store.get(
            "cursor", namespace="webuka.runtime"
        ) is None

        token = await store.acquire_lease(
            "locked", "worker", namespace="webuka.polling", ttl=5
        )
        assert token == 1
        assert await store.set_with_lease(
            "cursor", "committed", "locked", "worker", token,
            namespace="webuka.runtime", lease_namespace="webuka.polling",
        ) is True
        assert await store.get("cursor", namespace="webuka.runtime") == "committed"

    asyncio.run(run())


def test_webot_clears_lease_state_when_acquisition_raises(tmp_path, monkeypatch):
    async def fail_acquisition(*args, **kwargs):
        raise OSError("simulated storage failure")

    monkeypatch.setattr(SQLiteStateStore, "acquire_lease", fail_acquisition)
    bot = Webot(
        "test-token",
        state_db=str(tmp_path / "acquisition-error.sqlite3"),
        persist_offset=True,
        polling_lease_ttl=1,
    )

    async def run():
        try:
            await bot.start()
        except OSError as exc:
            assert "simulated storage failure" in str(exc)
        else:
            raise AssertionError("storage failure must abort Webot startup")

    asyncio.run(run())
    assert bot._polling_lease_owner is None
    assert bot._polling_lease_token is None
    assert bot.is_running is False


def test_webot_clears_lease_state_when_acquisition_is_rejected(tmp_path, monkeypatch):
    async def reject_acquisition(*args, **kwargs):
        return None

    monkeypatch.setattr(SQLiteStateStore, "acquire_lease", reject_acquisition)
    bot = Webot(
        "test-token",
        state_db=str(tmp_path / "acquisition-rejected.sqlite3"),
        persist_offset=True,
        polling_lease_ttl=1,
    )

    async def run():
        try:
            await bot.start()
        except RuntimeError as exc:
            assert "currently owns polling key" in str(exc)
        else:
            raise AssertionError("rejected lease acquisition must abort Webot startup")

    asyncio.run(run())
    assert bot._polling_lease_owner is None
    assert bot._polling_lease_token is None
    assert bot.is_running is False


def test_sqlite_fenced_write_rolls_back_after_persistence_error(tmp_path):
    import sqlite3

    path = str(tmp_path / "fenced-write-rollback.sqlite3")
    store = SQLiteStateStore(path)

    async def run():
        token = await store.acquire_lease(
            "poller", "worker", namespace="webuka.polling", ttl=30
        )
        assert token == 1
        await store.set("cursor", "last-known-good", namespace="webuka.runtime")

        connection = store._connect()
        try:
            connection.execute(
                "CREATE TRIGGER reject_cursor_update "
                "BEFORE UPDATE ON webuka_state "
                "WHEN OLD.namespace='webuka.runtime' AND OLD.state_key='cursor' "
                "BEGIN SELECT RAISE(ABORT, 'simulated persistence failure'); END"
            )
            connection.commit()
        finally:
            connection.close()

        try:
            await store.set_with_lease(
                "cursor", "must-not-commit", "poller", "worker", token,
                namespace="webuka.runtime", lease_namespace="webuka.polling",
            )
        except sqlite3.IntegrityError as exc:
            assert "simulated persistence failure" in str(exc)
        else:
            raise AssertionError("SQLite persistence failure must abort fenced write")

        # The failed transaction must leave the previous committed value intact.
        assert await store.get("cursor", namespace="webuka.runtime") == "last-known-good"

        connection = store._connect()
        try:
            connection.execute("DROP TRIGGER reject_cursor_update")
            connection.commit()
        finally:
            connection.close()

        assert await store.set_with_lease(
            "cursor", "recovered", "poller", "worker", token,
            namespace="webuka.runtime", lease_namespace="webuka.polling",
        ) is True
        assert await store.get("cursor", namespace="webuka.runtime") == "recovered"

    asyncio.run(run())


def test_sqlite_fenced_write_lock_wait_does_not_block_event_loop(tmp_path):
    import sqlite3

    path = str(tmp_path / "fenced-write-async-lock.sqlite3")
    store = SQLiteStateStore(path, timeout=0.05)
    blocker = store._connect()
    blocker.execute("BEGIN IMMEDIATE")

    async def run():
        try:
            operation = asyncio.create_task(
                store.set_with_lease(
                    "cursor", "value", "poller", "worker", 1,
                    namespace="webuka.runtime", lease_namespace="webuka.polling",
                )
            )
            # This coroutine must get scheduled while SQLite waits in its
            # worker thread for the write lock to time out.
            await asyncio.wait_for(asyncio.sleep(0.01), timeout=0.03)
            assert not operation.done()
            try:
                await operation
            except sqlite3.OperationalError as exc:
                assert "locked" in str(exc).lower()
            else:
                raise AssertionError("locked fenced write should time out")
        finally:
            blocker.rollback()
            blocker.close()

    asyncio.run(run())


def test_sqlite_store_refuses_invalid_database_without_overwriting_file(tmp_path):
    import sqlite3

    path = tmp_path / "not-a-database.sqlite3"
    original = b"this is deliberately not a SQLite database\\x00\\xff"
    path.write_bytes(original)

    try:
        SQLiteStateStore(str(path))
    except sqlite3.DatabaseError:
        pass
    else:
        raise AssertionError("invalid SQLite database must be rejected")

    assert path.read_bytes() == original


def test_memory_state_store_json_payload_is_normalized_before_native_storage():
    store = MemoryStateStore()

    async def run():
        await store.set("normalized", {"tuple": (1, 2), 3: "integer-key"})
        assert await store.get("normalized") == {
            "tuple": [1, 2],
            "3": "integer-key",
        }

    asyncio.run(run())


def test_sqlite_polling_dedup_writes_prune_expired_markers(tmp_path):
    import time

    store = SQLiteStateStore(str(tmp_path / "dedup-prune.sqlite3"))

    async def run():
        await store.set(
            "old-update", True, namespace="webuka.polling.dedup", ttl=0.01
        )
        await asyncio.sleep(0.03)
        await store.set(
            "new-update", True, namespace="webuka.polling.dedup", ttl=60
        )

        connection = store._connect()
        try:
            rows = connection.execute(
                "SELECT state_key FROM webuka_state "
                "WHERE namespace='webuka.polling.dedup' ORDER BY state_key"
            ).fetchall()
        finally:
            connection.close()

        assert rows == [("new-update",)]

    asyncio.run(run())

