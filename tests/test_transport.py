import asyncio
import json
import socket
import threading
from email.utils import formatdate
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from webuka import Webot


class MockRubikaHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(length)
        self.server.last_request = (self.path, json.loads(payload or b"{}"))
        self.server.request_counts[self.path] = self.server.request_counts.get(self.path, 0) + 1
        self.server.request_times.append(time.monotonic())

        if (
            self.server.drop_method == self.path.rsplit("/", 1)[-1]
            and self.server.drop_remaining > 0
        ):
            self.server.drop_remaining -= 1
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.connection.close()
            return

        if (
            self.server.retry_method == self.path.rsplit("/", 1)[-1]
            and self.server.failures_remaining > 0
        ):
            self.server.failures_remaining -= 1
            self.send_response(self.server.retry_status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", self.server.retry_after)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if self.path.endswith("/slow"):
            time.sleep(0.25)
        elif self.server.delay_method == self.path.rsplit("/", 1)[-1] and self.server.delay_remaining > 0:
            self.server.delay_remaining -= 1
            time.sleep(self.server.delay_seconds)
        if self.path.endswith("/redirect"):
            self.send_response(307)
            self.send_header("Location", self.path.rsplit("/", 1)[0] + "/echo")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        body = self.server.response_body
        if (
            self.server.truncate_method == self.path.rsplit("/", 1)[-1]
            and self.server.truncate_remaining > 0
        ):
            self.server.truncate_remaining -= 1
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body) + 32))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            self.close_connection = True
            return

        self.send_response(self.server.status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.server.stream_delay_method == self.path.rsplit("/", 1)[-1] and self.server.stream_delay_remaining > 0:
            self.server.stream_delay_remaining -= 1
            time.sleep(self.server.stream_delay_seconds)
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def mock_api():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockRubikaHandler)
    server.response_body = b'{"status":"OK","data":{"accepted":true}}'
    server.status_code = 200
    server.last_request = None
    server.request_counts = {}
    server.request_times = []
    server.retry_method = None
    server.retry_status = 503
    server.retry_after = "0"
    server.failures_remaining = 0
    server.drop_method = None
    server.drop_remaining = 0
    server.truncate_method = None
    server.truncate_remaining = 0
    server.delay_method = None
    server.delay_seconds = 0.0
    server.delay_remaining = 0
    server.stream_delay_method = None
    server.stream_delay_seconds = 0.0
    server.stream_delay_remaining = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    host, port = server.server_address
    yield f"http://{host}:{port}/v3", server

    server.shutdown()
    thread.join(timeout=2)
    server.server_close()


