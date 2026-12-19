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
