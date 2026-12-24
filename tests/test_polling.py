import asyncio

from webuka import Webot


def test_polling_deduplicates_stable_update_ids_across_sqlite_restart(tmp_path):
    database = str(tmp_path / "polling-dedup.sqlite3")
    calls = []

    async def run():
        first = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="dedup-restart",
        )

        async def record_first(update):
            calls.append(("first", update["update_id"]))

        first._dispatch_update = record_first
        update = {"type": "NewMessage", "update_id": "provider-100"}
        await first._dispatch_polling_update(update)

        restarted = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="dedup-restart",
        )

        async def record_restarted(update):
            calls.append(("restarted", update["update_id"]))

        restarted._dispatch_update = record_restarted
        await restarted._dispatch_polling_update(update)

    asyncio.run(run())
    assert calls == [("first", "provider-100")]


def test_polling_dedup_identity_uses_normalized_offset_key():
    plain = Webot("test-token", offset_key="polling")
    padded = Webot("test-token", offset_key=" polling ")
    assert plain.offset_key == padded.offset_key == "polling"
    assert plain._polling_dedup_identity == padded._polling_dedup_identity


def test_polling_dedup_storage_failure_prevents_offset_commit(tmp_path, monkeypatch):
    from webuka.storage import SQLiteStateStore

    bot = Webot(
        "test-token", state_db=str(tmp_path / "dedup-no-cursor.sqlite3"),
        persist_offset=True, offset_key="dedup-no-cursor",
    )
    original_set = SQLiteStateStore.set
    handled = []

    async def failing_dedup_set(self, key, value, *, namespace="default", ttl=None):
        if namespace == "webuka.polling.dedup":
            raise OSError("cannot persist delivery marker")
        return await original_set(self, key, value, namespace=namespace, ttl=ttl)

    monkeypatch.setattr(SQLiteStateStore, "set", failing_dedup_set)

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [{
                    "update_id": "cursor-blocked",
                    "type": "NewMessage",
                    "chat_id": "chat-1",
                    "new_message": {"message_id": "m1", "sender_id": "u1", "text": "hello"},
                }],
                "next_offset_id": "must-not-commit",
            }
        }

    async def record(update):
        handled.append(update["update_id"])

    bot.get_updates = fake_get_updates
    bot._dispatch_update = record

    async def run():
        try:
            await bot.start()
        except OSError as exc:
            assert str(exc) == "cannot persist delivery marker"
        else:
            raise AssertionError("dedup persistence failure must stop polling")

    asyncio.run(run())
    assert handled == ["cursor-blocked"]
    assert bot._offset_id is None
    stored_offset = asyncio.run(
        bot.state.get("polling", namespace="webuka.runtime", default=None)
    )
    assert stored_offset is None


def test_polling_dedup_sqlite_read_failure_does_not_dispatch(tmp_path):
    from webuka.storage import SQLiteStateStore

    bot = Webot("test-token", state_db=str(tmp_path / "dedup-read-failure.sqlite3"))
    original_get = SQLiteStateStore.get
    dispatched = []

    async def failing_get(self, key, *, namespace="default", default=None):
        if namespace == "webuka.polling.dedup":
            raise OSError("dedup storage read failed")
        return await original_get(self, key, namespace=namespace, default=default)

    async def record(update):
        dispatched.append(update["update_id"])

    SQLiteStateStore.get = failing_get
    bot._dispatch_update = record
    try:
        async def run():
            try:
                await bot._dispatch_polling_update({"update_id": "read-failure"})
            except OSError as exc:
                assert str(exc) == "dedup storage read failed"
            else:
                raise AssertionError("dedup read failure must propagate")

        asyncio.run(run())
    finally:
        SQLiteStateStore.get = original_get

    assert dispatched == []
    assert not bot._polling_seen_updates


def test_polling_dedup_sqlite_write_failure_is_retryable_and_uncommitted(tmp_path):
    from webuka.storage import SQLiteStateStore

    bot = Webot("test-token", state_db=str(tmp_path / "dedup-write-failure.sqlite3"))
    original_set = SQLiteStateStore.set
    calls = []

    async def failing_set(self, key, value, *, namespace="default", ttl=None):
        if namespace == "webuka.polling.dedup":
            raise OSError("dedup storage write failed")
        return await original_set(self, key, value, namespace=namespace, ttl=ttl)

    async def record(update):
        calls.append(update["update_id"])

    SQLiteStateStore.set = failing_set
    bot._dispatch_update = record
    try:
        async def first_attempt():
            try:
                await bot._dispatch_polling_update({"update_id": "write-failure"})
            except OSError as exc:
                assert str(exc) == "dedup storage write failed"
            else:
                raise AssertionError("dedup write failure must propagate")

        asyncio.run(first_attempt())
    finally:
        SQLiteStateStore.set = original_set

    assert calls == ["write-failure"]
    assert not bot._polling_seen_updates

    async def retry():
        await bot._dispatch_polling_update({"update_id": "write-failure"})

    asyncio.run(retry())
    assert calls == ["write-failure", "write-failure"]


def test_polling_does_not_deduplicate_without_stable_update_id():
    bot = Webot("test-token")
    calls = []

    async def record(update):
        calls.append(update)

    bot._dispatch_update = record

    async def run():
        update = {"type": "NewMessage", "chat_id": "chat"}
        await bot._dispatch_polling_update(update)
        await bot._dispatch_polling_update(update)

    asyncio.run(run())
    assert len(calls) == 2


def test_polling_does_not_deduplicate_unstable_update_id_types():
    bot = Webot("test-token")
    calls = []

    async def record(update):
        calls.append(update)

    bot._dispatch_update = record

    async def run():
        for invalid_id in (True, 1.5, {"id": 1}, ["id"]):
            update = {"type": "NewMessage", "update_id": invalid_id}
            await bot._dispatch_polling_update(update)
            await bot._dispatch_polling_update(update)

    asyncio.run(run())
    assert len(calls) == 8


