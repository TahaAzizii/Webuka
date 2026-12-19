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
