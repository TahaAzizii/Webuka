import asyncio

from webuka import MemoryStateStore, Webot


def test_polling_offset_round_trips_through_state_store():
    async def run():
        store = MemoryStateStore()
        first = Webot("test-token", state_store=store, persist_offset=True)
        first._offset_id = "cursor-17"
        assert await first.save_offset_id() is True

        second = Webot("test-token", state_store=store, persist_offset=True)
        assert await second.load_offset_id() == "cursor-17"

    asyncio.run(run())


def test_polling_persists_next_offset_after_dispatch():
    async def run():
        store = MemoryStateStore()
        bot = Webot("test-token", state_store=store, persist_offset=True)
        received_offsets = []

        async def get_updates(*, offset_id=None, limit=None):
            received_offsets.append(offset_id)
            return {
                "data": {
                    "updates": [{
                        "type": "NewMessage",
                        "chat_id": "chat",
                        "new_message": {
                            "message_id": "m1",
                            "sender_id": "u1",
                            "text": "stop",
                        },
                    }],
                    "next_offset_id": "cursor-18",
                }
            }

        bot.get_updates = get_updates

        @bot.on_message()
        async def stop_after_update(instance, message):
            instance._running = False

        await bot.start(poll_interval=0.001)
        assert received_offsets == [None]
        assert await bot.state.get("polling", namespace="webuka.runtime") == "cursor-18"

    asyncio.run(run())