def test_polling_dedup_expires_each_id_independently_of_lru_order(monkeypatch):
    import webuka

    now = [100.0]
    monkeypatch.setattr(webuka.time, "monotonic", lambda: now[0])
    bot = Webot("test-token")
    calls = []

    async def record(update):
        calls.append(update["update_id"])

    bot._dispatch_update = record

    async def run():
        await bot._dispatch_polling_update({"update_id": "old-a"})
        await bot._dispatch_polling_update({"update_id": "old-b"})
        now[0] += bot._polling_dedup_ttl / 2
        await bot._dispatch_polling_update({"update_id": "fresh-c"})
        # Move old-a to the LRU tail without refreshing its original expiry.
        await bot._dispatch_polling_update({"update_id": "old-a"})
        now[0] += bot._polling_dedup_ttl / 2 + 1
        await bot._dispatch_polling_update({"update_id": "old-a"})

    asyncio.run(run())
    assert calls == ["old-a", "old-b", "fresh-c", "old-a"]


def test_polling_failed_dispatch_is_not_marked_as_processed(tmp_path):
    database = str(tmp_path / "polling-dedup-retry.sqlite3")
    bot = Webot(
        "test-token", state_db=database, persist_offset=True,
        offset_key="dedup-retry",
    )
    calls = []

    async def flaky_dispatch(update):
        calls.append(update["update_id"])
        if len(calls) == 1:
            raise RuntimeError("temporary handler failure")

    bot._dispatch_update = flaky_dispatch

    async def run():
        update = {"type": "NewMessage", "update_id": "provider-101"}
        try:
            await bot._dispatch_polling_update(update)
        except RuntimeError as exc:
            assert "temporary handler failure" in str(exc)
        else:
            raise AssertionError("handler failure must propagate")
        await bot._dispatch_polling_update(update)

    asyncio.run(run())
    assert calls == ["provider-101", "provider-101"]


def test_concurrent_duplicate_polling_updates_dispatch_once():
    bot = Webot("test-token")
    calls = []
    entered = asyncio.Event()
    release = asyncio.Event()

    async def record(update):
        calls.append(update["update_id"])
        entered.set()
        await release.wait()

    bot._dispatch_update = record

    async def run():
        update = {"type": "NewMessage", "update_id": "provider-concurrent"}
        first = asyncio.create_task(bot._dispatch_polling_update(update))
        await entered.wait()
        second = asyncio.create_task(bot._dispatch_polling_update(update))
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second)

    asyncio.run(run())
    assert calls == ["provider-concurrent"]


def test_start_polls_updates_and_stops_cleanly():
    bot = Webot("test-token")
    calls = []

    async def fake_get_updates(*, offset_id=None, limit=None):
        calls.append((offset_id, limit))
        return {
            "status": "OK",
            "data": {
                "updates": [{
                    "type": "NewMessage",
                    "chat_id": "c",
                    "new_message": {"message_id": "m", "sender_id": "u", "text": "/stop"},
                }],
                "next_offset_id": "offset-2",
            },
        }

    bot.get_updates = fake_get_updates

    @bot.on_message(commands=["stop"])
    async def stop_handler(instance, message):
        await instance.stop()

    asyncio.run(bot.start(poll_interval=0.01))
    assert calls == [(None, 100)]
    assert bot._offset_id == "offset-2"
    assert not bot.is_running


