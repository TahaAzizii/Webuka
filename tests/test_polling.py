import asyncio

from webuka import Webot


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
