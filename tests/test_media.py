import pytest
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


def test_upload_and_download_support_unicode_paths(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = "دادهٔ آزمایشی Webuka".encode("utf-8")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    source_dir = tmp_path / "پوشهٔ آپلود"
    source_dir.mkdir()
    source = source_dir / "فایل نمونه.txt"
    source.write_bytes("متن آزمایشی".encode("utf-8"))
    destination_dir = tmp_path / "پوشهٔ دانلود"
    destination = destination_dir / "دریافت شده.bin"

    try:
        async def run():
            uploaded = await bot._client.upload_file(
                f"http://{host}:{port}/upload",
                str(source),
                None,
                "text/plain",
                None,
            )
            assert uploaded["data"]["file_id"] == "uploaded-file"
            downloaded = await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )
            assert downloaded == str(destination)

        asyncio.run(run())
        assert source.read_bytes() == "متن آزمایشی".encode("utf-8")
        assert destination.read_bytes() == server.download_body
        assert list(destination_dir.glob("*.part")) == []
        assert list(destination_dir.glob(".*.webuka-*.part")) == []
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_download_parent_is_a_file_fails_before_network_request(tmp_path):
    class CountingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.request_count += 1
            body = b"unexpected-request"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), CountingHandler)
    server.request_count = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    blocking_parent = tmp_path / "not-a-directory"
    blocking_parent.write_bytes(b"keep-this-file")
    destination = blocking_parent / "download.bin"

    try:
        async def run():
            with pytest.raises(RuntimeError, match="Could not create download directory"):
                await bot._client.download_file(
                    f"http://{host}:{port}/download", str(destination), None
                )

        asyncio.run(run())
        assert server.request_count == 0
        assert blocking_parent.read_bytes() == b"keep-this-file"
        assert not destination.exists()
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_file_transfers_use_transfer_timeout_not_api_timeout(tmp_path):
    class DelayedTransferHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            time.sleep(0.25)
            body = b'{"status":"OK","data":{"file_id":"delayed-upload"}}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            time.sleep(0.25)
            body = b"delayed-download-body"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), DelayedTransferHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3", timeout=0.05)
    source = tmp_path / "small-upload.bin"
    source.write_bytes(b"small-upload-payload")
    destination = tmp_path / "delayed-download.bin"

    try:
        async def run():
            uploaded = await bot._client.upload_file(
                f"http://{host}:{port}/upload",
                str(source),
                None,
                "application/octet-stream",
                None,
            )
            assert uploaded["data"]["file_id"] == "delayed-upload"
            downloaded = await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )
            assert downloaded == str(destination)

        asyncio.run(run())
        assert destination.read_bytes() == b"delayed-download-body"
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


def test_send_media_reuses_existing_file_id_without_upload():
    bot = Webot("test-token")
    calls = []

    async def fake_api_call(method, **params):
        calls.append((method, params))
        return {"status": "OK", "data": {"message_id": "sent-message"}}

    async def fail_upload(*args, **kwargs):
        raise AssertionError("an existing file_id must not trigger an upload")

    bot.api_call = fake_api_call
    bot.upload_media_file = fail_upload

    async def run():
        result = await bot.send_document(
            "chat-1", file_id="stored-file", text="reused caption",
            reply_to_message_id="message-0",
        )
        assert result["data"]["message_id"] == "sent-message"
        assert calls == [(
            "sendFile",
            {
                "chat_id": "chat-1",
                "file_id": "stored-file",
                "text": "reused caption",
                "reply_to_message_id": "message-0",
            },
        )]

    asyncio.run(run())


def test_resend_aliases_validate_file_id_and_reuse_send_file():
    bot = Webot("test-token")
    calls = []

    async def fake_send_media(chat_id, path, **params):
        calls.append((chat_id, params.get("file_id"), params))
        return {"status": "OK"}

    bot.send_media = fake_send_media

    async def run():
        await bot.re_send("chat-2", file_id="file-2", caption="again")
        await bot.resend_media("chat-3", file_id="file-3", text="once more")
        assert calls[0][0:2] == ("chat-2", "file-2")
        assert calls[0][2]["text"] == "again"
        assert calls[1][0:2] == ("chat-3", "file-3")
        assert calls[1][2]["text"] == "once more"
        for invalid in ("", "   "):
            try:
                await bot.send_media("chat-4", file_id=invalid)
            except ValueError as exc:
                assert "file_id" in str(exc)
            else:
                raise AssertionError("invalid file_id must be rejected")

    asyncio.run(run())