def test_polling_retries_transient_transport_failure():
    from webuka import TransportError

    bot = Webot("test-token")
    calls = []

    async def fake_get_updates(*, offset_id=None, limit=None):
        calls.append(offset_id)
        if len(calls) == 1:
            raise TransportError("temporary network interruption")
        return {
            "data": {
                "updates": [{
                    "type": "NewMessage",
                    "chat_id": "c",
                    "new_message": {"message_id": "m", "sender_id": "u", "text": "/stop"},
                }],
                "next_offset_id": "offset-after-retry",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message(commands=["stop"])
    async def stop_handler(instance, message):
        await instance.stop()

    asyncio.run(bot.start(retry_initial_delay=0.001, retry_max_delay=0.01))
    assert calls == [None, None]
    assert bot._offset_id == "offset-after-retry"


def test_polling_retries_only_explicitly_retryable_api_errors():
    from webuka import APIError

    bot = Webot("test-token")
    calls = []

    async def fake_get_updates(*, offset_id=None, limit=None):
        calls.append(offset_id)
        if len(calls) == 1:
            raise APIError("temporary API unavailable", retryable=True)
        return {
            "data": {
                "updates": [{
                    "type": "NewMessage",
                    "chat_id": "c",
                    "new_message": {
                        "message_id": "m", "sender_id": "u", "text": "/stop"
                    },
                }],
                "next_offset_id": "api-retry-offset",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message(commands=["stop"])
    async def stop_handler(instance, message):
        await instance.stop()

    asyncio.run(bot.start(retry_initial_delay=0.001, retry_max_delay=0.01))
    assert calls == [None, None]
    assert bot._offset_id == "api-retry-offset"


def test_polling_does_not_retry_non_retryable_api_errors():
    from webuka import APIError

    bot = Webot("test-token")
    calls = []

    async def fake_get_updates(**kwargs):
        calls.append(1)
        raise APIError("invalid polling request", retryable=False)

    bot.get_updates = fake_get_updates

    async def run():
        try:
            await bot.start(retry_initial_delay=0.001, retry_max_delay=0.01)
        except APIError as exc:
            assert "invalid polling request" in str(exc)
        else:
            raise AssertionError("non-retryable API errors must propagate")

    asyncio.run(run())
    assert calls == [1]
    assert not bot.is_running


def test_polling_retries_rate_limit_but_not_permanent_http_errors():
    from webuka import HTTPError

    bot = Webot("test-token")
    calls = []

    async def fake_get_updates(*, offset_id=None, limit=None):
        calls.append(1)
        if len(calls) == 1:
            raise HTTPError("rate limited", status_code=429)
        return {
            "data": {
                "updates": [{
                    "type": "NewMessage",
                    "chat_id": "c",
                    "new_message": {"message_id": "m", "sender_id": "u", "text": "/stop"},
                }],
                "next_offset_id": "offset-3",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message(commands=["stop"])
    async def stop_handler(instance, message):
        await instance.stop()

    asyncio.run(bot.start(retry_initial_delay=0.001, retry_max_delay=0.01))
    assert len(calls) == 2

    bot2 = Webot("test-token")

    async def bad_request(**kwargs):
        raise HTTPError("bad request", status_code=400)

    bot2.get_updates = bad_request
    try:
        asyncio.run(bot2.start(retry_initial_delay=0.001, retry_max_delay=0.01))
    except HTTPError as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("permanent HTTP errors must not be retried")


def test_concurrent_polling_duplicate_retries_after_leader_cancellation():
    bot = Webot("test-token")
    calls = []
    first_started = asyncio.Event()
    release_first = asyncio.Event()

    async def dispatch(update):
        calls.append(update["update_id"])
        if len(calls) == 1:
            first_started.set()
            await release_first.wait()

    bot._dispatch_update = dispatch

    async def run():
        update = {"update_id": "cancelled-leader"}
        leader = asyncio.create_task(bot._dispatch_polling_update(update))
        await first_started.wait()
        follower = asyncio.create_task(bot._dispatch_polling_update(update))
        await asyncio.sleep(0)
        leader.cancel()
        try:
            await leader
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("leader cancellation must propagate")
        await asyncio.wait_for(follower, timeout=1)
        assert calls == ["cancelled-leader", "cancelled-leader"]
        assert not bot._polling_inflight_updates

    asyncio.run(run())


def test_cancelling_duplicate_waiter_does_not_cancel_dispatch_leader():
    bot = Webot("test-token")
    calls = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def dispatch(update):
        calls.append(update["update_id"])
        started.set()
        await release.wait()

    bot._dispatch_update = dispatch

    async def run():
        update = {"update_id": "cancelled-waiter"}
        leader = asyncio.create_task(bot._dispatch_polling_update(update))
        await started.wait()
        waiter = asyncio.create_task(bot._dispatch_polling_update(update))
        await asyncio.sleep(0)
        waiter.cancel()
        try:
            await waiter
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("waiter cancellation must propagate")
        release.set()
        await leader
        assert calls == ["cancelled-waiter"]
        assert not bot._polling_inflight_updates

    asyncio.run(run())


def test_concurrent_polling_duplicate_retries_after_leader_failure():
    bot = Webot("test-token")
    calls = []
    first_started = asyncio.Event()
    release_first = asyncio.Event()

    async def flaky_dispatch(update):
        calls.append(update["update_id"])
        if len(calls) == 1:
            first_started.set()
            await release_first.wait()
            raise RuntimeError("first dispatch failed")

    bot._dispatch_update = flaky_dispatch

    async def run():
        update = {"update_id": "concurrent-failure"}
        leader = asyncio.create_task(bot._dispatch_polling_update(update))
        await first_started.wait()
        follower = asyncio.create_task(bot._dispatch_polling_update(update))
        await asyncio.sleep(0)
        release_first.set()
        results = await asyncio.gather(leader, follower, return_exceptions=True)
        assert isinstance(results[0], RuntimeError)
        assert results[1] is None

    asyncio.run(run())
    assert calls == ["concurrent-failure", "concurrent-failure"]
    assert not bot._polling_inflight_updates


def test_polling_loop_deduplicates_same_and_repeated_batches():
    bot = Webot("test-token")
    request_offsets = []
    handled = []

    update = {
        "update_id": 7001,
        "type": "NewMessage",
        "chat_id": "chat-1",
        "new_message": {
            "message_id": "message-1",
            "sender_id": "user-1",
            "text": "hello",
        },
    }

    async def fake_get_updates(*, offset_id=None, limit=None):
        request_offsets.append(offset_id)
        if len(request_offsets) == 1:
            return {
                "data": {
                    "updates": [update, dict(update)],
                    "next_offset_id": "cursor-1",
                }
            }
        await bot.stop()
        return {
            "data": {
                "updates": [dict(update)],
                "next_offset_id": "cursor-2",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message()
    async def record(instance, message):
        handled.append(message.message_id)

    asyncio.run(bot.start())
    assert request_offsets == [None, "cursor-1"]
    assert handled == ["message-1"]
    assert bot._offset_id == "cursor-2"


def test_polling_preserves_fifo_for_nested_new_and_edited_messages():
    bot = Webot("test-token")
    seen = []

    async def fake_get_updates(*, offset_id=None, limit=None):
        return {
            "data": {
                "updates": [
                    {
                        "type": "NewMessage",
                        "new_message": {
                            "chat_id": "same-chat",
                            "message_id": "m1",
                            "sender_id": "u",
                            "text": "first",
                        },
                    },
                    {
                        "type": "UpdatedMessage",
                        "updated_message": {
                            "chat_id": "same-chat",
                            "message_id": "m1",
                            "sender_id": "u",
                            "text": "edited",
                        },
                    },
                ],
                "next_offset_id": "offset-fifo",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message()
    async def on_new(instance, message):
        await asyncio.sleep(0.01)
        seen.append(("new", message.text))

    @bot.on_edited_message()
    async def on_edited(instance, message):
        seen.append(("edited", message.text))
        await instance.stop()

    asyncio.run(bot.start())
    assert seen == [("new", "first"), ("edited", "edited")]
    assert bot._offset_id == "offset-fifo"


def test_stop_interrupts_an_in_flight_poll_request():
    bot = Webot("test-token")
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked_get_updates(**kwargs):
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    bot.get_updates = blocked_get_updates

    async def run():
        task = asyncio.create_task(bot.start())
        await entered.wait()
        await bot.stop()
        await asyncio.wait_for(task, timeout=0.2)
        assert cancelled.is_set()
        assert not bot.is_running

    asyncio.run(run())


def test_stop_interrupts_idle_poll_interval():
    bot = Webot("test-token")
    calls = []

    async def empty_get_updates(**kwargs):
        calls.append(1)
        return {"data": {"updates": []}}

    bot.get_updates = empty_get_updates

    async def run():
        task = asyncio.create_task(bot.start(poll_interval=30))
        while not calls:
            await asyncio.sleep(0)
        await bot.stop()
        await asyncio.wait_for(task, timeout=0.2)

    asyncio.run(run())


def test_cancelling_start_cleans_up_polling_child_tasks():
    bot = Webot("test-token")
    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def blocked_get_updates(**kwargs):
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    bot.get_updates = blocked_get_updates

    async def run():
        task = asyncio.create_task(bot.start())
        await entered.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("start cancellation must propagate")
        assert cancelled.is_set()
        assert not bot.is_running
        assert bot._stop_event is None

    asyncio.run(run())


def test_plugin_shutdown_runs_even_if_shutdown_handler_raises(monkeypatch):
    bot = Webot("test-token")
    shutdown_called = []

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [{
                    "type": "NewMessage",
                    "chat_id": "c",
                    "new_message": {"message_id": "m", "sender_id": "u", "text": "/stop"},
                }]
            }
        }

    async def plugin_shutdown():
        shutdown_called.append(True)

    bot.get_updates = fake_get_updates
    monkeypatch.setattr(type(bot.plugins), "shutdown_all", lambda self: plugin_shutdown())

    @bot.on_message(commands=["stop"])
    async def stop_handler(instance, message):
        await instance.stop()

    @bot.on_shutdown()
    async def broken_shutdown():
        raise RuntimeError("shutdown callback failed")

    try:
        asyncio.run(bot.start())
    except RuntimeError as exc:
        assert str(exc) == "shutdown callback failed"
    else:
        raise AssertionError("shutdown callback error must propagate")

    assert shutdown_called == [True]
    assert bot._stop_event is None


def test_failed_update_batch_cancels_and_drains_other_chat_dispatchers():
    bot = Webot("test-token")
    cancelled = asyncio.Event()
    entered = asyncio.Event()

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [
                    {"type": "NewMessage", "chat_id": "bad", "new_message": {"chat_id": "bad"}},
                    {"type": "NewMessage", "chat_id": "slow", "new_message": {"chat_id": "slow"}},
                ],
                "next_offset_id": "must-not-commit",
            }
        }

    async def dispatch(update):
        chat = update["chat_id"]
        if chat == "bad":
            await entered.wait()
            raise RuntimeError("handler dispatch failed")
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    bot.get_updates = fake_get_updates
    bot._dispatch_update = dispatch

    async def run():
        try:
            await bot.start()
        except RuntimeError as exc:
            assert str(exc) == "handler dispatch failed"
        else:
            raise AssertionError("failed update batch must propagate")
        assert cancelled.is_set()
        assert bot._offset_id is None
        assert not bot.is_running
        await asyncio.sleep(0)
        current = asyncio.current_task()
        assert not [
            task for task in asyncio.all_tasks()
            if task is not current and not task.done()
        ]

    asyncio.run(run())

def test_shutdown_failure_does_not_mask_primary_polling_error():
    from webuka import ProtocolError

    bot = Webot("test-token")

    async def broken_get_updates(**kwargs):
        raise ProtocolError("primary polling failure")

    bot.get_updates = broken_get_updates

    @bot.on_shutdown()
    async def broken_shutdown():
        raise RuntimeError("secondary shutdown failure")

    async def run():
        try:
            await bot.start()
        except ProtocolError as exc:
            assert str(exc).endswith("primary polling failure")
        else:
            raise AssertionError("the primary polling error must propagate")
        assert bot._stop_event is None
        assert not bot.is_running

    asyncio.run(run())



def test_normal_stop_cancels_and_drains_registered_background_tasks():
    bot = Webot("test-token")
    background_started = asyncio.Event()
    background_cancelled = asyncio.Event()

    async def background_work():
        background_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            background_cancelled.set()
            raise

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
        task = instance.add_task(background_work())
        await background_started.wait()
        await instance.stop()

    async def run():
        await bot.start()
        assert background_cancelled.is_set()
        assert not bot._background_tasks
        assert not bot.is_running
        await asyncio.sleep(0)
        current = asyncio.current_task()
        assert not [
            task for task in asyncio.all_tasks()
            if task is not current and not task.done()
        ]

    asyncio.run(run())


def test_shutdown_rejects_new_background_tasks_from_cancellation_cleanup():
    bot = Webot("test-token")
    started = asyncio.Event()
    rejected = asyncio.Event()
    coroutine_closed = asyncio.Event()

    async def late_work():
        try:
            await asyncio.Event().wait()
        finally:
            coroutine_closed.set()

    async def background_work():
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            pending = late_work()
            try:
                bot.add_task(pending)
            except RuntimeError as error:
                assert "shutting down" in str(error)
                rejected.set()
                assert pending.cr_frame is None
            else:
                raise AssertionError("shutdown must reject newly submitted tasks")
            raise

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
        instance.add_task(background_work())
        await started.wait()
        await instance.stop()

    async def run():
        await bot.start()
        assert rejected.is_set()
        assert not coroutine_closed.is_set()
        assert not bot._background_tasks
        assert bot._background_tasks_closing

    asyncio.run(run())


def test_concurrent_start_is_rejected_and_repeated_stop_is_idempotent():
    bot = Webot("test-token")
    poll_entered = asyncio.Event()
    poll_cancelled = asyncio.Event()
    stop_calls = []

    async def blocked_get_updates(**kwargs):
        poll_entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            poll_cancelled.set()
            raise

    bot.get_updates = blocked_get_updates

    async def run():
        first_start = asyncio.create_task(bot.start())
        await poll_entered.wait()

        try:
            await bot.start()
        except RuntimeError as exc:
            assert "already running" in str(exc)
        else:
            raise AssertionError("a concurrent start must be rejected")

        await bot.stop()
        stop_calls.append("first")
        await bot.stop()
        stop_calls.append("second")

        await asyncio.wait_for(first_start, timeout=0.5)
        assert stop_calls == ["first", "second"]
        assert poll_cancelled.is_set()
        assert not bot.is_running
        assert bot._stop_event is None
        assert not bot._ready_event.is_set()

    asyncio.run(run())


def test_cancelling_startup_handler_runs_shutdown_cleanup_and_propagates():
    bot = Webot("test-token")
    startup_entered = asyncio.Event()
    startup_cancelled = asyncio.Event()
    cleanup_order = []

    class Plugin:
        name = "startup-cancel-plugin"

        async def setup(self, instance):
            cleanup_order.append("plugin-setup")

        async def shutdown(self, instance):
            cleanup_order.append("plugin-shutdown")

    async def blocked_startup():
        startup_entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            startup_cancelled.set()
            raise

    @bot.on_startup()
    async def startup():
        await blocked_startup()

    @bot.on_shutdown()
    async def shutdown():
        cleanup_order.append("shutdown-handler")

    async def run():
        await bot.load_plugin(Plugin())
        task = asyncio.create_task(bot.start())
        await startup_entered.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("startup cancellation must propagate")

        assert startup_cancelled.is_set()
        assert cleanup_order == [
            "plugin-setup",
            "shutdown-handler",
            "plugin-shutdown",
        ]
        assert not bot.plugins.is_active("startup-cancel-plugin")
        assert not bot.is_running
        assert bot._stop_event is None
        assert not bot._ready_event.is_set()

    asyncio.run(run())


def test_startup_handler_failure_runs_plugin_cleanup_and_preserves_error():
    bot = Webot("test-token")
    calls = []

    class Plugin:
        name = "startup-failure-plugin"

        async def setup(self, instance):
            calls.append("setup")

        async def shutdown(self, instance):
            calls.append("plugin-shutdown")

    @bot.on_startup()
    async def broken_startup():
        raise ValueError("startup handler failed")

    @bot.on_shutdown()
    async def shutdown():
        calls.append("shutdown-handler")

    async def run():
        await bot.load_plugin(Plugin())
        try:
            await bot.start()
        except ValueError as exc:
            assert str(exc) == "startup handler failed"
        else:
            raise AssertionError("startup handler failure must propagate")

        assert calls == ["setup", "shutdown-handler", "plugin-shutdown"]
        assert not bot.plugins.is_active("startup-failure-plugin")
        assert not bot.is_running
        assert bot._stop_event is None
        assert not bot._ready_event.is_set()

    asyncio.run(run())


def test_cancellation_during_shutdown_handler_still_cleans_plugins():
    bot = Webot("test-token")
    shutdown_entered = asyncio.Event()
    cleanup_order = []

    class Plugin:
        name = "shutdown-cancel-plugin"

        async def setup(self, instance):
            cleanup_order.append("plugin-setup")

        async def shutdown(self, instance):
            cleanup_order.append("plugin-shutdown")

    @bot.on_shutdown()
    async def blocked_shutdown():
        cleanup_order.append("shutdown-handler-enter")
        shutdown_entered.set()
        await asyncio.Event().wait()

    async def run():
        await bot.load_plugin(Plugin())

        async def fake_get_updates(**kwargs):
            return {"data": {"updates": []}}

        bot.get_updates = fake_get_updates
        task = asyncio.create_task(bot.start())
        await shutdown_entered.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancellation during shutdown must propagate")

        assert cleanup_order == [
            "plugin-setup",
            "shutdown-handler-enter",
            "plugin-shutdown",
        ]
        assert not bot.plugins.is_active("shutdown-cancel-plugin")
        assert not bot.is_running
        assert bot._stop_event is None
        assert not bot._ready_event.is_set()

    asyncio.run(run())


def test_all_shutdown_handlers_and_plugins_run_after_multiple_failures():
    bot = Webot("test-token")
    calls = []

    class FirstPlugin:
        name = "first-shutdown-error-plugin"

        async def setup(self, instance):
            calls.append("first-setup")

        async def shutdown(self, instance):
            calls.append("first-plugin-shutdown")
            raise RuntimeError("first plugin shutdown error")

    class SecondPlugin:
        name = "second-shutdown-error-plugin"

        async def setup(self, instance):
            calls.append("second-setup")

        async def shutdown(self, instance):
            calls.append("second-plugin-shutdown")
            raise ValueError("second plugin shutdown error")

    @bot.on_shutdown()
    async def first_shutdown_handler():
        calls.append("first-handler")
        raise LookupError("first handler error")

    @bot.on_shutdown()
    async def second_shutdown_handler():
        calls.append("second-handler")
        raise OSError("second handler error")

    async def run():
        await bot.load_plugin(FirstPlugin())
        await bot.load_plugin(SecondPlugin())

        async def fake_get_updates(**kwargs):
            return {"data": {"updates": []}}

        bot.get_updates = fake_get_updates
        try:
            await bot.start()
        except LookupError as exc:
            assert str(exc) == "first handler error"
        else:
            raise AssertionError("the first shutdown failure must propagate")

        assert calls == [
            "first-setup",
            "second-setup",
            "first-handler",
            "second-handler",
            "second-plugin-shutdown",
            "first-plugin-shutdown",
        ]
        assert not bot.plugins.is_active("first-shutdown-error-plugin")
        assert not bot.plugins.is_active("second-shutdown-error-plugin")
        assert not bot.is_running
        assert bot._stop_event is None
        assert not bot._ready_event.is_set()

    asyncio.run(run())


def test_shutdown_cancels_and_drains_background_error_reporting_task():
    bot = Webot("test-token")
    error_report_entered = asyncio.Event()
    error_report_cancelled = asyncio.Event()

    @bot.on_error()
    async def blocked_error_report(instance, error):
        error_report_entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            error_report_cancelled.set()
            raise

    async def failing_background_work():
        raise RuntimeError("background task failed")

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
        instance.add_task(failing_background_work())
        await error_report_entered.wait()
        await instance.stop()

    async def run():
        await bot.start()
        assert error_report_cancelled.is_set()
        assert not bot._background_tasks
        await asyncio.sleep(0)
        current = asyncio.current_task()
        assert not [
            task for task in asyncio.all_tasks()
            if task is not current and not task.done()
        ]

    asyncio.run(run())


def test_background_error_handler_failure_reaches_loop_exception_handler():
    bot = Webot("test-token")
    reported = []

    async def broken_error_handler(instance, error):
        raise ValueError("error handler failed")

    bot._error_handlers.append(broken_error_handler)

    async def failing_background_work():
        raise RuntimeError("background work failed")

    async def run():
        loop = asyncio.get_running_loop()
        previous_handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda current_loop, context: reported.append(context))
        try:
            bot.add_task(failing_background_work())
            for _ in range(5):
                await asyncio.sleep(0)
                if reported:
                    break
            assert len(reported) == 1
            assert reported[0]["message"] == "Webot background task error handler failed"
            assert isinstance(reported[0]["exception"], ValueError)
            assert str(reported[0]["exception"]) == "error handler failed"
            assert not bot._background_tasks
        finally:
            loop.set_exception_handler(previous_handler)

    asyncio.run(run())


def test_background_task_capacity_rejects_and_closes_unsubmitted_coroutine():
    from webuka import CapacityError

    bot = Webot("test-token", max_background_tasks=1)
    release = asyncio.Event()

    async def blocked_work():
        await release.wait()

    async def rejected_work():
        return None

    async def run():
        first = bot.add_task(blocked_work())
        rejected = rejected_work()
        try:
            bot.add_task(rejected)
        except CapacityError as exc:
            assert "capacity reached" in str(exc)
        else:
            raise AssertionError("task beyond configured capacity must be rejected")

        assert rejected.cr_frame is None
        assert len(bot._background_tasks) == 1
        release.set()
        await first
        await asyncio.sleep(0)
        assert not bot._background_tasks

    asyncio.run(run())


def test_background_failure_during_shutdown_does_not_spawn_error_handler_task():
    bot = Webot("test-token")
    reported = []
    error_handler_called = []

    @bot.on_error()
    async def error_handler(instance, error):
        error_handler_called.append(error)

    async def failing_work():
        raise RuntimeError("late background failure")

    async def run():
        loop = asyncio.get_running_loop()
        previous_handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda current_loop, context: reported.append(context))
        try:
            bot._background_tasks_closing = True
            task = bot.add_task(failing_work())
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(0)
            assert not error_handler_called
            assert len(reported) == 1
            assert reported[0]["message"] == "Webot background task failed during shutdown"
            assert str(reported[0]["exception"]) == "late background failure"
            assert not bot._background_tasks
        finally:
            bot._background_tasks_closing = False
            loop.set_exception_handler(previous_handler)

    asyncio.run(run())


def test_dispatch_groups_preserve_chat_fifo_and_share_global_concurrency_limit():
    bot = Webot("test-token", max_concurrent_handlers=2)
    seen = []
    per_chat = {"alpha": [], "beta": []}
    active = 0
    peak_active = 0

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [
                    {"type": "NewMessage", "chat_id": "alpha", "new_message": {"chat_id": "alpha", "message_id": "a1"}},
                    {"type": "NewMessage", "chat_id": "beta", "new_message": {"chat_id": "beta", "message_id": "b1"}},
                    {"type": "NewMessage", "chat_id": "alpha", "new_message": {"chat_id": "alpha", "message_id": "a2"}},
                    {"type": "NewMessage", "chat_id": "beta", "new_message": {"chat_id": "beta", "message_id": "b2"}},
                ]
            }
        }

    async def dispatch(update):
        nonlocal active, peak_active
        chat = update["chat_id"]
        message_id = update["new_message"]["message_id"]
        active += 1
        peak_active = max(peak_active, active)
        seen.append(("start", chat, message_id))
        await asyncio.sleep(0.01)
        per_chat[chat].append(message_id)
        seen.append(("end", chat, message_id))
        active -= 1
        if len(seen) == 8:
            await bot.stop()

    bot.get_updates = fake_get_updates
    bot._dispatch_update = dispatch

    async def run():
        await bot.start()
        assert per_chat == {"alpha": ["a1", "a2"], "beta": ["b1", "b2"]}
        assert 1 < peak_active <= 2
        assert active == 0
        assert not bot.is_running

    asyncio.run(run())


def test_persisted_offset_is_committed_only_after_state_write_succeeds():
    bot = Webot("test-token", persist_offset=True)
    calls = []

    class FailingState:
        async def get(self, key, *, namespace, default=None):
            return default

        async def set(self, key, value, *, namespace):
            calls.append((key, value, namespace))
            raise OSError("state backend unavailable")

        async def delete(self, key, *, namespace):
            return False

        async def clear(self, *, namespace=None):
            return None

        async def ttl(self, key, *, namespace):
            return None

    bot.state = FailingState()

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [],
                "next_offset_id": "candidate-offset",
            }
        }

    bot.get_updates = fake_get_updates

    async def run():
        try:
            await bot.start()
        except OSError as exc:
            assert str(exc) == "state backend unavailable"
        else:
            raise AssertionError("state persistence failure must propagate")
        assert calls == [("polling", "candidate-offset", "webuka.runtime")]
        assert bot._offset_id is None
        assert not bot.is_running

    asyncio.run(run())


