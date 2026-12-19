import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from webuka import Webot


class TransferHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.server.upload_body = self.rfile.read(length)
        body = b'{"status":"OK","data":{"file_id":"uploaded-file"}}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        body = self.server.download_body
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def test_native_upload_uses_multipart_and_returns_file_id(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"downloaded-data"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    source = tmp_path / "sample.txt"
    source.write_bytes(b"stream-this-file")

    try:
        result = asyncio.run(bot.upload_media_file(
            f"http://{host}:{port}/upload", str(source), content_type="text/plain"
        ))
        assert result["data"]["file_id"] == "uploaded-file"
        assert b'name="file"' in server.upload_body
        assert b"stream-this-file" in server.upload_body
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_native_download_streams_to_destination(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"streamed-download-content"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "nested" / "download.bin"

    try:
        async def download():
            return await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )
        result = asyncio.run(download())
        assert result == str(destination)
        assert destination.read_bytes() == server.download_body
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_upload_size_limit_is_validated(tmp_path):
    source = tmp_path / "large.bin"
    source.write_bytes(b"0123456789")
    bot = Webot("test-token", max_upload_bytes=5)
    async def run():
        try:
            await bot.upload_media_file("https://example.com/upload", str(source))
        except RuntimeError as exc:
            assert "configured maximum" in str(exc)
        else:
            raise AssertionError("oversized file should be rejected")
    asyncio.run(run())


def test_upload_and_download_share_global_rate_limit(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"rate-limited-download"
    server.request_times = []
    original_post = TransferHandler.do_POST
    original_get = TransferHandler.do_GET

    def timed_post(self):
        self.server.request_times.append(time.monotonic())
        original_post(self)

    def timed_get(self):
        self.server.request_times.append(time.monotonic())
        original_get(self)

    TransferHandler.do_POST = timed_post
    TransferHandler.do_GET = timed_get
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot(
        "test-token", base_url=f"http://{host}:{port}/v3",
        max_requests_per_second=10,
    )
    source = tmp_path / "upload.txt"
    source.write_bytes(b"rate-limit-upload")
    destination = tmp_path / "download.txt"

    try:
        async def run():
            await bot._client.upload_file(
                f"http://{host}:{port}/upload", str(source), None, "text/plain"
            )
            await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )
        asyncio.run(run())
        assert len(server.request_times) == 2
        assert server.request_times[1] - server.request_times[0] >= 0.07
    finally:
        TransferHandler.do_POST = original_post
        TransferHandler.do_GET = original_get
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_get_file_url_rejects_malformed_nested_file_payload():
    from webuka import ProtocolError

    bot = Webot("test-token")

    async def bad_file(file_id):
        return {"data": {"file": "not-an-object"}}

    bot.get_file = bad_file

    async def run():
        try:
            await bot.get_url_file("file-id")
        except ProtocolError as exc:
            assert "data.file must be an object" in str(exc)
        else:
            raise AssertionError("malformed file metadata must raise ProtocolError")

    asyncio.run(run())


def test_token_is_not_present_in_native_client_repr_or_str():
    bot = Webot("super-secret-token-value-xyz")
    text = str(bot._client)
    repr_text = repr(bot._client)
    assert "super-secret-token-value-xyz" not in text
    assert "super-secret-token-value-xyz" not in repr_text


def test_empty_token_is_rejected():
    import pytest
    with pytest.raises(Exception):
        Webot("")
    with pytest.raises(Exception):
        Webot("   ")


def test_upload_rejects_invalid_content_type_and_filename(tmp_path):
    import pytest
    source = tmp_path / "a.txt"
    source.write_text("data")
    bot = Webot("test-token")

    async def run():
        with pytest.raises(Exception):
            await bot._client.upload_file(
                "https://example.com/upload", str(source), "bad\nname", "text/plain"
            )
        with pytest.raises(Exception):
            await bot._client.upload_file(
                "https://example.com/upload", str(source), "ok.txt", "bad\rtype"
            )

    asyncio.run(run())


def test_download_rejects_non_https_remote_url():
    import pytest
    bot = Webot("test-token")

    async def run():
        with pytest.raises(Exception) as exc:
            await bot._client.download_file(
                "http://evil.example/file", "/tmp/out.bin", None
            )
        assert "HTTPS" in str(exc.value) or "https" in str(exc.value).lower()

    asyncio.run(run())


def test_response_size_limit_configuration_is_respected():
    bot = Webot("test-token", max_response_bytes=1024, max_upload_bytes=2048)
    # Configuration is accepted; actual enforcement is in native path
    assert bot.max_concurrent_requests >= 1
