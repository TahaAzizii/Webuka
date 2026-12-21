"""Clear, structured and safely formatted errors for Webuka."""
from __future__ import annotations

import os
import re
import sys
from typing import Any


class WebukaError(RuntimeError):
    """Base class for expected Webuka runtime failures."""

    code = "WEBUKA_ERROR"
    color = "\033[31m"

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        retryable: bool = False,
        method: str | None = None,
        attempt: int = 1,
        max_attempts: int = 1,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.retryable = bool(retryable)
        self.method = method
        self.attempt = attempt
        self.max_attempts = max_attempts
        self.request_id = request_id
        self.details = dict(details) if details is not None else None
        self.retry_after = retry_after

    def to_dict(self) -> dict[str, Any]:
        """Return safe, structured error metadata without request secrets."""
        return {
            "type": type(self).__name__,
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "retryable": self.retryable,
            "method": self.method,
            "attempt": self.attempt,
            "max_attempts": self.max_attempts,
            "request_id": self.request_id,
            "details": self.details,
            "retry_after": self.retry_after,
            "status_code": getattr(self, "status_code", None),
        }

    def __str__(self) -> str:
        lines = [f"[{self.code}] {self.message}"]
        if self.method:
            lines.append(f"Method: {self.method}")
        status_code = getattr(self, "status_code", None)
        if status_code is not None:
            lines.append(f"HTTP status: {status_code}")
        if self.attempt > 1 or self.max_attempts > 1:
            lines.append(f"Attempts: {self.attempt}/{self.max_attempts}")
        if self.request_id:
            lines.append(f"Request ID: {self.request_id}")
        if self.hint:
            lines.append(f"Hint: {self.hint}")
        if self.retry_after is not None:
            lines.append(
                f"Server suggested waiting {self.retry_after:g} seconds before another attempt; repeat only if the operation is safe."
            )
        elif self.retryable:
            lines.append("Retry may succeed; use bounded retry with backoff.")
        rendered = "\n".join(lines)
        if (
            getattr(sys.stderr, "isatty", lambda: False)()
            and "NO_COLOR" not in os.environ
            and os.environ.get("TERM") != "dumb"
        ):
            return f"{self.color}{rendered}\033[0m"
        return rendered


class APIError(WebukaError):
    """The Bot API rejected a delivered request."""
    code = "API_ERROR"


class HTTPError(WebukaError):
    """The HTTP server returned a non-success status."""
    code = "HTTP_ERROR"

    def __init__(
        self, message: str, *, status_code: int | None = None,
        hint: str | None = None, retryable: bool = False, **metadata: Any,
    ) -> None:
        super().__init__(message, hint=hint, retryable=retryable, **metadata)
        self.status_code = status_code


class AuthenticationError(HTTPError):
    code = "AUTHENTICATION_ERROR"


class PermissionDeniedError(HTTPError):
    code = "PERMISSION_DENIED"


class RequestTimeoutError(HTTPError):
    code = "REQUEST_TIMEOUT"


class RateLimitError(HTTPError):
    code = "RATE_LIMITED"


class ServerError(HTTPError):
    code = "REMOTE_SERVER_ERROR"


class ClientHTTPError(HTTPError):
    code = "HTTP_CLIENT_ERROR"


class TransportError(WebukaError):
    """A network connection or response stream failed."""
    code = "TRANSPORT_ERROR"
    color = "\033[33m"


class NetworkTimeoutError(TransportError):
    code = "NETWORK_TIMEOUT"


class NetworkConnectionError(TransportError):
    code = "NETWORK_CONNECTION_ERROR"


class NetworkDNSError(TransportError):
    """DNS resolution failed; check the hostname and resolver configuration."""
    code = "NETWORK_DNS_ERROR"


class NetworkTLSError(TransportError):
    """TLS negotiation or certificate validation failed."""
    code = "NETWORK_TLS_ERROR"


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


