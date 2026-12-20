"""Framework-independent ASGI webhook receiver with bounded request handling."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections import OrderedDict
from typing import Any


def _deduplication_key(update: dict[str, Any]) -> str | None:
    explicit_id = update.get("update_id")
    if explicit_id is not None and str(explicit_id):
        return "id:" + str(explicit_id)
    update_type = update.get("type")
    # Every typed event can be delivered more than once, not only message
    # updates. Hash the normalized event payload when the provider omits an ID.
    if not isinstance(update_type, str) or not update_type.strip():
        return None
    try:
        canonical = json.dumps(
            update, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return None
    return "payload:" + hashlib.sha256(canonical).hexdigest()


class WebhookApp:
    """A small ASGI HTTP app; run it with any ASGI server."""

    __slots__ = (
        "bot", "path", "secret_token", "max_body_bytes", "_max_concurrent",
        "_active", "_seen", "_processing", "_seen_limit",
    )

    def __init__(
        self, bot: Any, *, path: str = "/webhook", secret_token: str | None = None,
        max_body_bytes: int = 1024 * 1024, max_concurrent_updates: int = 32,
        deduplicate_updates: int = 4096,
    ) -> None:
        if not path.startswith("/") or "?" in path or "#" in path:
            raise ValueError("webhook path must be an absolute URL path without query or fragment")
        if isinstance(max_body_bytes, bool) or not isinstance(max_body_bytes, int) or max_body_bytes < 1:
            raise ValueError("max_body_bytes must be a positive integer")
        if isinstance(max_concurrent_updates, bool) or not isinstance(max_concurrent_updates, int) or max_concurrent_updates < 1:
            raise ValueError("max_concurrent_updates must be a positive integer")
        if isinstance(deduplicate_updates, bool) or not isinstance(deduplicate_updates, int) or deduplicate_updates < 0:
            raise ValueError("deduplicate_updates must be a non-negative integer")
        if secret_token is not None and (not isinstance(secret_token, str) or not secret_token):
            raise ValueError("secret_token must be a non-empty string when provided")
        self.bot = bot
        self.path = path
        self.secret_token = secret_token
        self.max_body_bytes = max_body_bytes
        self._max_concurrent = max_concurrent_updates
        self._active = 0
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._processing: set[str] = set()
        self._seen_limit = deduplicate_updates

    async def _respond(self, send, status: int, body: bytes) -> None:
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            return
        if scope.get("path") != self.path:
            await self._respond(send, 404, b'{"error":"not_found"}')
            return
        if scope.get("method") != "POST":
            await self._respond(send, 405, b'{"error":"method_not_allowed"}')
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", ())
        }
        if self.secret_token is not None:
            supplied = headers.get("x-webhook-secret", "")
            if not hmac.compare_digest(
                supplied.encode("utf-8"), self.secret_token.encode("utf-8")
            ):
                await self._respond(send, 401, b'{"error":"unauthorized"}')
                return

        content_type = headers.get("content-type", "")
        media_type = content_type.split(";", 1)[0].strip().lower()
        if content_type and media_type != "application/json":
            await self._respond(send, 415, b'{"error":"unsupported_media_type"}')
            return

        length = headers.get("content-length")
        if length is not None:
            try:
                parsed_length = int(length)
                if parsed_length < 0:
                    raise ValueError
                if parsed_length > self.max_body_bytes:
                    await self._respond(send, 413, b'{"error":"payload_too_large"}')
                    return
            except ValueError:
                await self._respond(send, 400, b'{"error":"invalid_content_length"}')
                return

        # Reject overload before buffering request bodies; never queue unlimited updates.
        # No await occurs between the capacity check and increment: concurrent
        # ASGI tasks cannot slip through and accumulate behind a semaphore.
        if self._active >= self._max_concurrent:
            await self._respond(send, 503, b'{"error":"webhook_capacity_reached"}')
            return
        self._active += 1
        reserved_update_id: str | None = None
        try:
            body = bytearray()
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return
                if event["type"] != "http.request":
                    continue
                chunk = event.get("body", b"")
                if len(body) + len(chunk) > self.max_body_bytes:
                    await self._respond(send, 413, b'{"error":"payload_too_large"}')
                    return
                body.extend(chunk)
                if not event.get("more_body", False):
                    break

            try:
                update = json.loads(body)
            except (UnicodeDecodeError, json.JSONDecodeError):
                await self._respond(send, 400, b'{"error":"invalid_json"}')
                return
            if not isinstance(update, dict):
                await self._respond(send, 400, b'{"error":"invalid_update"}')
                return
            # Rubika sends receiveUpdate as {"update": {...}} and
            # receiveInlineMessage as {"inline_message": {...}}.
            if "update" in update:
                envelope = {key: value for key, value in update.items() if key != "update"}
                nested_update = update["update"]
                if not isinstance(nested_update, dict) or not isinstance(nested_update.get("type"), str) or not nested_update.get("type").strip():
                    await self._respond(send, 400, b'{"error":"invalid_update"}')
                    return
                # Preserve transport-envelope metadata (for example update_id),
                # while the actual event payload remains authoritative.
                update = {**envelope, **nested_update}
            elif "inline_message" in update:
                inline_message = update["inline_message"]
                if not isinstance(inline_message, dict):
                    await self._respond(send, 400, b'{"error":"invalid_update"}')
                    return
                envelope = {
                    key: value for key, value in update.items()
                    if key not in {"inline_message", "type"}
                }
                update = {
                    **envelope,
                    "type": "ReceiveQuery",
                    "inline_message": inline_message,
                }
            elif not isinstance(update.get("type"), str) or not update.get("type").strip():
                await self._respond(send, 400, b'{"error":"invalid_update"}')
                return

            update_key = _deduplication_key(update)
            if update_key is not None and self._seen_limit:
                key = update_key
                if key in self._seen:
                    self._seen.move_to_end(key)
                    await self._respond(send, 200, b'{"ok":true,"duplicate":true}')
                    return
                if key in self._processing:
                    # Do not acknowledge an update still being processed: if its
                    # first delivery fails, the provider must be allowed to retry.
                    await self._respond(send, 503, b'{"error":"duplicate_update_in_progress"}')
                    return
                self._processing.add(key)
                reserved_update_id = key

            try:
                await self.bot._dispatch_update(update)
            except Exception:
                await self._respond(send, 500, b'{"error":"update_processing_failed"}')
                return

            if reserved_update_id is not None:
                key = reserved_update_id
                self._processing.discard(key)
                reserved_update_id = None
                self._seen[key] = None
                self._seen.move_to_end(key)
                while len(self._seen) > self._seen_limit:
                    self._seen.popitem(last=False)

            await self._respond(send, 200, b'{"ok":true}')
        finally:
            if reserved_update_id is not None:
                self._processing.discard(reserved_update_id)
            self._active -= 1
