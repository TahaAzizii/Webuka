"""Clear, categorized errors for Webuka's public Python API."""
from __future__ import annotations

import os
import re
import sys


class WebukaError(RuntimeError):
    """Base class for all expected Webuka runtime failures."""

    code = "WEBUKA_ERROR"
    color = "\033[31m"

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        text = f"[{self.code}] {self.message}"
        if self.hint:
            text += f"\nHint: {self.hint}"
        if (
            getattr(sys.stderr, "isatty", lambda: False)()
            and "NO_COLOR" not in os.environ
            and os.environ.get("TERM") != "dumb"
        ):
            return f"{self.color}{text}\033[0m"
        return text


class APIError(WebukaError):
    """Rubika rejected a validly delivered API request."""
    code = "RUBIKA_API_ERROR"
    color = "\033[31m"


class HTTPError(WebukaError):
    """The HTTP server returned a non-success status."""

    code = "HTTP_ERROR"
    color = "\033[31m"

    def __init__(self, message: str, *, status_code: int | None = None, hint: str | None = None) -> None:
        super().__init__(message, hint=hint)
        self.status_code = status_code


class TransportError(WebukaError):
    """A network connection or response stream failed."""
    code = "TRANSPORT_ERROR"
    color = "\033[33m"


class CapacityError(WebukaError):
    """The configured in-flight request limit has been reached."""
    code = "CAPACITY_LIMIT"
    color = "\033[33m"


class ResponseLimitError(WebukaError):
    """A response exceeded the configured memory boundary."""
    code = "RESPONSE_TOO_LARGE"
    color = "\033[33m"


class TransferError(WebukaError):
    """A local or remote file transfer failed."""
    code = "FILE_TRANSFER_ERROR"
    color = "\033[33m"


class TransferLimitError(WebukaError):
    """A file exceeded the configured transfer-size boundary."""
    code = "TRANSFER_TOO_LARGE"
    color = "\033[33m"


class ProtocolError(WebukaError):
    """Rubika returned data that Webuka could not decode or normalize."""
    code = "PROTOCOL_ERROR"
    color = "\033[35m"


def translate_native_error(exc: RuntimeError) -> WebukaError:
    message = str(exc)
    if message.startswith("Webuka request capacity reached"):
        return CapacityError(message, hint="Increase max_concurrent_requests or wait for an active request to finish.")
    if message.startswith("Rubika API error"):
        return APIError(message, hint="Check the method name, parameters, bot permissions, and Rubika API response.")
    if "HTTP error:" in message:
        match = re.search(r"HTTP error:\\s*(\\d{3})", message)
        status_code = int(match.group(1)) if match else None
        return HTTPError(
            message,
            status_code=status_code,
            hint="Check the endpoint, request parameters, and the remote service status.",
        )
    if "configured maximum" in message or "configured limit of" in message:
        return TransferLimitError(message, hint="Increase max_upload_bytes or pass a smaller file when appropriate.")
    if "upload" in message.lower() or "download" in message.lower():
        return TransferError(message, hint="Check the file path, permissions, upload URL, and network connection.")
    if "response exceeded configured limit" in message:
        return ResponseLimitError(message, hint="Raise max_response_bytes only if the larger response is expected.")
    if "invalid JSON" in message or "Could not convert API response" in message:
        return ProtocolError(message, hint="The response did not match the expected JSON protocol.")
    if "transport error" in message or "response stream failed" in message:
        return TransportError(message, hint="Check network connectivity, DNS, TLS, and the configured timeout.")
    return WebukaError(message)