def test_send_media_requires_exactly_one_source():
    bot = Webot("test-token")

    async def run():
        for kwargs in ({}, {"path": "local.bin", "file_id": "existing"}):
            try:
                await bot.send_media("chat-5", **kwargs)
            except ValueError as exc:
                assert "exactly one" in str(exc)
            else:
                raise AssertionError("ambiguous media source must be rejected")

    asyncio.run(run())


def test_native_upload_infers_mime_in_rust_when_not_overridden(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    # Deliberately misleading extension: Rust should trust the file signature.
    source = tmp_path / "renamed.jpg"
    source.write_bytes(b"%PDF-1.7\nminimal")

    try:
        result = asyncio.run(bot.upload_media_file(
            f"http://{host}:{port}/upload", str(source)
        ))
        assert result["data"]["file_id"] == "uploaded-file"
        assert b"Content-Type: application/pdf" in server.upload_body
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()

def test_transfer_admission_is_bounded_independently(tmp_path):
    started = threading.Event()
    release = threading.Event()

    class BlockingTransferHandler(TransferHandler):
        def do_POST(self):
            started.set()
            release.wait(timeout=5)
            super().do_POST()

    server = ThreadingHTTPServer(("127.0.0.1", 0), BlockingTransferHandler)
    server.download_body = b""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot(
        "test-token",
        base_url=f"http://{host}:{port}/v3",
        max_concurrent_requests=4,
        max_concurrent_transfers=1,
    )
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"first")
    second.write_bytes(b"second")

    async def run():
        task = asyncio.create_task(
            bot._client.upload_file(f"http://{host}:{port}/upload", str(first))
        )
        try:
            assert await asyncio.to_thread(started.wait, 2), "first upload did not reach server"
            try:
                await bot._client.upload_file(
                    f"http://{host}:{port}/upload", str(second)
                )
            except RuntimeError as exc:
                assert "transfer capacity reached" in str(exc)
            else:
                raise AssertionError("second transfer must be rejected at the configured limit")
        finally:
            release.set()
        await task

    try:
        asyncio.run(run())
    finally:
        release.set()
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()

