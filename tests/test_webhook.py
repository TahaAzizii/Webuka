import asyncio
import json

from webuka import Webot


async def call_asgi(app, *, method="POST", path="/webhook", headers=(), body=b"{}"):
    messages = [{"type": "http.request", "body": body, "more_body": False}]
    sent = []
    async def receive():
        return messages.pop(0)
    async def send(message):
        sent.append(message)
    await app(
        {"type": "http", "method": method, "path": path, "headers": list(headers)},
        receive, send,
    )
    return sent[0]["status"], sent[-1]["body"]


def test_webhook_validates_secret_and_dispatches_update():
    bot = Webot("test-token")
    seen = []
    async def fake_dispatch(update):
        seen.append(update)
    bot._dispatch_update = fake_dispatch
    app = bot.webhook_app(secret_token="secret")
    status, body = asyncio.run(call_asgi(
        app, headers=[(b"x-webhook-secret", b"secret")],
        body=json.dumps({"type": "NewMessage", "update_id": "1"}).encode(),
    ))
    assert status == 200
    assert b'"ok":true' in body
    assert seen == [{"type": "NewMessage", "update_id": "1"}]


def test_webhook_rejects_bad_secret_and_large_payload():
    bot = Webot("test-token")
    app = bot.webhook_app(secret_token="secret", max_body_bytes=8)
    status, _ = asyncio.run(call_asgi(
        app, headers=[(b"x-webhook-secret", b"wrong")], body=b'{"type":"X"}'
    ))
    assert status == 401
    app2 = bot.webhook_app(max_body_bytes=4)
    status, _ = asyncio.run(call_asgi(app2, body=b'12345'))
    assert status == 413


def test_webhook_deduplicates_recent_update_ids():
    bot = Webot("test-token")
    seen = []
    async def fake_dispatch(update):
        seen.append(update["update_id"])
    bot._dispatch_update = fake_dispatch
    app = bot.webhook_app()
    body = b'{"type":"StartedBot","update_id":"same"}'
    async def run():
        first = await call_asgi(app, body=body)
        second = await call_asgi(app, body=body)
        return first, second
    first, second = asyncio.run(run())
    assert first[0] == 200 and second[0] == 200
    assert b"duplicate" in second[1]
    assert seen == ["same"]



def test_webhook_rejects_overload_before_reading_second_body():
    bot = Webot("test-token")
    async def fake_dispatch(update):
        return None
    bot._dispatch_update = fake_dispatch
    app = bot.webhook_app(max_concurrent_updates=1)
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()
        first_sent = []
        async def first_receive():
            entered.set()
            await release.wait()
            return {"type": "http.request", "body": b'{"type":"StartedBot"}', "more_body": False}
        async def first_send(message):
            first_sent.append(message)
        first = asyncio.create_task(app(
            {"type": "http", "method": "POST", "path": "/webhook", "headers": []},
            first_receive, first_send,
        ))
        await entered.wait()
        second_status, _ = await call_asgi(app, body=b'{"type":"StartedBot"}')
        release.set()
        await first
        return second_status, first_sent
    status, sent = asyncio.run(run())
    assert status == 503
    assert sent[0]["status"] == 200


def test_webhook_rejects_duplicate_update_while_first_is_processing():
    bot = Webot("test-token")
    app = bot.webhook_app(max_concurrent_updates=2)
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()
        async def slow_dispatch(update):
            entered.set()
            await release.wait()
        bot._dispatch_update = slow_dispatch
        body = b'{"type":"StartedBot","update_id":"same-inflight"}'
        first_sent = []
        async def receive():
            return {"type":"http.request", "body": body, "more_body": False}
        async def send(message):
            first_sent.append(message)
        first = asyncio.create_task(app(
            {"type":"http", "method":"POST", "path":"/webhook", "headers":[]},
            receive, send,
        ))
        await entered.wait()
        second_status, _ = await call_asgi(app, body=body)
        release.set()
        await first
        return second_status, first_sent
    status, sent = asyncio.run(run())
    assert status == 503
    assert sent[0]["status"] == 200