def test_persist_offset_saves_candidate_before_exposing_new_cursor():
    bot = Webot("test-token", persist_offset=True)
    persisted = []
    observed_offsets = []

    class RecordingState:
        async def get(self, key, *, namespace, default=None):
            return default

        async def set(self, key, value, *, namespace):
            observed_offsets.append(bot._offset_id)
            persisted.append((key, value, namespace))

        async def delete(self, key, *, namespace):
            return False

        async def clear(self, *, namespace=None):
            return None

        async def ttl(self, key, *, namespace):
            return None

    bot.state = RecordingState()
    responses = 0

    async def fake_get_updates(**kwargs):
        nonlocal responses
        responses += 1
        return {
            "data": {
                "updates": [],
                "next_offset_id": "saved-offset",
            }
        }

    bot.get_updates = fake_get_updates

    async def run():
        async def stop_after_commit():
            while bot._offset_id is None:
                await asyncio.sleep(0)
            await bot.stop()

        stopper = asyncio.create_task(stop_after_commit())
        await bot.start()
        await stopper
        assert observed_offsets == [None]
        assert persisted == [("polling", "saved-offset", "webuka.runtime")]
        assert bot._offset_id == "saved-offset"
        assert responses == 1

    asyncio.run(run())


def test_load_offset_rejects_corrupted_persisted_cursor_values():
    invalid_values = [0, 123, True, False, "", "   ", [], {}]

    class CorruptState:
        def __init__(self, value):
            self.value = value

        async def get(self, key, *, namespace, default=None):
            return self.value

        async def set(self, key, value, *, namespace):
            raise AssertionError("loading must not write state")

        async def delete(self, key, *, namespace):
            return False

        async def clear(self, *, namespace=None):
            return None

        async def ttl(self, key, *, namespace):
            return None

    async def run():
        for value in invalid_values:
            bot = Webot("test-token", persist_offset=True, state_store=CorruptState(value))

            async def unexpected_poll(**kwargs):
                raise AssertionError("polling must not start with a corrupt cursor")

            bot.get_updates = unexpected_poll
            try:
                await bot.start()
            except ValueError as exc:
                assert "stored polling offset" in str(exc)
            else:
                raise AssertionError(f"invalid stored offset accepted: {value!r}")
            assert bot._offset_id is None
            assert not bot.is_running

    asyncio.run(run())