def test_native_transport_posts_to_rubika_method_path(mock_api):
    base_url, server = mock_api
    bot = Webot("local-token", base_url=base_url)

    result = asyncio.run(bot.api_call("echo", text="hello"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.last_request == (
        "/v3/local-token/echo",
        {"text": "hello"},
    )


def test_api_level_error_becomes_runtime_error(mock_api):
    base_url, server = mock_api
    server.response_body = b'{"status":"ERROR","status_det":"invalid request"}'
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match="invalid request"):
        asyncio.run(bot.api_call("echo"))


def test_response_body_limit_is_enforced(mock_api):
    base_url, server = mock_api
    server.response_body = b'{"status":"OK","data":"' + (b"x" * 2048) + b'"}'
    bot = Webot("local-token", base_url=base_url, max_response_bytes=512)

    with pytest.raises(RuntimeError, match="exceeded configured limit"):
        asyncio.run(bot.api_call("echo"))


def test_cancelled_api_retry_wait_releases_capacity_and_stops_retrying(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 503
    server.retry_after = "1"
    server.failures_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_concurrent_requests=1,
        api_max_retries=2,
    )

    async def run():
        first = asyncio.create_task(bot.api_call("getMe"))
        try:
            # The first response is a retryable 503 with a one-second Retry-After.
            for _ in range(50):
                if server.request_counts.get("/v3/local-token/getMe", 0):
                    break
                await asyncio.sleep(0.01)
            assert server.request_counts.get("/v3/local-token/getMe", 0) == 1
            await asyncio.sleep(0.05)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first

            # Cancellation must drop the retry sleep and release the request slot.
            result = await bot.api_call("echo")
            assert result == {"status": "OK", "data": {"accepted": True}}
            await asyncio.sleep(1.05)
            assert server.request_counts["/v3/local-token/getMe"] == 1
        finally:
            if not first.done():
                first.cancel()
                try:
                    await first
                except asyncio.CancelledError:
                    pass

    asyncio.run(run())



def test_cancelled_api_response_stream_releases_capacity_and_stops_reading():
    chunk_sent = threading.Event()
    release = threading.Event()

    class StreamingHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.server.request_counts[self.path] = self.server.request_counts.get(self.path, 0) + 1
            if self.path.endswith("/getMe"):
                body = b'{"status":"OK","data":{"accepted":true}}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:10])
                self.wfile.flush()
                chunk_sent.set()
                release.wait(timeout=5)
                try:
                    self.wfile.write(body[10:])
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return

            body = b'{"status":"OK","data":{"accepted":true}}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), StreamingHandler)
    server.request_counts = {}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot(
        "local-token",
        base_url=f"http://{host}:{port}/v3",
        max_concurrent_requests=1,
        api_max_retries=2,
    )

    async def run():
        first = asyncio.create_task(bot.api_call("getMe"))
        try:
            assert await asyncio.to_thread(chunk_sent.wait, 3)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first

            # The response stream is still incomplete, but cancellation must
            # close its future and release the only request slot immediately.
            result = await bot.api_call("echo")
            assert result == {"status": "OK", "data": {"accepted": True}}
            assert server.request_counts.get("/v3/local-token/getMe", 0) == 1
        finally:
            release.set()
            if not first.done():
                first.cancel()
                try:
                    await first
                except asyncio.CancelledError:
                    pass

    try:
        asyncio.run(run())
    finally:
        release.set()
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_cancelled_rate_limit_wait_does_not_consume_future_slot(mock_api):
    base_url, server = mock_api
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_requests_per_second=2,
        max_concurrent_requests=4,
    )

    async def run():
        # First call uses the immediately available slot.
        await bot.api_call("echo")

        # The first waiter owns the rate-gate lock while sleeping for slot 2.
        first_waiter = asyncio.create_task(bot.api_call("echo"))
        await asyncio.sleep(0.05)

        # Queue a second waiter behind it, then cancel that queued waiter.
        cancelled_waiter = asyncio.create_task(bot.api_call("echo"))
        await asyncio.sleep(0.05)
        cancelled_waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled_waiter

        # The next live request should use slot 3, not a phantom slot 4.
        await first_waiter
        await bot.api_call("echo")

    asyncio.run(run())
    timestamps = sorted(server.request_times)
    assert len(timestamps) == 3
    gap_after_first_waiter = timestamps[2] - timestamps[1]
    assert gap_after_first_waiter < 0.75, (
        "a cancelled queued waiter consumed a future rate slot; "
        f"observed gap was {gap_after_first_waiter:.3f}s"
    )


def test_concurrent_api_calls_respect_global_rate_spacing(mock_api):
    base_url, server = mock_api
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_requests_per_second=5,
        max_concurrent_requests=8,
    )

    async def run():
        results = await asyncio.gather(*(bot.api_call("echo", index=i) for i in range(5)))
        assert all(result == {"status": "OK", "data": {"accepted": True}} for result in results)

    asyncio.run(run())
    timestamps = sorted(server.request_times)
    assert len(timestamps) == 5
    gaps = [later - earlier for earlier, later in zip(timestamps, timestamps[1:])]
    assert all(gap >= 0.15 for gap in gaps), f"rate-limit spacing was violated: {gaps}"


def test_failed_request_slot_acquisition_releases_transfer_capacity(mock_api, tmp_path):
    base_url, server = mock_api
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_concurrent_requests=1,
        max_concurrent_transfers=1,
    )
    source = tmp_path / "small-upload.bin"
    source.write_bytes(b"upload-after-capacity-recovery")

    async def run():
        active_request = asyncio.create_task(bot.api_call("slow"))
        deadline = time.monotonic() + 2
        while server.request_counts.get("/v3/local-token/slow", 0) == 0:
            if time.monotonic() >= deadline:
                raise AssertionError("slow API request did not reach the server")
            await asyncio.sleep(0.005)

        with pytest.raises(RuntimeError, match="request capacity reached"):
            await bot._client.upload_file(
                f"{base_url}/upload", str(source), None, "application/octet-stream"
            )

        await active_request
        result = await bot._client.upload_file(
            f"{base_url}/upload", str(source), None, "application/octet-stream"
        )
        assert result["status"] == "OK"
        assert server.request_counts["/upload"] == 1

    asyncio.run(run())

