# Webuka Architecture

## Product goal

Webuka is an independently implemented, Rust-first Python SDK for the Rubika Bot API. The goal is a compact, predictable core with an ergonomic Python surface: sync and async use, clear decorators, expressive builders, and an API extension path that does not require editing the transport layer.

## Runtime layers

1. **Python API** — `Webot` (async), `Bot` (blocking facade), message contexts, filters, decorators, routers, middleware, conversations, keyboards, plugins and state adapters.
2. **PyO3 boundary** — small typed calls. Avoid repeated conversion of large payloads and avoid holding the GIL during I/O or CPU-heavy work.
3. **Rust core** — shared HTTP client and connection pool, Tokio-backed transport, bounded request admission, rate gate, JSON conversion, response limits and streamed media transfers.
3.5. **Native dispatch primitives** — Rust owns the bounded update queue, per-chat grouping, handler matching, retry/offset/scheduler state and middleware/conversation indexes; Python orchestrates async callbacks and user-defined predicates.
4. **Rubika adapter** — API v3 method names, JSON request/response envelope, convenience wrappers and a dynamic API proxy for methods added later.

## Current execution model

- Async users run `Webot` on their own asyncio event loop.
- Sync users run `Bot`; it lazily starts one dedicated background event loop and reuses it for every blocking API/state call. The loop can be closed explicitly or through the `Bot` context manager.
- Sync handlers execute outside the event-loop thread, so a handler can make blocking calls without blocking polling or other chats.
- Polling dispatch is bounded. Updates for the same chat are processed FIFO (including edited-message payloads); unrelated chats can execute concurrently.
- `getUpdates` retries transient transport failures, HTTP 408/425/429/5xx responses, and API errors explicitly classified as retryable, using capped exponential backoff. Permanent HTTP/API errors fail fast. Side-effecting API calls are never automatically retried.
- `Webot.stop()` is a non-blocking stop request. `Webot.close()` requests the same shutdown and awaits the active polling task, including lease release, background-task cleanup and shutdown hooks. If called from inside that polling task (for example, a startup or handler callback), `close()` avoids self-await and behaves as a stop request. A fully stopped `Webot` instance can be started again; `close()` does not permanently dispose the reusable Rust HTTP client.
- The polling cursor is committed only after the complete update batch has been dispatched successfully. With durable offset persistence this gives at-least-once processing across crashes, not exactly-once: a crash after a handler completes but before its cursor is committed can cause that update to be delivered again. Handlers that perform external side effects should therefore be idempotent. For provider updates with a stable `update_id`, Webuka records successful deliveries for 24 hours in a bounded local cache and, when SQLite is configured, in durable state. It deliberately does not hash payloads to deduplicate events lacking an ID. Cross-process deduplication requires the optional SQLite polling lease to ensure a single cursor owner. SQLite marker read/write failures are fail-closed: they propagate, do not create an in-memory success marker, and prevent the polling batch cursor from being committed. If a handler already performed an external side effect before marker persistence failed, that handler may run again on redelivery; make such handlers idempotent.
- Optional offset persistence uses the configured state backend. Use SQLite or another durable backend when offsets must survive process restarts.
- Webhook support is an ASGI application with secret-header validation, body-size bounds, bounded concurrency and duplicate suppression.

## Extending the API

New Bot API methods should not require changes to Rust or a handwritten Python wrapper. Use:

```python
# Async
await bot.api.get_chat_members(chat_id="CHAT_ID")

# Sync
bot.api.get_chat_members(chat_id="CHAT_ID")

# Explicit API method name
await bot.api.call("getChatMembers", chat_id="CHAT_ID")
```

Add a named convenience method only when it improves common ergonomics, normalizes parameters, validates a stable contract or returns a more useful typed result. Keep it thin and test the exact request mapping. Do not duplicate transport code.

## Non-negotiable engineering rules

- No unbounded task spawning or unbounded in-memory queues.
- Acquire request capacity before allocating an awaitable; reject overload explicitly instead of silently queuing unlimited work.
- Reuse HTTP connections; never create a client per request.
- Do not hold the Python GIL during network I/O.
- Bound response-body memory and stream media chunks.
- Stream media uploads/downloads; never read large files fully into RAM by default.
- Keep request timeout, max in-flight requests, optional request rate and response-size limits configurable.
- Preserve per-chat update order while allowing independent chats to run concurrently.
- Do not automatically retry side-effecting calls such as message sends unless an idempotency mechanism is available.
- Never log bot tokens or token-bearing request URLs.
- Keep optional features optional; the minimal installation must stay small.
- Do not promise performance numbers before repeatable benchmarks.
- Every public feature needs tests, docs, examples and a resource/complexity note.

## Intended workspace

- `crates/webuka-core`: native extension and shared runtime.
- `python/webuka`: public Python API and typing.
- `tests/`: Python API and local mock-server integration tests.
- `crates/webuka-core/tests/`: Rust unit/integration tests.
- `docs/`: API compatibility matrix, architecture and guides.
- `examples/`: minimal, polling, webhook, media, keyboard and group examples.

## Compatibility strategy

Compatibility means preserving documented public behavior and recognizable ergonomics, not copying Rubka source code. Webuka is implemented independently from public API documentation and observed request/response contracts, with its own code, tests, documentation and Webuka Proprietary License 1.0.

A feature is not complete merely because a method with the expected name exists. It needs verified request/response schemas, valid/invalid input tests, API and transport error tests, cancellation behavior, documentation and an example. Where the underlying Bot API cannot support a feature, document the limitation.

## Performance strategy

Rust currently owns HTTP transport, connection pooling, request admission, rate limiting, serialization, streaming transfers, bounded update storage/grouping, handler metadata matching, middleware ordering and conversation indexing/deadlines. Python currently owns public decorators, callback execution, user-defined predicates, plugins, storage adapters and polling orchestration.

Future native dispatch, media scheduling, tracing and multi-bot isolation should be introduced only when profiling identifies a bottleneck and benchmarks justify the added complexity.

Benchmarks must report throughput, p50/p95/p99 latency, resident memory, idle memory, queue depth, rejected overload count and CPU under documented workloads. Compare equivalent features and payload sizes against the reference library and a no-op baseline.