def test_webhook_capacity_check_does_not_queue_waiting_requests():
    bot = Webot("test-token")
    app = bot.webhook_app(max_concurrent_updates=1)
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()
        async def slow_dispatch(update):
            entered.set()
            await release.wait()
        bot._dispatch_update = slow_dispatch
        body = b'{"type":"StartedBot"}'
        first_sent = []
        async def receive():
            return {"type":"http.request", "body": body, "more_body": False}
        async def send(message):
            first_sent.append(message)
        first = asyncio.create_task(app(
            {"type":"http", "method":"POST", "path":"/webhook", "headers":[]},
            receive, send,
        ))
        await entered.wait()
        statuses = []
        for _ in range(10):
            status, _ = await call_asgi(app, body=body)
            statuses.append(status)
        release.set()
        await first
        return statuses
    assert asyncio.run(run()) == [503] * 10


def test_webhook_rejects_jsonp_and_accepts_json_parameters():
    bot = Webot("test-token")
    seen = []
    async def dispatch(update):
        seen.append(update)
    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    async def run():
        rejected = await call_asgi(
            app, headers=[(b"content-type", b"application/jsonp")],
            body=b'{"type":"StartedBot"}',
        )
        accepted = await call_asgi(
            app, headers=[(b"content-type", b"application/json; charset=utf-8")],
            body=b'{"type":"StartedBot"}',
        )
        return rejected, accepted
    rejected, accepted = asyncio.run(run())
    assert rejected[0] == 415
    assert accepted[0] == 200
    assert len(seen) == 1


def test_webhook_secret_accepts_non_ascii_configured_value():
    bot = Webot("test-token")
    app = bot.webhook_app(secret_token="sëcret")
    status, _ = asyncio.run(call_asgi(
        app, headers=[(b"x-webhook-secret", "sëcret".encode("latin-1"))],
        body=b'{"type":"StartedBot"}',
    ))
    assert status == 200



def test_webhook_normalizes_official_receive_update_envelope():
    bot = Webot("test-token")
    seen = []

    async def dispatch(update):
        seen.append(update)

    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    payload = {
        "update": {
            "type": "NewMessage",
            "chat_id": "chat-1",
            "new_message": {"message_id": "m-1", "text": "hello"},
        }
    }
    status, _ = asyncio.run(call_asgi(app, body=json.dumps(payload).encode()))
    assert status == 200
    assert seen == [payload["update"]]


def test_webhook_normalizes_official_inline_message_envelope():
    bot = Webot("test-token")
    seen = []

    async def dispatch(update):
        seen.append(update)

    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    inline_message = {
        "sender_id": "user-1",
        "chat_id": "chat-1",
        "message_id": "m-1",
        "text": "clicked",
        "aux_data": {"button_id": "confirm"},
    }
    status, _ = asyncio.run(call_asgi(
        app, body=json.dumps({"inline_message": inline_message}).encode()
    ))
    assert status == 200
    assert seen == [{
        "type": "ReceiveQuery",
        "inline_message": inline_message,
    }]


def test_webhook_rejects_malformed_official_envelopes():
    bot = Webot("test-token")
    app = bot.webhook_app()

    async def run():
        bad_update = await call_asgi(app, body=b'{"update":[]}') 
        bad_inline = await call_asgi(app, body=b'{"inline_message":[]}') 
        return bad_update, bad_inline

    first, second = asyncio.run(run())
    assert first[0] == 400
    assert second[0] == 400