def test_upload_reports_native_progress_in_monotonic_order(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    source = tmp_path / "progress.bin"
    source.write_bytes(b"x" * (256 * 1024))
    progress = []

    try:
        result = asyncio.run(bot.upload_media_file(
            f"http://{host}:{port}/upload", str(source),
            progress_callback=lambda sent, total: progress.append((sent, total)),
        ))
        assert result["data"]["file_id"] == "uploaded-file"
        assert progress
        assert progress == sorted(progress)
        assert progress[-1] == (source.stat().st_size, source.stat().st_size)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_upload_callback_failure_is_reported_as_callback_error(tmp_path):
    from webuka.errors import CallbackError, translate_native_error

    class CallbackFailureHandler(TransferHandler):
        def do_POST(self):
            self.server.expected_upload_length = int(self.headers.get("Content-Length", "0"))
            self.server.upload_body = self.rfile.read(self.server.expected_upload_length)

    server = ThreadingHTTPServer(("127.0.0.1", 0), CallbackFailureHandler)
    server.download_body = b""
    server.expected_upload_length = 0
    server.upload_body = b""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    source = tmp_path / "callback-failure.bin"
    original = b"upload-source-must-remain-unchanged" * 8192
    source.write_bytes(original)

    def fail_callback(sent, total):
        raise ValueError("progress observer failed")

    try:
        with pytest.raises(RuntimeError, match="Upload progress callback failed") as caught:
            asyncio.run(
                bot.upload_media_file(
                    f"http://{host}:{port}/upload",
                    str(source),
                    progress_callback=fail_callback,
                )
            )
        assert isinstance(translate_native_error(caught.value), CallbackError)
        assert source.read_bytes() == original
        assert server.expected_upload_length > 0
        assert len(server.upload_body) < server.expected_upload_length
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_download_reports_native_progress_and_callback_errors_preserve_destination(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"download-progress" * 8192
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "progress-download.bin"
    progress = []

    async def download():
        return await bot._client.download_file(
            f"http://{host}:{port}/download", str(destination), None,
            lambda received, total: progress.append((received, total)),
        )

    try:
        asyncio.run(download())
        assert destination.read_bytes() == server.download_body
        assert progress
        assert progress == sorted(progress)
        assert progress[-1] == (len(server.download_body), len(server.download_body))
        destination.write_bytes(b"keep-existing")
        async def fail_download():
            await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None,
                lambda received, total: (_ for _ in ()).throw(ValueError("stop")),
            )
        try:
            asyncio.run(fail_download())
        except RuntimeError as exc:
            assert "progress callback failed" in str(exc).lower()
        else:
            raise AssertionError("callback failure must abort the transfer")
        assert destination.read_bytes() == b"keep-existing"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_progress_callback_must_be_sync_callable(tmp_path):
    bot = Webot("test-token")
    async def callback(sent, total):
        return None
    async def run():
        try:
            await bot.download("file-id", str(tmp_path / "x"), progress_callback=callback)
        except TypeError as exc:
            assert "synchronous callable" in str(exc)
        else:
            raise AssertionError("async progress callback must be rejected")
    asyncio.run(run())

def test_get_avatar_me_returns_url_and_optionally_downloads_once(tmp_path):
    bot = Webot("test-token")
    calls = []

    async def fake_get_me():
        return {"data": {"bot": {"avatar": {"file_id": "avatar-file"}}}}

    async def fake_get_file(file_id):
        calls.append(("get_file", file_id))
        return {"data": {"file": {"download_url": "https://cdn.example/avatar.jpg"}}}

    async def fake_download_url(url, save_as, *, max_bytes=None, progress_callback=None):
        calls.append(("download", url, save_as, max_bytes, progress_callback))
        return str(save_as)

    bot.get_me = fake_get_me
    bot.get_file = fake_get_file
    bot._download_url = fake_download_url
    callback = lambda sent, total: None

    async def run():
        url = await bot.get_avatar_me()
        assert url == "https://cdn.example/avatar.jpg"
        saved_url = await bot.get_avatar_me(
            str(tmp_path / "avatar.jpg"), max_bytes=1024, progress_callback=callback
        )
        assert saved_url == url

    asyncio.run(run())
    assert calls == [
        ("get_file", "avatar-file"),
        ("get_file", "avatar-file"),
        ("download", "https://cdn.example/avatar.jpg", str(tmp_path / "avatar.jpg"), 1024, callback),
    ]


def test_get_avatar_me_returns_none_when_bot_has_no_avatar():
    bot = Webot("test-token")

    async def fake_get_me():
        return {"data": {"bot": {"avatar": {}}}}

    bot.get_me = fake_get_me
    assert asyncio.run(bot.get_avatar_me()) is None


def test_get_avatar_me_rejects_async_progress_callback():
    bot = Webot("test-token")

    async def callback(sent, total):
        return None

    async def fake_get_me():
        raise AssertionError("callback validation must happen before API access")

    bot.get_me = fake_get_me

    async def run():
        try:
            await bot.get_avatar_me("avatar.jpg", progress_callback=callback)
        except TypeError as exc:
            assert "synchronous callable" in str(exc)
        else:
            raise AssertionError("async progress callback must be rejected")

    asyncio.run(run())


def test_send_gif_uses_rubika_file_media_and_gif_extension():
    bot = Webot("test-token")
    calls = []

    async def fake_send_media(chat_id, path, **options):
        calls.append((chat_id, path, options))
        return {"status": "OK"}

    bot.send_media = fake_send_media

    async def run():
        await bot.send_gif("chat-1", r"media\animation.mp4")
        await bot.send_gif("chat-2", "animation", file_name="custom-name")
        await bot.send_gif("chat-3", file_id="stored-gif")

    asyncio.run(run())
    assert calls == [
        ("chat-1", r"media\animation.mp4", {"media_type": "File", "file_name": "animation.gif"}),
        ("chat-2", "animation", {"file_name": "custom-name.gif", "media_type": "File"}),
        ("chat-3", None, {"file_id": "stored-gif", "file_name": "gif.gif", "media_type": "File"}),
    ]



def test_send_file_and_resend_keep_rubka_positional_contract():
    bot = Webot("test-token")
    captured = []

    async def send_media(chat_id, path, **kwargs):
        captured.append((chat_id, path, kwargs))
        return {"status": "OK"}

    bot.send_media = send_media

    async def run():
        await bot.send_file("chat-1", "local.bin", "stored-id", "caption", "name.bin",
                            {"i": []}, {"c": []}, "reply", True, "New", "HTML", None)
        await bot.re_send("chat-2", None, "stored-id", "again", "again.bin",
                          {"i": []}, {"c": []}, "reply-2", False, "None", "Markdown", None)
        assert captured[0][1] == "local.bin"
        assert captured[0][2]["file_id"] is None
        assert captured[0][2]["text"] == "caption"
        assert captured[0][2]["file_name"] == "name.bin"
        assert captured[1][1] is None
        assert captured[1][2]["file_id"] == "stored-id"
        assert captured[1][2]["text"] == "again"

    asyncio.run(run())


def test_send_gif_and_music_use_rubka_filename_rules():
    bot = Webot("test-token")
    captured = []

    async def send_media(chat_id, path, **kwargs):
        captured.append((path, kwargs))
        return {"status": "OK"}

    bot.send_media = send_media

    async def run():
        await bot.send_gif("chat-1", "animations/clip.gif", "existing", "caption")
        await bot.send_music("chat-2", "audio/song.opus", "existing", "caption")
        await bot.send_music("chat-3", file_id="music-id")
        assert captured[0][1]["file_name"] == "clip.gif"
        assert captured[0][1]["file_id"] is None
        assert captured[1][1]["file_name"] == "song.opus"
        assert captured[1][1]["file_id"] is None
        assert captured[2][1]["file_name"] == "music.flac"

    asyncio.run(run())



def test_download_options_are_validated_before_get_file_request(tmp_path):
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"data": {"download_url": "https://cdn.example.test/file.bin"}}

    bot.api_call = api_call

    async def run():
        for invalid_limit in (0, -1, True, 1.5, "1024"):
            with pytest.raises(ValueError, match="max_bytes"):
                await bot.download("file-id", tmp_path / "file.bin", max_bytes=invalid_limit)

        for invalid_path in ("", "   ", None):
            with pytest.raises(ValueError, match="save_as"):
                await bot.download("file-id", invalid_path)

    asyncio.run(run())
    assert calls == []


