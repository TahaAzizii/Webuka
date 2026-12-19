"""Bounded in-memory and persistent SQLite state stores."""
from __future__ import annotations

import asyncio
import json
import math
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any

from .errors import WebukaError
from .validation import finite_number


class StateCapacityError(WebukaError):
    """The in-memory state store reached its configured entry limit."""


def _validate_key(key: str, namespace: str) -> tuple[str, str]:
    if not isinstance(key, str) or not key:
        raise ValueError("state key must be a non-empty string")
    if not isinstance(namespace, str) or not namespace:
        raise ValueError("state namespace must be a non-empty string")
    return namespace, key


def _validate_ttl(ttl: float | None) -> float | None:
    if ttl is None:
        return None
    normalized = finite_number(ttl, "ttl")
    if normalized <= 0:
        raise ValueError("ttl must be a finite number greater than zero")
    return normalized


def _encode(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"state value must be JSON serializable: {exc}") from exc


class MemoryStateStore:
    """Fast async state storage with TTL and a hard entry cap."""

    __slots__ = ("max_entries", "_data", "_lock")

    def __init__(self, *, max_entries: int = 10000) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError("max_entries must be a positive integer")
        self.max_entries = max_entries
        self._data: dict[tuple[str, str], tuple[float | None, str]] = {}
        self._lock = threading.RLock()

    def _purge_expired(self, now: float) -> None:
        expired = [
            key for key, (expires_at, _) in self._data.items()
            if expires_at is not None and expires_at <= now
        ]
        for key in expired:
            self._data.pop(key, None)

    async def get(self, key: str, *, namespace: str = "default", default: Any = None) -> Any:
        identity = _validate_key(key, namespace)
        with self._lock:
            item = self._data.get(identity)
            if item is None:
                return default
            expires_at, payload = item
            if expires_at is not None and expires_at <= time.monotonic():
                self._data.pop(identity, None)
                return default
            return json.loads(payload)

    async def set(self, key: str, value: Any, *, namespace: str = "default", ttl: float | None = None) -> None:
        identity = _validate_key(key, namespace)
        payload = _encode(value)
        ttl = _validate_ttl(ttl)
        expires_at = None if ttl is None else time.monotonic() + ttl
        if expires_at is not None and not math.isfinite(expires_at):
            raise ValueError("ttl is too large to represent an expiration time")
        with self._lock:
            self._purge_expired(time.monotonic())
            if identity not in self._data and len(self._data) >= self.max_entries:
                raise StateCapacityError(
                    f"Memory state capacity reached ({self.max_entries} entries)"
                )
            self._data[identity] = (expires_at, payload)

    async def delete(self, key: str, *, namespace: str = "default") -> bool:
        identity = _validate_key(key, namespace)
        with self._lock:
            return self._data.pop(identity, None) is not None

    async def clear(self, *, namespace: str | None = None) -> int:
        if namespace is not None and (not isinstance(namespace, str) or not namespace):
            raise ValueError("state namespace must be a non-empty string")
        with self._lock:
            if namespace is None:
                count = len(self._data)
                self._data.clear()
                return count
            keys = [identity for identity in self._data if identity[0] == namespace]
            for identity in keys:
                self._data.pop(identity, None)
            return len(keys)

    async def ttl(self, key: str, *, namespace: str = "default") -> float | None:
        identity = _validate_key(key, namespace)
        with self._lock:
            item = self._data.get(identity)
            if item is None:
                return None
            expires_at, _ = item
            if expires_at is None:
                return None
            remaining = expires_at - time.monotonic()
            if remaining <= 0:
                self._data.pop(identity, None)
                return None
            return remaining


class SQLiteStateStore:
    """Persistent JSON state storage using only Python's standard library."""

    __slots__ = ("path", "timeout")

    def __init__(self, path: str, *, timeout: float = 5.0) -> None:
        if not isinstance(path, str) or not path:
            raise ValueError("SQLite state path must be a non-empty string")
        timeout = finite_number(timeout, "SQLite timeout")
        if timeout <= 0 or timeout > 3600:
            raise ValueError("SQLite timeout must be finite and between zero and one hour")
        if path == ":memory:":
            raise ValueError("use MemoryStateStore for in-memory state; SQLite requires a persistent file path")
        self.path = path
        self.timeout = timeout
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=self.timeout)
        connection.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self):
        connection = self._connect()
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS webuka_state ("
                "namespace TEXT NOT NULL, state_key TEXT NOT NULL, "
                "value_json TEXT NOT NULL, expires_at REAL NULL, "
                "PRIMARY KEY(namespace, state_key))"
            )
            connection.commit()
        finally:
            connection.close()

    async def get(self, key: str, *, namespace: str = "default", default: Any = None) -> Any:
        namespace, key = _validate_key(key, namespace)
        def operation():
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT value_json, expires_at FROM webuka_state "
                    "WHERE namespace=? AND state_key=?",
                    (namespace, key),
                ).fetchone()
                if row is None:
                    return default
                payload, expires_at = row
                if expires_at is not None and expires_at <= time.time():
                    connection.execute(
                        "DELETE FROM webuka_state WHERE namespace=? AND state_key=?",
                        (namespace, key),
                    )
                    return default
                return json.loads(payload)
        return await asyncio.to_thread(operation)

    async def set(self, key: str, value: Any, *, namespace: str = "default", ttl: float | None = None) -> None:
        namespace, key = _validate_key(key, namespace)
        payload = _encode(value)
        ttl = _validate_ttl(ttl)
        expires_at = None if ttl is None else time.time() + ttl
        if expires_at is not None and not math.isfinite(expires_at):
            raise ValueError("ttl is too large to represent an expiration time")
        def operation():
            with self._connection() as connection:
                connection.execute(
                    "INSERT INTO webuka_state(namespace,state_key,value_json,expires_at) "
                    "VALUES(?,?,?,?) ON CONFLICT(namespace,state_key) DO UPDATE SET "
                    "value_json=excluded.value_json, expires_at=excluded.expires_at",
                    (namespace, key, payload, expires_at),
                )
        await asyncio.to_thread(operation)

    async def delete(self, key: str, *, namespace: str = "default") -> bool:
        namespace, key = _validate_key(key, namespace)
        def operation():
            with self._connection() as connection:
                cursor = connection.execute(
                    "DELETE FROM webuka_state WHERE namespace=? AND state_key=?",
                    (namespace, key),
                )
                return cursor.rowcount > 0
        return await asyncio.to_thread(operation)

    async def clear(self, *, namespace: str | None = None) -> int:
        if namespace is not None and (not isinstance(namespace, str) or not namespace):
            raise ValueError("state namespace must be a non-empty string")
        def operation():
            with self._connection() as connection:
                if namespace is None:
                    cursor = connection.execute("DELETE FROM webuka_state")
                else:
                    cursor = connection.execute(
                        "DELETE FROM webuka_state WHERE namespace=?", (namespace,)
                    )
                return cursor.rowcount
        return await asyncio.to_thread(operation)

    async def ttl(self, key: str, *, namespace: str = "default") -> float | None:
        namespace, key = _validate_key(key, namespace)
        def operation():
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT expires_at FROM webuka_state WHERE namespace=? AND state_key=?",
                    (namespace, key),
                ).fetchone()
                if row is None or row[0] is None:
                    return None
                remaining = row[0] - time.time()
                if remaining <= 0:
                    connection.execute(
                        "DELETE FROM webuka_state WHERE namespace=? AND state_key=?",
                        (namespace, key),
                    )
                    return None
                return remaining
        return await asyncio.to_thread(operation)
