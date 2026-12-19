import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from webuka import Robot


class MockRubikaHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(length)
        self.server.last_request = (self.path, json.loads(payload or b"{}"))

        if self.path.endswith("/slow"):
            time.sleep(0.25)

        body = self.server.response_body
        self.send_response(self.server.status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def mock_api():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockRubikaHandler)
    server.response_body = b'{"status":"OK","data":{"accepted":true}}'
    server.status_code = 200
    server.last_request = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    host, port = server.server_address
    yield f"http://{host}:{port}/v3", server

    server.shutdown()
    thread.join(timeout=2)
    server.server_close()


def test_native_transport_posts_to_rubika_method_path(mock_api):
    base_url, server = mock_api
    bot = Robot("local-token", base_url=base_url)

    result = asyncio.run(bot.api_call("echo", text="hello"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.last_request == (
        "/v3/local-token/echo",
        {"text": "hello"},
    )


def test_api_level_error_becomes_runtime_error(mock_api):
    base_url, server = mock_api
    server.response_body = b'{"status":"ERROR","status_det":"invalid request"}'
    bot = Robot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match="invalid request"):
        asyncio.run(bot.api_call("echo"))


def test_response_body_limit_is_enforced(mock_api):
    base_url, server = mock_api
    server.response_body = b'{"status":"OK","data":"' + (b"x" * 2048) + b'"}'
    bot = Robot("local-token", base_url=base_url, max_response_bytes=512)

    with pytest.raises(RuntimeError, match="exceeded configured limit"):
        asyncio.run(bot.api_call("echo"))


def test_request_capacity_rejects_overload_without_queueing(mock_api):
    base_url, server = mock_api
    bot = Robot("local-token", base_url=base_url, max_concurrent_requests=1)

    async def run():
        first = asyncio.create_task(bot.api_call("slow"))
        await asyncio.sleep(0.05)
        with pytest.raises(RuntimeError, match="request capacity reached"):
            await bot.api_call("fast")
        await first

    asyncio.run(run())


def test_native_http_errors_preserve_status_code_for_retry_policy():
    from webuka.errors import HTTPError, translate_native_error

    error = translate_native_error(RuntimeError("Rubika API HTTP error: 429"))
    assert isinstance(error, HTTPError)
    assert error.status_code == 429

    permanent = translate_native_error(RuntimeError("Rubika API HTTP error: 400"))
    assert isinstance(permanent, HTTPError)
    assert permanent.status_code == 400


def test_non_json_http_error_preserves_status_for_retry_classification(mock_api):
    from webuka.errors import HTTPError, translate_native_error

    base_url, server = mock_api
    server.status_code = 429
    server.response_body = b"<html>rate limited</html>"
    bot = Robot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match=r"HTTP error: 429") as caught:
        asyncio.run(bot.api_call("echo"))

    translated = translate_native_error(caught.value)
    assert isinstance(translated, HTTPError)
    assert translated.status_code == 429


def test_fractional_timeout_is_not_rounded_up(mock_api):
    base_url, server = mock_api
    bot = Robot("local-token", base_url=base_url, timeout=0.05)
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="transport error"):
        asyncio.run(bot.api_call("slow"))
    assert time.monotonic() - started < 0.22


def test_http_error_status_wins_over_response_body_size_limit(mock_api):
    from webuka.errors import HTTPError, translate_native_error

    base_url, server = mock_api
    server.status_code = 429
    server.response_body = b"x" * 2048
    bot = Robot("local-token", base_url=base_url, max_response_bytes=32)

    with pytest.raises(RuntimeError, match=r"HTTP error: 429") as caught:
        asyncio.run(bot.api_call("echo"))

    translated = translate_native_error(caught.value)
    assert isinstance(translated, HTTPError)
    assert translated.status_code == 429