class TransferLimitError(TransferError):
    """A file exceeded the configured transfer-size boundary."""
    code = "TRANSFER_TOO_LARGE"
    color = "\033[33m"


class TransferHTTPError(HTTPError):
    """An upload or download endpoint returned a non-success HTTP status."""
    code = "TRANSFER_HTTP_ERROR"


class TransferTimeoutError(TransferError):
    """A file transfer exceeded its total or idle deadline."""
    code = "TRANSFER_TIMEOUT"


class LocalFileError(TransferError):
    """A local file operation failed during a transfer."""
    code = "LOCAL_FILE_ERROR"


class CallbackError(WebukaError):
    """A user-supplied progress callback failed."""
    code = "CALLBACK_ERROR"


class ProtocolError(WebukaError):
    """The remote service returned data Webuka could not decode."""
    code = "PROTOCOL_ERROR"
    color = "\033[35m"


def translate_native_error(exc: RuntimeError) -> WebukaError:
    message = str(exc)
    lowered = message.lower()

    if message.startswith("Webuka request capacity reached"):
        return CapacityError(
            message,
            hint="Wait for an active request to finish or adjust max_concurrent_requests.",
        )

    if message.startswith("Webuka transfer capacity reached"):
        return CapacityError(
            message,
            hint="Wait for an active file transfer to finish or adjust max_concurrent_transfers.",
        )

    if "HTTP error:" in message:
        match = re.search(r"HTTP error:\s*(\d{3})", message)
        status_code = int(match.group(1)) if match else None
        retry_after_match = re.search(
            r"Retry-After-Seconds:\s*(\d+(?:\.\d+)?)", message
        )
        metadata = {"status_code": status_code}
        if retry_after_match:
            metadata["retry_after"] = float(retry_after_match.group(1))
        is_upload = "upload" in lowered
        is_download = "download" in lowered
        if is_upload or is_download:
            retryable = (
                is_download and status_code in (408, 425, 429)
                or is_download and status_code is not None and 500 <= status_code <= 599
            )
            if status_code == 401:
                hint = "Check that the transfer URL or authorization credentials are valid."
            elif status_code == 403:
                hint = "Check access permissions for the remote file or endpoint."
            elif status_code == 404:
                hint = "Check that the remote file or upload endpoint exists."
            elif status_code == 413:
                hint = "The remote service rejected the transfer size; check its upload/download limits."
            elif retryable:
                hint = "A download is read-only and may be retried with bounded backoff; uploads are never retried automatically."
            else:
                hint = "Check the remote transfer endpoint and its response; Webuka will not automatically repeat an upload."
            return TransferHTTPError(
                message, **metadata, retryable=retryable, hint=hint,
            )
        if status_code in (401,):
            return AuthenticationError(
                message, **metadata,
                hint="Check that the bot token is valid and has not been revoked.",
            )
        if status_code in (403,):
            return PermissionDeniedError(
                message, **metadata,
                hint="Check the bot's permissions and access to the target chat.",
            )
        # A transient HTTP status does not prove that repeating an arbitrary
        # API operation is safe: the server may have applied its side effect.
        # The Rust layer retries only its explicit read-only method allowlist.
        if status_code in (408, 425):
            return RequestTimeoutError(
                message, **metadata, retryable=False,
                hint="The server did not complete the request in time; the operation outcome may be unknown.",
            )
        if status_code == 429:
            return RateLimitError(
                message, **metadata, retryable=False,
                hint="The service rate limit was reached; respect Retry-After and repeat only when the operation is safe.",
            )
        if status_code is not None and 500 <= status_code <= 599:
            return ServerError(
                message, **metadata, retryable=False,
                hint="The remote service failed; the operation outcome may be unknown, so repeat only when it is safe.",
            )
        if status_code is not None and 400 <= status_code <= 499:
            return ClientHTTPError(
                message, **metadata,
                hint="Check the endpoint, request parameters, and API contract.",
            )
        return HTTPError(
            message, **metadata,
            hint="Check the endpoint and remote service status.",
        )

    if message.startswith("Rubika API error"):
        api_code = re.search(r"Rubika API error \(([^)]+)\)", message)
        code = api_code.group(1).upper() if api_code else ""
        return APIError(
            message,
            retryable=False,
            hint="Check the API status and bot permissions; repeat the operation only when its semantics make retries safe.",
        )

    if "progress callback failed" in lowered:
        return CallbackError(
            message,
            hint="Check the progress callback; it must complete successfully and must not block the event loop.",
        )

    is_upload = "upload" in lowered
    is_download = "download" in lowered
    is_transfer = is_upload or is_download
    if is_transfer and ("timeout" in lowered or "timed out" in lowered):
        # A timed-out upload may already have reached the server; never label it
        # safe to repeat automatically. Read-only downloads can be retried.
        return TransferTimeoutError(
            message, retryable=is_download and not is_upload,
            hint=(
                "The download exceeded its deadline and may be retried with bounded backoff."
                if is_download and not is_upload
                else "The upload outcome may be unknown; verify the remote result before attempting it again."
                if is_upload
                else "The transfer exceeded its deadline. Check network stability and timeout settings."
            ),
        )

    if any(term in lowered for term in (
        "could not open upload file", "could not inspect upload file",
        "could not inspect upload file signature", "could not rewind upload file", "could not create download directory",
        "could not inspect download destination", "could not create temporary download file",
        "could not write download file", "could not flush download file",
        "could not sync download file", "could not publish download file",
        "could not finalize download without replacing an existing file",
    )):
        return LocalFileError(
            message,
            hint="Check that the path exists and the process has permission and sufficient disk space.",
        )

    if is_transfer and ("transport error" in lowered or "response stream failed" in lowered):
        return NetworkConnectionError(
            message,
            retryable=is_download and not is_upload,
            hint=(
                "The download connection failed; a bounded retry is safe because downloads are read-only."
                if is_download and not is_upload
                else "The upload outcome may be unknown; verify the remote result before attempting it again."
                if is_upload
                else "Check connectivity before retrying the transfer."
            ),
        )

    if "timeout" in lowered or "timed out" in lowered:
        return NetworkTimeoutError(
            message, retryable=False,
            hint="The request outcome may be unknown; repeat only when the operation is known to be safe.",
        )

    if any(term in lowered for term in (
        "certificate verify failed", "invalid certificate", "certificate has expired",
        "tls handshake", "tls error", "ssl error",
    )):
        return NetworkTLSError(
            message,
            hint="Check the server certificate, system clock, trusted CA bundle and TLS configuration.",
        )

    if any(term in lowered for term in (
        "dns error", "failed to lookup address", "name or service not known",
        "temporary failure in name resolution", "no such host",
    )):
        return NetworkDNSError(
            message,
            hint="Check the hostname, DNS resolver and network configuration before retrying.",
        )

    if "transport error" in lowered or "response stream failed" in lowered:
        return NetworkConnectionError(
            message, retryable=False,
            hint="Check connectivity, firewall and proxy settings; repeat only when the operation is known to be safe.",
        )

    if "response exceeded configured limit" in lowered:
        return ResponseLimitError(
            message, hint="Raise max_response_bytes only when the larger response is expected."
        )
    if "configured maximum" in lowered or "configured limit of" in lowered:
        return TransferLimitError(
            message, hint="Increase max_upload_bytes or pass a smaller file when appropriate."
        )
    if "invalid json" in lowered or "could not convert api response" in lowered:
        return ProtocolError(
            message, hint="The response did not match the expected JSON protocol."
        )
    if "upload" in lowered or "download" in lowered:
        return TransferError(
            message, hint="Check the file path, permissions, upload URL and network connection."
        )
    return WebukaError(message)