def test_download_options_reject_async_progress_callback_before_request(tmp_path):
    bot = Webot("test-token")
    calls = []

    async def api_call(method, **params):
        calls.append((method, params))
        return {"data": {"download_url": "https://cdn.example.test/file.bin"}}

    async def callback(received, total):
        return None

    bot.api_call = api_call

    async def run():
        with pytest.raises(TypeError, match="synchronous callable"):
            await bot.download("file-id", tmp_path / "file.bin", progress_callback=callback)

    asyncio.run(run())
    assert calls == []




def test_download_preflight_failure_does_not_consume_rate_slot(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"unused-download"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot(
        "test-token",
        base_url=f"http://{host}:{port}/v3",
        max_requests_per_second=1,
    )
    destination = tmp_path / "already-there.bin"
    destination.write_bytes(b"preserve-me")

    try:
        async def run():
            await bot.api_call("echo")
            started = time.monotonic()
            with pytest.raises(RuntimeError, match="already exists"):
                await bot._client.download_file(
                    f"http://{host}:{port}/download", str(destination), None
                )
            elapsed = time.monotonic() - started
            assert elapsed < 0.3, (
                "local destination validation should happen before waiting "
                f"for a network rate slot (elapsed {elapsed:.3f}s)"
            )
            assert destination.read_bytes() == b"preserve-me"

        asyncio.run(run())
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()

def test_native_download_never_replaces_existing_destination(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"replacement-content"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "existing.bin"
    destination.write_bytes(b"keep-this-content")

    try:
        async def download():
            await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )

        try:
            asyncio.run(download())
        except RuntimeError as exc:
            assert "already exists" in str(exc).lower()
        else:
            raise AssertionError("download must not replace an existing destination")
        assert destination.read_bytes() == b"keep-this-content"
        assert not list(tmp_path.glob(".existing.bin.webuka-*.part"))
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()



def test_native_download_never_overwrites_destination_created_mid_transfer(tmp_path):
    started = threading.Event()
    release = threading.Event()

    class RacingDownloadHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"new-download-content"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:5])
            self.wfile.flush()
            started.set()
            release.wait(timeout=5)
            try:
                self.wfile.write(body[5:])
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), RacingDownloadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "racing-destination.bin"
    original = b"created-by-another-process"

    try:
        async def download():
            task = asyncio.create_task(
                bot._client.download_file(
                    f"http://{host}:{port}/download", str(destination), None
                )
            )
            assert await asyncio.to_thread(started.wait, 3)
            destination.write_bytes(original)
            release.set()
            with pytest.raises(RuntimeError, match="finalize|already exists|File exists"):
                await task

        asyncio.run(download())
        assert destination.read_bytes() == original
        assert not list(tmp_path.glob(".racing-destination.bin.webuka-*.part"))
    finally:
        release.set()
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_native_download_enforces_limit_without_content_length(tmp_path):
    class ChunkedHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for chunk in (b"1234", b"5678", b"90ab"):
                try:
                    self.wfile.write(f"{len(chunk):X}\r\n".encode("ascii"))
                    self.wfile.write(chunk + b"\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ChunkedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "chunked-over-limit.bin"

    try:
        async def download():
            with pytest.raises(RuntimeError, match="configured limit"):
                await bot._client.download_file(
                    f"http://{host}:{port}/download",
                    str(destination),
                    8,
                    None,
                )

        asyncio.run(download())
        assert not destination.exists()
        assert not list(tmp_path.glob(".chunked-over-limit.bin.webuka-*.part"))
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_native_download_rejects_truncated_content_length_response(tmp_path):
    class TruncatedHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"short")
            self.wfile.flush()
            self.close_connection = True

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), TruncatedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "truncated.bin"

    try:
        async def download():
            await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )

        with pytest.raises(RuntimeError, match="stream|transport|response"):
            asyncio.run(download())
        assert not destination.exists()
        assert not list(tmp_path.glob(".truncated.bin.webuka-*.part"))
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()



