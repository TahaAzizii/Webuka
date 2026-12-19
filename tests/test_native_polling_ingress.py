import asyncio

import webuka
from webuka._native import NativeUpdateQueue as RustQueue


def test_polling_stages_updates_through_native_fifo_queue(monkeypatch):
    instances = []

    class ObservedQueue:
        def __init__(self, capacity):
            self.inner = RustQueue(capacity)
            self.pushed = []
            instances.append(self)

        def try_push(self, update):
            self.pushed.append(update)
            return self.inner.try_push(update)

        def try_push_many(self, updates):
            self.pushed.extend(updates)
            return self.inner.try_push_many(updates)

        def try_pop(self):
            return self.inner.try_pop()

        def drain(self, max_items=None):
            return self.inner.drain(max_items)

        def drain_grouped(self):
            return self.inner.drain_grouped()

    monkeypatch.setattr(webuka, "NativeUpdateQueue", ObservedQueue)
    bot = webuka.Webot("test-token")
    received = []

    async def fake_get_updates(**kwargs):
        return {
            "data": {
                "updates": [
                    {
                        "type": "NewMessage",
                        "chat_id": "chat-a",
                        "new_message": {
                            "chat_id": "chat-a",
                            "message_id": "m1",
                            "sender_id": "user-a",
                            "text": "first",
                        },
                    },
                    {
                        "type": "NewMessage",
                        "chat_id": "chat-a",
                        "new_message": {
                            "chat_id": "chat-a",
                            "message_id": "m2",
                            "sender_id": "user-a",
                            "text": "second",
                        },
                    },
                ],
                "next_offset_id": "next",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_message()
    async def collect(instance, message):
        received.append(message.text)
        if len(received) == 2:
            await instance.stop()

    asyncio.run(bot.start())

    assert len(instances) == 1
    assert len(instances[0].pushed) == 2
    assert received == ["first", "second"]
    assert bot._offset_id == "next"



def test_polling_delegates_retry_decisions_and_backoff_to_native_policy(monkeypatch):
    from webuka import TransportError
    from webuka._native import NativeRetryPolicy as RustRetryPolicy

    calls = {"should_retry": 0, "next_delay": 0, "reset": 0}

    class ObservedRetryPolicy:
        def __init__(self, initial_delay, max_delay):
            self.inner = RustRetryPolicy(initial_delay, max_delay)

        def should_retry(self, transport_error, status_code):
            calls["should_retry"] += 1
            return self.inner.should_retry(transport_error, status_code)

        def next_delay(self):
            calls["next_delay"] += 1
            return 0.001

        def reset(self):
            calls["reset"] += 1
            self.inner.reset()

    monkeypatch.setattr(webuka, "NativeRetryPolicy", ObservedRetryPolicy)
    bot = webuka.Webot("test-token")
    attempts = 0

    async def fake_get_updates(**kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TransportError("temporary network failure")
        return {
            "data": {
                "updates": [{"type": "CustomEvent", "chat_id": "chat-a"}],
                "next_offset_id": "after-retry",
            }
        }

    bot.get_updates = fake_get_updates

    @bot.on_event("CustomEvent")
    async def stop_after_retry(instance, update):
        await instance.stop()

    asyncio.run(
        bot.start(
            retry_initial_delay=0.001,
            retry_max_delay=0.01,
        )
    )

    assert attempts == 2
    assert calls == {"should_retry": 1, "next_delay": 1, "reset": 1}
    assert bot._offset_id == "after-retry"



def test_polling_commits_offset_even_when_response_batch_is_empty():
    bot = webuka.Webot("test-token")

    async def fake_get_updates(**kwargs):
        asyncio.get_running_loop().call_soon(bot._request_stop)
        return {
            "data": {
                "updates": [],
                "next_offset_id": "empty-batch-cursor",
            }
        }

    bot.get_updates = fake_get_updates

    asyncio.run(bot.start(poll_interval=0.01))

    assert bot._offset_id == "empty-batch-cursor"