def test_request_capacity_rejects_overload_without_queueing(mock_api):
    base_url, server = mock_api
    bot = Webot("local-token", base_url=base_url, max_concurrent_requests=1)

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
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match=r"HTTP error: 429") as caught:
        asyncio.run(bot.api_call("echo"))

    translated = translate_native_error(caught.value)
    assert isinstance(translated, HTTPError)
    assert translated.status_code == 429


def test_fractional_timeout_is_not_rounded_up(mock_api):
    base_url, server = mock_api
    bot = Webot("local-token", base_url=base_url, timeout=0.05)
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="transport error"):
        asyncio.run(bot.api_call("slow"))
    assert time.monotonic() - started < 0.22


def test_http_error_status_wins_over_response_body_size_limit(mock_api):
    from webuka.errors import HTTPError, translate_native_error

    base_url, server = mock_api
    server.status_code = 429
    server.response_body = b"x" * 2048
    bot = Webot("local-token", base_url=base_url, max_response_bytes=32)

    with pytest.raises(RuntimeError, match=r"HTTP error: 429") as caught:
        asyncio.run(bot.api_call("echo"))

    translated = translate_native_error(caught.value)
    assert isinstance(translated, HTTPError)
    assert translated.status_code == 429



def test_api_client_does_not_replay_request_on_same_origin_redirect(mock_api):
    base_url, server = mock_api
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match=r"HTTP error: 307"):
        asyncio.run(bot.api_call("redirect", value="side-effect"))

    assert server.request_counts["/v3/local-token/redirect"] == 1
    assert server.request_counts.get("/v3/local-token/echo", 0) == 0


def test_api_client_does_not_forward_payload_to_cross_origin_redirect():
    captured = []

    class CaptureHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            captured.append((self.path, self.rfile.read(length)))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    capture_server = ThreadingHTTPServer(("127.0.0.1", 0), CaptureHandler)
    capture_thread = threading.Thread(target=capture_server.serve_forever, daemon=True)
    capture_thread.start()
    capture_port = capture_server.server_address[1]

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.send_response(307)
            self.send_header(
                "Location", f"http://127.0.0.1:{capture_port}/capture"
            )
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    redirect_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    redirect_thread = threading.Thread(target=redirect_server.serve_forever, daemon=True)
    redirect_thread.start()
    try:
        host, port = redirect_server.server_address
        bot = Webot("local-token", base_url=f"http://{host}:{port}/v3")
        with pytest.raises(RuntimeError, match=r"HTTP error: 307"):
            asyncio.run(bot.api_call("sendMessage", text="private payload"))
        assert captured == []
    finally:
        redirect_server.shutdown()
        redirect_thread.join(timeout=2)
        redirect_server.server_close()
        capture_server.shutdown()
        capture_thread.join(timeout=2)
        capture_server.server_close()