def test_native_download_cleans_partial_file_after_chunked_disconnect(tmp_path):
    class InterruptedChunkedHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"5\r\nshort\r\n")
            self.wfile.flush()
            self.close_connection = True

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), InterruptedChunkedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "interrupted-chunked.bin"

    try:
        async def download():
            await bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )

        with pytest.raises(RuntimeError, match="stream|transport|response"):
            asyncio.run(download())
        assert not destination.exists()
        assert not list(tmp_path.glob(".interrupted-chunked.bin.webuka-*.part"))
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_download_callback_failure_removes_partial_temp_file(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), TransferHandler)
    server.download_body = b"callback-abort-payload" * 4096
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "callback-abort.bin"
    callback_calls = []

    def fail_after_first_chunk(received, total):
        callback_calls.append((received, total))
        raise ValueError("stop after writing a chunk")

    try:
        async def download():
            await bot._client.download_file(
                f"http://{host}:{port}/download",
                str(destination),
                None,
                fail_after_first_chunk,
            )

        with pytest.raises(RuntimeError, match="progress callback failed"):
            asyncio.run(download())
        assert callback_calls
        assert callback_calls[0][0] > 0
        assert not destination.exists()
        assert not list(tmp_path.glob(".callback-abort.bin.webuka-*.part"))
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_native_download_cancellation_removes_temporary_file(tmp_path):
    started = threading.Event()

    class SlowDownloadHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"x" * 1024
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:16])
            self.wfile.flush()
            started.set()
            time.sleep(0.5)
            try:
                self.wfile.write(body[16:])
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowDownloadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    destination = tmp_path / "cancelled.bin"

    async def run():
        task = asyncio.create_task(
            bot._client.download_file(
                f"http://{host}:{port}/download", str(destination), None
            )
        )
        try:
            assert await asyncio.to_thread(started.wait, 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.sleep(0.05)
            assert not destination.exists()
            assert not list(tmp_path.glob(".cancelled.bin.webuka-*.part"))
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()



def test_cancelled_download_releases_request_and_transfer_capacity(tmp_path):
    started = threading.Event()
    release = threading.Event()
    request_count = []
    count_lock = threading.Lock()
    expected_body = b"second-download-completed"

    class CapacityAfterCancelHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            with count_lock:
                request_count.append(self.path)
                number = len(request_count)
            if number == 1:
                body = b"x" * 4096
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:16])
                self.wfile.flush()
                started.set()
                release.wait(timeout=2)
                try:
                    self.wfile.write(body[16:])
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                return

            self.send_response(200)
            self.send_header("Content-Length", str(len(expected_body)))
            self.end_headers()
            self.wfile.write(expected_body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), CapacityAfterCancelHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot(
        "test-token",
        base_url=f"http://{host}:{port}/v3",
        max_concurrent_requests=1,
        max_concurrent_transfers=1,
    )
    cancelled_destination = tmp_path / "cancelled-capacity.bin"
    completed_destination = tmp_path / "completed-after-cancel.bin"

    async def run():
        task = asyncio.create_task(
            bot._client.download_file(
                f"http://{host}:{port}/first",
                str(cancelled_destination),
                None,
            )
        )
        try:
            assert await asyncio.to_thread(started.wait, 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            release.set()

            result = await bot._client.download_file(
                f"http://{host}:{port}/second",
                str(completed_destination),
                None,
            )
            assert result == str(completed_destination)
            assert completed_destination.read_bytes() == expected_body
            assert not cancelled_destination.exists()
        finally:
            release.set()
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    try:
        asyncio.run(run())
        assert request_count == ["/first", "/second"]
    finally:
        release.set()
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_native_upload_cancellation_preserves_source_file(tmp_path):
    received = threading.Event()
    release = threading.Event()
    upload_incomplete = threading.Event()
    bytes_received = []

    class SlowUploadHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            expected = int(self.headers.get("Content-Length", "0"))
            received.set()
            total = 0
            try:
                first = self.rfile.read(1)
                total += len(first)
                release.wait(timeout=2)
                while True:
                    chunk = self.rfile.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                bytes_received.append(total)
                if expected and total < expected:
                    upload_incomplete.set()
                self.close_connection = True

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowUploadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    source = tmp_path / "source.bin"
    original = b"upload-source-data-" * (512 * 1024)
    source.write_bytes(original)

    async def run():
        task = asyncio.create_task(
            bot.upload_media_file(
                f"http://{host}:{port}/upload",
                str(source),
                content_type="application/octet-stream",
            )
        )
        try:
            assert await asyncio.to_thread(received.wait, 2)
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert source.read_bytes() == original
        finally:
            release.set()
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    try:
        asyncio.run(run())
        assert upload_incomplete.wait(2), "server did not observe an interrupted upload"
        assert bytes_received and bytes_received[0] < len(original) + 1024 * 1024
    finally:
        release.set()
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()

def test_native_upload_does_not_replay_file_to_redirect_target(tmp_path):
    class RedirectUploadHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            self.server.request_paths.append(self.path)
            if self.path == "/upload":
                self.send_response(307)
                self.send_header("Location", "/collect")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectUploadHandler)
    server.request_paths = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    bot = Webot("test-token", base_url=f"http://{host}:{port}/v3")
    source = tmp_path / "redirect-upload.bin"
    source.write_bytes(b"must-not-be-replayed")

    try:
        with pytest.raises(RuntimeError, match=r"HTTP error: 307"):
            asyncio.run(
                bot.upload_media_file(
                    f"http://{host}:{port}/upload",
                    str(source),
                    content_type="application/octet-stream",
                )
            )
        assert server.request_paths == ["/upload"]
        assert source.read_bytes() == b"must-not-be-replayed"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