def test_polling_offset_survives_webot_restart_with_sqlite_state(tmp_path):
    database = str(tmp_path / "webuka-state.sqlite3")

    async def run():
        first = Webot("test-token", state_db=database, persist_offset=True)
        assert await first.save_offset_id("cursor-after-batch") is True
        assert first._offset_id is None

        restarted = Webot("test-token", state_db=database, persist_offset=True)
        assert await restarted.load_offset_id() == "cursor-after-batch"
        assert restarted._offset_id == "cursor-after-batch"

    asyncio.run(run())



def test_failed_offset_restore_preserves_existing_in_memory_cursor():
    class CorruptState:
        async def get(self, key, *, namespace, default=None):
            return {"invalid": "cursor"}

        async def set(self, key, value, *, namespace):
            raise AssertionError("restore must not write state")

        async def delete(self, key, *, namespace):
            return False

        async def clear(self, *, namespace=None):
            return 0

        async def ttl(self, key, *, namespace):
            return None

    bot = Webot("test-token", persist_offset=True, state_store=CorruptState())
    bot._offset_id = "last-known-good"

    async def run():
        try:
            await bot.load_offset_id()
        except ValueError as exc:
            assert "stored polling offset" in str(exc)
        else:
            raise AssertionError("corrupt persisted cursor must be rejected")

        assert bot._offset_id == "last-known-good"

    asyncio.run(run())