def test_webhook_deduplicates_official_updates_without_update_id():
    bot = Webot("test-token")
    seen = []

    async def dispatch(update):
        seen.append(update)

    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    payload = {
        "update": {
            "type": "NewMessage",
            "chat_id": "chat-1",
            "new_message": {"message_id": "m-1", "sender_id": "u-1", "text": "hello"},
        }
    }

    async def run():
        first = await call_asgi(app, body=json.dumps(payload).encode())
        duplicate = await call_asgi(app, body=json.dumps(payload).encode())
        edited_payload = {
            "update": {
                "type": "UpdatedMessage",
                "chat_id": "chat-1",
                "updated_message": {
                    "message_id": "m-1", "sender_id": "u-1", "text": "edited",
                },
            }
        }
        edited = await call_asgi(app, body=json.dumps(edited_payload).encode())
        return first, duplicate, edited

    first, duplicate, edited = asyncio.run(run())
    assert first[0] == 200 and duplicate[0] == 200 and edited[0] == 200
    assert b'"duplicate":true' in duplicate[1]
    assert len(seen) == 2


def test_webhook_deduplicates_official_inline_messages():
    bot = Webot("test-token")
    seen = []

    async def dispatch(update):
        seen.append(update)

    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    payload = {
        "inline_message": {
            "sender_id": "u-1", "chat_id": "chat-1", "message_id": "m-1",
            "text": "clicked", "aux_data": {"button_id": "ok"},
        }
    }

    async def run():
        first = await call_asgi(app, body=json.dumps(payload).encode())
        second = await call_asgi(app, body=json.dumps(payload).encode())
        return first, second

    first, second = asyncio.run(run())
    assert first[0] == 200 and second[0] == 200
    assert b'"duplicate":true' in second[1]
    assert len(seen) == 1



def test_webhook_rejects_empty_update_type():
    bot = Webot("test-token")
    app = bot.webhook_app()

    async def run():
        return await call_asgi(app, body=b'{"update":{"type":""}}')

    response, _ = asyncio.run(run())
    assert response == 400



def test_webhook_preserves_outer_metadata_when_normalizing_update_envelope():
    bot = Webot("test-token")
    seen = []
    async def dispatch(update):
        seen.append(update)
    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    payload = {
        "update_id": "delivery-42",
        "source": "official-webhook",
        "update": {"type": "ChatUpdated", "chat_id": "chat-1"},
    }

    status, _ = asyncio.run(call_asgi(app, body=json.dumps(payload).encode()))

    assert status == 200
    assert seen == [{
        "update_id": "delivery-42",
        "source": "official-webhook",
        "type": "ChatUpdated",
        "chat_id": "chat-1",
    }]


def test_webhook_preserves_outer_metadata_for_inline_message_envelope():
    bot = Webot("test-token")
    seen = []
    async def dispatch(update):
        seen.append(update)
    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    payload = {
        "update_id": "callback-42",
        "source": "official-webhook",
        "inline_message": {"chat_id": "chat-1", "aux_data": {"button_id": "ok"}},
    }

    status, _ = asyncio.run(call_asgi(app, body=json.dumps(payload).encode()))

    assert status == 200
    assert seen == [{
        "update_id": "callback-42",
        "source": "official-webhook",
        "type": "ReceiveQuery",
        "inline_message": payload["inline_message"],
    }]


def test_webhook_deduplicates_generic_typed_events_without_update_id():
    bot = Webot("test-token")
    seen = []

    async def dispatch(update):
        seen.append(update)

    bot._dispatch_update = dispatch
    app = bot.webhook_app()
    payload = {
        "type": "ChatUpdated",
        "chat_id": "chat-1",
        "event_data": {"title": "first"},
    }
    changed_payload = {
        "type": "ChatUpdated",
        "chat_id": "chat-1",
        "event_data": {"title": "second"},
    }

    async def run():
        first = await call_asgi(app, body=json.dumps(payload).encode())
        duplicate = await call_asgi(app, body=json.dumps(payload).encode())
        changed = await call_asgi(app, body=json.dumps(changed_payload).encode())
        return first, duplicate, changed

    first, duplicate, changed = asyncio.run(run())
    assert first[0] == 200 and duplicate[0] == 200 and changed[0] == 200
    assert b'"duplicate":true' in duplicate[1]
    assert len(seen) == 2
    assert seen[0]["event_data"]["title"] == "first"
    assert seen[1]["event_data"]["title"] == "second"