def test_safe_read_method_retries_request_timeout(mock_api):
    base_url, server = mock_api
    server.delay_method = "getMe"
    server.delay_seconds = 0.25
    server.delay_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        timeout_seconds=0.1,
        api_max_retries=1,
    )

    result = asyncio.run(bot.api_call("getMe"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.request_counts["/v3/local-token/getMe"] == 2

def test_request_timeout_releases_single_request_capacity(mock_api):
    base_url, server = mock_api
    server.delay_method = "getMe"
    server.delay_seconds = 0.25
    server.delay_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        timeout_seconds=0.1,
        max_concurrent_requests=1,
        api_max_retries=0,
    )

    async def run():
        with pytest.raises(RuntimeError, match="transport error"):
            await bot.api_call("getMe")

        # The timed-out call must release the only request permit.
        result = await bot.api_call("echo")
        assert result == {"status": "OK", "data": {"accepted": True}}

    asyncio.run(run())
    assert server.request_counts["/v3/local-token/getMe"] == 1
    assert server.request_counts["/v3/local-token/echo"] == 1

def test_safe_read_method_retries_timeout_during_response_body(mock_api):
    base_url, server = mock_api
    server.stream_delay_method = "getMe"
    server.stream_delay_seconds = 0.25
    server.stream_delay_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        timeout_seconds=0.1,
        api_max_retries=1,
    )

    result = asyncio.run(bot.api_call("getMe"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.request_counts["/v3/local-token/getMe"] == 2


def test_side_effecting_method_is_not_retried_after_body_timeout(mock_api):
    base_url, server = mock_api
    server.stream_delay_method = "sendMessage"
    server.stream_delay_seconds = 0.25
    server.stream_delay_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        timeout_seconds=0.1,
        api_max_retries=3,
    )

    with pytest.raises(RuntimeError, match="response stream failed"):
        asyncio.run(bot.api_call("sendMessage", chat_id="chat-1", text="hello"))

    assert server.request_counts["/v3/local-token/sendMessage"] == 1

def test_safe_read_method_retries_transient_server_error(mock_api):
    base_url, server = mock_api
    server.retry_method = "getChat"
    server.retry_status = 503
    server.failures_remaining = 1
    bot = Webot("local-token", base_url=base_url)

    result = asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.request_counts["/v3/local-token/getChat"] == 2



def test_rate_limiter_applies_between_429_retry_attempts(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 429
    server.retry_after = "0"
    server.failures_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_requests_per_second=5,
        api_max_retries=1,
    )

    result = asyncio.run(bot.api_call("getMe"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    timestamps = server.request_times
    assert len(timestamps) == 2
    gap = timestamps[1] - timestamps[0]
    assert gap >= 0.15, (
        "a 429 retry must pass through the global rate limiter; "
        f"observed only {gap:.3f}s between attempts"
    )

def test_concurrent_429_retries_respect_global_rate_spacing(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 429
    server.retry_after = "0"
    server.failures_remaining = 5
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_requests_per_second=5,
        max_concurrent_requests=10,
        api_max_retries=1,
    )

    async def run_all():
        return await asyncio.gather(*(bot.api_call("getMe") for _ in range(5)))

    results = asyncio.run(run_all())

    assert all(result["status"] == "OK" for result in results)
    timestamps = sorted(server.request_times)
    assert len(timestamps) == 10
    gaps = [right - left for left, right in zip(timestamps, timestamps[1:])]
    assert min(gaps) >= 0.15, (
        "concurrent initial attempts and retries must share one global rate gate; "
        f"smallest observed gap was {min(gaps):.3f}s"
    )

def test_safe_read_method_honors_retry_after_seconds(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 429
    server.retry_after = "1"
    server.failures_remaining = 1
    bot = Webot("local-token", base_url=base_url)

    started = time.monotonic()
    result = asyncio.run(bot.api_call("getMe"))
    elapsed = time.monotonic() - started

    assert result["status"] == "OK"
    assert elapsed >= 0.95
    assert server.request_counts["/v3/local-token/getMe"] == 2


def test_side_effecting_method_is_not_retried_after_connection_drops(mock_api):
    base_url, server = mock_api
    server.drop_method = "sendMessage"
    server.drop_remaining = 1
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match="transport error"):
        asyncio.run(bot.api_call("sendMessage", chat_id="chat-1", text="hello"))

    # The server received the side-effecting request before the connection was
    # dropped. Replaying it automatically could duplicate the operation.
    assert server.request_counts["/v3/local-token/sendMessage"] == 1


def test_safe_read_method_retries_after_connection_drops(mock_api):
    base_url, server = mock_api
    server.drop_method = "getChat"
    server.drop_remaining = 1
    bot = Webot("local-token", base_url=base_url)

    result = asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.request_counts["/v3/local-token/getChat"] == 2


def test_side_effecting_method_is_not_retried_on_server_error(mock_api):
    base_url, server = mock_api
    server.retry_method = "sendMessage"
    server.retry_status = 503
    server.failures_remaining = 5
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match=r"HTTP error: 503"):
        asyncio.run(bot.api_call("sendMessage", chat_id="chat-1", text="hello"))

    assert server.request_counts["/v3/local-token/sendMessage"] == 1


def test_safe_read_method_stops_after_three_retries(mock_api):
    base_url, server = mock_api
    server.retry_method = "getChat"
    server.retry_status = 503
    server.failures_remaining = 10
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match=r"HTTP error: 503"):
        asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert server.request_counts["/v3/local-token/getChat"] == 4


def test_safe_read_method_does_not_retry_permanent_client_error(mock_api):
    base_url, server = mock_api
    server.retry_method = "getChat"
    server.retry_status = 400
    server.failures_remaining = 10
    bot = Webot("local-token", base_url=base_url)

    with pytest.raises(RuntimeError, match=r"HTTP error: 400"):
        asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert server.request_counts["/v3/local-token/getChat"] == 1


def test_safe_read_method_retries_interrupted_response_body(mock_api):
    base_url, server = mock_api
    server.truncate_method = "getChat"
    server.truncate_remaining = 1
    bot = Webot(
        "local-token",
        base_url=base_url,
        max_requests_per_second=5,
        api_max_retries=1,
    )

    result = asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert result == {"status": "OK", "data": {"accepted": True}}
    assert server.request_counts["/v3/local-token/getChat"] == 2
    assert len(server.request_times) == 2
    assert server.request_times[1] - server.request_times[0] >= 0.15


def test_side_effecting_method_is_not_retried_after_interrupted_response_body(mock_api):
    base_url, server = mock_api
    server.truncate_method = "sendMessage"
    server.truncate_remaining = 1
    bot = Webot("local-token", base_url=base_url, api_max_retries=3)

    with pytest.raises(RuntimeError, match="response stream failed"):
        asyncio.run(bot.api_call("sendMessage", chat_id="chat-1", text="hello"))

    assert server.request_counts["/v3/local-token/sendMessage"] == 1


def test_safe_read_method_honors_http_date_retry_after(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 429
    server.retry_after = formatdate(time.time() + 2, usegmt=True)
    server.failures_remaining = 1
    bot = Webot("local-token", base_url=base_url)

    started = time.monotonic()
    result = asyncio.run(bot.api_call("getMe"))
    elapsed = time.monotonic() - started

    assert result["status"] == "OK"
    assert elapsed >= 1.0
    assert server.request_counts["/v3/local-token/getMe"] == 2


def test_http_date_retry_after_above_configured_limit_is_not_retried_early(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 429
    server.retry_after = formatdate(time.time() + 60, usegmt=True)
    server.failures_remaining = 2
    bot = Webot(
        "local-token",
        base_url=base_url,
        api_max_retries=3,
        api_retry_max_after=0.1,
    )

    started = time.monotonic()
    with pytest.raises(RuntimeError, match=r"HTTP error: 429"):
        asyncio.run(bot.api_call("getMe"))
    elapsed = time.monotonic() - started

    assert server.request_counts["/v3/local-token/getMe"] == 1
    assert elapsed < 0.5


def test_retry_after_above_configured_limit_is_not_retried_early(mock_api):
    base_url, server = mock_api
    server.retry_method = "getMe"
    server.retry_status = 429
    server.retry_after = "60"
    server.failures_remaining = 5
    bot = Webot(
        "local-token",
        base_url=base_url,
        api_max_retries=3,
        api_retry_max_after=0.1,
    )

    started = time.monotonic()
    with pytest.raises(RuntimeError, match=r"HTTP error: 429"):
        asyncio.run(bot.api_call("getMe"))
    elapsed = time.monotonic() - started

    assert server.request_counts["/v3/local-token/getMe"] == 1
    assert elapsed < 0.5


def test_api_retry_configuration_limits_attempts(mock_api):
    base_url, server = mock_api
    server.retry_method = "getChat"
    server.retry_status = 503
    server.failures_remaining = 5
    bot = Webot(
        "local-token",
        base_url=base_url,
        api_max_retries=1,
        api_retry_initial_delay=0.05,
        api_retry_max_delay=0.05,
    )

    with pytest.raises(RuntimeError, match=r"HTTP error: 503"):
        asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert server.request_counts["/v3/local-token/getChat"] == 2


def test_api_retry_can_be_disabled(mock_api):
    base_url, server = mock_api
    server.retry_method = "getChat"
    server.retry_status = 503
    server.failures_remaining = 5
    bot = Webot("local-token", base_url=base_url, api_max_retries=0)

    with pytest.raises(RuntimeError, match=r"HTTP error: 503"):
        asyncio.run(bot.api_call("getChat", chat_id="chat-1"))

    assert server.request_counts["/v3/local-token/getChat"] == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"api_max_retries": -1},
        {"api_max_retries": 11},
        {"api_retry_initial_delay": 0},
        {"api_retry_max_delay": 0.1, "api_retry_initial_delay": 0.5},
        {"api_retry_max_after": 301},
    ],
)
def test_invalid_api_retry_configuration_is_rejected(kwargs):
    with pytest.raises((TypeError, ValueError)):
        Webot("local-token", **kwargs)