def test_webots_sharing_state_store_keep_distinct_polling_offsets_isolated(tmp_path):
    database = str(tmp_path / "shared-webuka-state.sqlite3")

    async def run():
        first = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="worker-alpha",
        )
        second = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="worker-beta",
        )

        await first.save_offset_id("alpha-cursor")
        await second.save_offset_id("beta-cursor")

        restarted_first = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="worker-alpha",
        )
        restarted_second = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="worker-beta",
        )

        assert await restarted_first.load_offset_id() == "alpha-cursor"
        assert await restarted_second.load_offset_id() == "beta-cursor"

    asyncio.run(run())



def test_concurrent_webots_persist_independent_offsets_to_shared_sqlite_store(tmp_path):
    database = str(tmp_path / "concurrent-shared-state.sqlite3")

    async def run():
        first = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="concurrent-alpha",
        )
        second = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="concurrent-beta",
        )

        results = await asyncio.gather(
            first.save_offset_id("alpha-concurrent-cursor"),
            second.save_offset_id("beta-concurrent-cursor"),
        )
        assert results == [True, True]

        restored_first = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="concurrent-alpha",
        )
        restored_second = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="concurrent-beta",
        )
        restored = await asyncio.gather(
            restored_first.load_offset_id(),
            restored_second.load_offset_id(),
        )
        assert restored == [
            "alpha-concurrent-cursor",
            "beta-concurrent-cursor",
        ]

    asyncio.run(run())


