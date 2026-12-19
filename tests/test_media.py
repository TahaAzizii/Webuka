import asyncio
import json
import threading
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
