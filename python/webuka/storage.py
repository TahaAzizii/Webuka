"""Bounded in-memory and persistent SQLite state stores."""
from __future__ import annotations

import asyncio
import json
import math
import sqlite3
import time
from contextlib import contextmanager
from typing import Any

from ._native import NativeMemoryStateStore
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
    """Rust-backed bounded in-memory JSON state storage with TTL."""

    __slots__ = ("max_entries", "_native")

    def __init__(self, *, max_entries: int = 10000) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError("max_entries must be a positive integer")
        self.max_entries = max_entries
        self._native = NativeMemoryStateStore(max_entries)

    async def get(self, key: str, *, namespace: str = "default", default: Any = None) -> Any:
        namespace, key = _validate_key(key, namespace)
        return self._native.get(namespace, key, default)

    async def set(self, key: str, value: Any, *, namespace: str = "default", ttl: float | None = None) -> None:
        namespace, key = _validate_key(key, namespace)
        payload = _encode(value)
        ttl = _validate_ttl(ttl)
        try:
            # Keep JSON normalization in Rust; avoid rebuilding a Python object
            # graph only to serialize it again at the PyO3 boundary.
            self._native.set_json(namespace, key, payload, ttl)
        except RuntimeError as exc:
            if str(exc).startswith("Memory state capacity reached"):
                raise StateCapacityError(str(exc)) from exc
            raise

    async def delete(self, key: str, *, namespace: str = "default") -> bool:
        namespace, key = _validate_key(key, namespace)
        return self._native.delete(namespace, key)

    async def clear(self, *, namespace: str | None = None) -> int:
        if namespace is not None and (not isinstance(namespace, str) or not namespace):
            raise ValueError("state namespace must be a non-empty string")
        return self._native.clear(namespace)


    async def ttl(self, key: str, *, namespace: str = "default") -> float | None:
        namespace, key = _validate_key(key, namespace)
        return self._native.ttl(namespace, key)

    def __len__(self) -> int:
        return len(self._native)

    @property
    def remaining_capacity(self) -> int:
        return self._native.remaining_capacity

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
                "CREATE TABLE IF NOT EXISTS webuka_polling_leases ("
                "namespace TEXT NOT NULL, lease_key TEXT NOT NULL, "
                "owner TEXT NOT NULL, expires_at REAL NOT NULL, "
                "fencing_token INTEGER NOT NULL, "
                "PRIMARY KEY(namespace, lease_key))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS webuka_state ("
                "namespace TEXT NOT NULL, state_key TEXT NOT NULL, "
                "value_json TEXT NOT NULL, expires_at REAL NULL, "
                "PRIMARY KEY(namespace, state_key))"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_webuka_state_expiry "
                "ON webuka_state(namespace, expires_at)"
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
                if namespace == "webuka.polling.dedup":
                    # Expire old delivery markers as new ones are written; the
                    # namespace/expiry index keeps this bounded cleanup selective.
                    connection.execute(
                        "DELETE FROM webuka_state WHERE namespace=? "
                        "AND expires_at IS NOT NULL AND expires_at<=?",
                        (namespace, time.time()),
                    )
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

    async def acquire_lease(
        self, key: str, owner: str, *, namespace: str = "default", ttl: float = 30.0
    ) -> int | None:
        """Atomically acquire an expiring lease and return its fencing token.

        Returns None when another unexpired owner holds the lease. Reacquiring
        with the same owner renews the lease without changing its fencing token.
        """
        namespace, key = _validate_key(key, namespace)
        if not isinstance(owner, str) or not owner:
            raise ValueError("lease owner must be a non-empty string")
        ttl = _validate_ttl(ttl)
        expires_at = time.time() + ttl
        if not math.isfinite(expires_at):
            raise ValueError("lease ttl is too large to represent an expiration time")

        def operation():
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT owner, expires_at, fencing_token FROM webuka_polling_leases "
                    "WHERE namespace=? AND lease_key=?",
                    (namespace, key),
                ).fetchone()
                now = time.time()
                if row is None:
                    token = 1
                    connection.execute(
                        "INSERT INTO webuka_polling_leases "
                        "(namespace,lease_key,owner,expires_at,fencing_token) "
                        "VALUES(?,?,?,?,?)",
                        (namespace, key, owner, now + ttl, token),
                    )
                    return token
                current_owner, current_expiry, token = row
                if current_expiry > now:
                    if current_owner != owner:
                        return None
                else:
                    token += 1
                connection.execute(
                    "UPDATE webuka_polling_leases SET owner=?, expires_at=?, fencing_token=? "
                    "WHERE namespace=? AND lease_key=?",
                    (owner, now + ttl, token, namespace, key),
                )
                return token

        return await asyncio.to_thread(operation)


    async def set_with_lease(
        self, key: str, value: Any, lease_key: str, owner: str,
        fencing_token: int, *, namespace: str = "default",
        lease_namespace: str = "default", ttl: float | None = None,
    ) -> bool:
        """Atomically persist state only while the supplied lease generation is current."""
        namespace, key = _validate_key(key, namespace)
        lease_namespace, lease_key = _validate_key(lease_key, lease_namespace)
        if not isinstance(owner, str) or not owner:
            raise ValueError("lease owner must be a non-empty string")
        if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token < 1:
            raise ValueError("fencing_token must be a positive integer")
        payload = _encode(value)
        ttl = _validate_ttl(ttl)
        expires_at = None if ttl is None else time.time() + ttl
        if expires_at is not None and not math.isfinite(expires_at):
            raise ValueError("ttl is too large to represent an expiration time")

        def operation():
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                now = time.time()
                lease = connection.execute(
                    "SELECT 1 FROM webuka_polling_leases WHERE namespace=? "
                    "AND lease_key=? AND owner=? AND fencing_token=? AND expires_at>?",
                    (lease_namespace, lease_key, owner, fencing_token, now),
                ).fetchone()
                if lease is None:
                    return False
                connection.execute(
                    "INSERT INTO webuka_state(namespace,state_key,value_json,expires_at) "
                    "VALUES(?,?,?,?) ON CONFLICT(namespace,state_key) DO UPDATE SET "
                    "value_json=excluded.value_json, expires_at=excluded.expires_at",
                    (namespace, key, payload, expires_at),
                )
                return True

        return await asyncio.to_thread(operation)

    async def renew_lease(
        self, key: str, owner: str, fencing_token: int, *,
        namespace: str = "default", ttl: float = 30.0,
    ) -> bool:
        """Renew a lease only while its owner and fencing token still match."""
        namespace, key = _validate_key(key, namespace)
        if not isinstance(owner, str) or not owner:
            raise ValueError("lease owner must be a non-empty string")
        if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token < 1:
            raise ValueError("fencing_token must be a positive integer")
        ttl = _validate_ttl(ttl)
        def operation():
            now = time.time()
            with self._connection() as connection:
                cursor = connection.execute(
                    "UPDATE webuka_polling_leases SET expires_at=? "
                    "WHERE namespace=? AND lease_key=? AND owner=? "
                    "AND fencing_token=? AND expires_at>?",
                    (now + ttl, namespace, key, owner, fencing_token, now),
                )
                return cursor.rowcount == 1
        return await asyncio.to_thread(operation)

    async def release_lease(
        self, key: str, owner: str, fencing_token: int, *,
        namespace: str = "default",
    ) -> bool:
        """Release only the lease generation identified by owner and token."""
        namespace, key = _validate_key(key, namespace)
        if not isinstance(owner, str) or not owner:
            raise ValueError("lease owner must be a non-empty string")
        if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token < 1:
            raise ValueError("fencing_token must be a positive integer")
        def operation():
            with self._connection() as connection:
                cursor = connection.execute(
                    "UPDATE webuka_polling_leases SET expires_at=0 "
                    "WHERE namespace=? AND lease_key=? AND owner=? AND fencing_token=?",
                    (namespace, key, owner, fencing_token),
                )
                return cursor.rowcount == 1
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