def test_polling_lease_rejects_second_webot_and_releases_on_stop(tmp_path):
    database = str(tmp_path / "exclusive-polling.sqlite3")

    async def run():
        first = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="exclusive", polling_lease_ttl=1.0,
        )
        second = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="exclusive", polling_lease_ttl=1.0,
        )
        entered = asyncio.Event()

        async def blocked_poll(*, offset_id=None, limit=None):
            entered.set()
            await asyncio.Future()

        first.get_updates = blocked_poll
        first_task = asyncio.create_task(first.start(poll_interval=0.01))
        await asyncio.wait_for(first.wait_until_ready(), timeout=2)
        await asyncio.wait_for(entered.wait(), timeout=2)

        try:
            await second.start(poll_interval=0.01)
        except RuntimeError as exc:
            assert "another Webot currently owns" in str(exc)
        else:
            raise AssertionError("second Webot acquired an already-held polling lease")

        await first.stop()
        await asyncio.wait_for(first_task, timeout=2)

        # The first owner released its lease during shutdown.
        token = await second.state.acquire_lease(
            "exclusive", "verification-owner",
            namespace="webuka.polling", ttl=1.0,
        )
        assert token == 2

    asyncio.run(run())


def test_polling_lease_loss_stops_webot_and_prevents_offset_commit(tmp_path, monkeypatch):
    database = str(tmp_path / "lost-polling-lease.sqlite3")

    async def run():
        bot = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="lost", polling_lease_ttl=0.3,
        )
        from webuka.storage import SQLiteStateStore

        original_renew = bot.state.renew_lease
        renew_started = asyncio.Event()

        async def lose_lease(self, *args, **kwargs):
            renew_started.set()
            return False

        monkeypatch.setattr(SQLiteStateStore, "renew_lease", lose_lease)

        async def blocked_poll(*, offset_id=None, limit=None):
            await asyncio.Future()

        bot.get_updates = blocked_poll
        task = asyncio.create_task(bot.start(poll_interval=0.01))
        await asyncio.wait_for(bot.wait_until_ready(), timeout=2)
        await asyncio.wait_for(renew_started.wait(), timeout=2)
        try:
            await asyncio.wait_for(task, timeout=2)
        except RuntimeError as exc:
            assert "polling lease was lost" in str(exc)
        else:
            raise AssertionError("Webot did not report lost polling lease")

        assert not bot.is_running
        assert bot._polling_lease_token is None
        assert await original_renew(
            "lost", "not-the-owner", 1, namespace="webuka.polling", ttl=1.0
        ) is False
        assert await bot.state.get(
            "lost", namespace="webuka.runtime", default=None
        ) is None

    asyncio.run(run())


def test_polling_lease_requires_persistent_offset_and_supported_store(tmp_path):
    try:
        Webot("test-token", polling_lease_ttl=1.0)
    except ValueError as exc:
        assert "persist_offset=True" in str(exc)
    else:
        raise AssertionError("lease option accepted without persistent offsets")

    try:
        Webot(
            "test-token", persist_offset=True,
            state_store=object(), polling_lease_ttl=1.0,
        )
    except TypeError as exc:
        assert "acquire_lease" in str(exc)
    else:
        raise AssertionError("lease option accepted by an unsupported state store")


def test_lease_enabled_webot_cannot_write_offset_without_ownership(tmp_path):
    database = str(tmp_path / "guarded-offset.sqlite3")

    async def run():
        owner = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="guarded", polling_lease_ttl=5,
        )
        non_owner = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="guarded", polling_lease_ttl=5,
        )
        await owner.state.set(
            "guarded", "last-known-good", namespace="webuka.runtime"
        )

        try:
            await non_owner.save_offset_id("unauthorized-cursor")
        except RuntimeError as exc:
            assert "only be saved while this Webot holds its lease" in str(exc)
        else:
            raise AssertionError("lease-enabled Webot wrote an offset without ownership")

        assert await owner.state.get(
            "guarded", namespace="webuka.runtime"
        ) == "last-known-good"

    asyncio.run(run())


def test_cancelling_lease_owned_poller_releases_lease(tmp_path):
    database = str(tmp_path / "cancelled-lease.sqlite3")

    async def run():
        bot = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="cancelled", polling_lease_ttl=5,
        )
        entered = asyncio.Event()

        async def blocked_poll(*, offset_id=None, limit=None):
            entered.set()
            await asyncio.Future()

        bot.get_updates = blocked_poll
        task = asyncio.create_task(bot.start(poll_interval=0.01))
        await asyncio.wait_for(bot.wait_until_ready(), timeout=2)
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancellation did not propagate")

        assert not bot.is_running
        assert bot._polling_lease_token is None
        new_token = await bot.state.acquire_lease(
            "cancelled", "replacement-owner",
            namespace="webuka.polling", ttl=5,
        )
        assert new_token == 2

    asyncio.run(run())


def test_polling_lease_is_released_before_user_shutdown_handlers(tmp_path):
    database = str(tmp_path / "release-before-hooks.sqlite3")

    async def run():
        bot = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="shutdown-order", polling_lease_ttl=5,
        )
        hook_entered = asyncio.Event()
        allow_hook_exit = asyncio.Event()
        replacement = None

        async def blocked_poll(*, offset_id=None, limit=None):
            await asyncio.Future()

        bot.get_updates = blocked_poll

        @bot.on_shutdown()
        async def wait_shutdown():
            hook_entered.set()
            await allow_hook_exit.wait()

        task = asyncio.create_task(bot.start(poll_interval=0.01))
        await asyncio.wait_for(bot.wait_until_ready(), timeout=2)
        await bot.stop()
        await asyncio.wait_for(hook_entered.wait(), timeout=2)

        # The old poller is already out of polling; ownership should be free
        # even though its user shutdown hook is still awaiting.
        replacement = await bot.state.acquire_lease(
            "shutdown-order", "replacement",
            namespace="webuka.polling", ttl=5,
        )
        assert replacement == 2

        allow_hook_exit.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(run())


def test_lease_release_failure_does_not_mask_polling_error(tmp_path, monkeypatch):
    from webuka import ProtocolError
    from webuka.storage import SQLiteStateStore

    async def broken_release(self, *args, **kwargs):
        raise OSError("lease release failed")

    monkeypatch.setattr(SQLiteStateStore, "release_lease", broken_release)

    async def run():
        bot = Webot(
            "test-token", state_db=str(tmp_path / "release-error.sqlite3"),
            persist_offset=True, offset_key="release-error",
            polling_lease_ttl=5,
        )

        async def broken_poll(**kwargs):
            raise ProtocolError("primary polling error")

        bot.get_updates = broken_poll
        try:
            await bot.start()
        except ProtocolError as exc:
            assert str(exc) == "primary polling error"
        else:
            raise AssertionError("primary polling error was not propagated")

        assert not bot.is_running
        assert bot._polling_lease_token is None

    asyncio.run(run())


def test_cancellation_during_lease_acquisition_releases_acquired_lease(
    tmp_path, monkeypatch
):
    from webuka.storage import SQLiteStateStore

    async def run():
        database = str(tmp_path / "cancel-during-acquire.sqlite3")
        bot = Webot(
            "test-token", state_db=database, persist_offset=True,
            offset_key="cancel-acquire", polling_lease_ttl=5,
        )
        original_acquire = SQLiteStateStore.acquire_lease
        acquire_entered = asyncio.Event()
        allow_acquire = asyncio.Event()

        async def delayed_acquire(self, *args, **kwargs):
            acquire_entered.set()
            await allow_acquire.wait()
            return await original_acquire(self, *args, **kwargs)

        monkeypatch.setattr(SQLiteStateStore, "acquire_lease", delayed_acquire)

        task = asyncio.create_task(bot.start())
        await asyncio.wait_for(acquire_entered.wait(), timeout=2)
        task.cancel()
        await asyncio.sleep(0)
        allow_acquire.set()

        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancellation during lease acquisition did not propagate")

        assert bot._polling_lease_token is None
        assert bot._polling_lease_owner is None
        assert not bot.is_running

        replacement = await original_acquire(
            bot.state, "cancel-acquire", "replacement",
            namespace="webuka.polling", ttl=5,
        )
        assert replacement == 2

    asyncio.run(run())



def test_async_close_waits_for_polling_shutdown_and_allows_restart():
    async def run():
        bot = Webot("test-token")
        poll_entered = asyncio.Event()
        shutdown_entered = asyncio.Event()
        allow_shutdown = asyncio.Event()

        async def blocked_poll(*, offset_id=None, limit=None):
            poll_entered.set()
            await asyncio.Future()

        bot.get_updates = blocked_poll

        @bot.on_shutdown()
        async def delayed_shutdown():
            shutdown_entered.set()
            await allow_shutdown.wait()

        first_run = asyncio.create_task(bot.start(poll_interval=0.01))
        await asyncio.wait_for(bot.wait_until_ready(), timeout=2)
        await asyncio.wait_for(poll_entered.wait(), timeout=2)

        closing = asyncio.create_task(bot.close())
        await asyncio.wait_for(shutdown_entered.wait(), timeout=2)
        assert not closing.done()
        assert bot.is_running is False

        allow_shutdown.set()
        await asyncio.wait_for(closing, timeout=2)
        await asyncio.wait_for(first_run, timeout=2)
        assert bot._polling_task is None
        assert bot._stop_event is None

        # A completed close releases the lifecycle so the same Webot can run again.
        bot._shutdown_handlers.clear()
        second_entered = asyncio.Event()

        async def second_poll(*, offset_id=None, limit=None):
            second_entered.set()
            await asyncio.Future()

        bot.get_updates = second_poll
        second_run = asyncio.create_task(bot.start(poll_interval=0.01))
        await asyncio.wait_for(bot.wait_until_ready(), timeout=2)
        await asyncio.wait_for(second_entered.wait(), timeout=2)
        await bot.close()
        await asyncio.wait_for(second_run, timeout=2)
        assert bot._polling_task is None
        assert not bot.is_running

    asyncio.run(run())


def test_async_close_inside_startup_handler_does_not_self_await():
    async def run():
        bot = Webot("test-token")
        poll_called = False

        @bot.on_startup()
        async def close_from_startup():
            await bot.close()

        async def unexpected_poll(**kwargs):
            nonlocal poll_called
            poll_called = True
            raise AssertionError("polling must not begin after close from startup")

        bot.get_updates = unexpected_poll
        await asyncio.wait_for(bot.start(), timeout=2)
        assert not poll_called
        assert not bot.is_running
        assert bot._polling_task is None

    asyncio.run(run())
