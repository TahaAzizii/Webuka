# Webuka Architecture

## Product goal

Webuka is an independently implemented, Rust-first Python SDK for the Rubika Bot API. It preserves an approachable developer experience while using a native, resource-conscious architecture.

The public Python package is a thin ergonomic layer. The current Rust core owns HTTP transport, JSON serialization, request admission, connection reuse and response-memory limits. The current Python runtime owns polling, message normalization and handler dispatch, with a bounded semaphore for concurrent update processing. Moving measured hot paths into Rust is a planned optimization, not a completed claim.

## Runtime layers

1. **Python API** — `Webot` (async), `Bot` (blocking facade), `Robot` (async compatibility alias), `Message`, decorators and filters. Router, middleware, keyboards and complete update models remain planned.
2. **PyO3 boundary** — small, typed calls; avoid repeated conversion of large payloads and avoid holding the GIL during network or CPU work.
3. **Rust core** — pooled HTTP client, Tokio-backed async transport, bounded request admission, response streaming/size checks and optional rate gate. Rust dispatcher channels, media pipelines and metrics remain planned.
4. **Rubika adapter** — API v3 method names, JSON request/response envelope and current convenience methods. Upload handshake, production webhook receiver and full API schema catalog remain planned.

## Non-negotiable engineering rules

- No unbounded task spawning or unbounded in-memory queues.
- Acquire request capacity before allocating an awaitable; reject overload explicitly instead of silently queuing unlimited work.
- Reuse HTTP connections; never create a client per request.
- Do not hold the Python GIL during I/O.
- Bound response-body memory and stream response chunks into a size-checked buffer.
- Stream media uploads/downloads; never read large files fully into RAM by default.
- Keep request timeout, max in-flight requests, optional request rate and response-size limits configurable.
- Do not automatically retry side-effecting calls such as message sends unless the API exposes an idempotency mechanism.
- Never log bot tokens or full token-bearing request URLs.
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

Compatibility means preserving documented behavior and recognizable ergonomics, not copying Rubka source code. The reference package currently declares a Rubka Exclusive License in its package metadata. Webuka will be implemented independently from public API documentation and observed request/response contracts, with its own code, tests, documentation and Webuka Proprietary License 1.0.

## Performance strategy

Use a shared Tokio runtime and pooled HTTP client. Currently, request admission is bounded in Rust and update-handler concurrency is bounded in Python. Future stages must add bounded media transfer, scheduler capacity and native dispatch only when those components are implemented and benchmarked. Defaults must be conservative for small shared hosting, with configurable limits and predictable memory use.

Benchmarks must report throughput, p50/p95/p99 latency, resident memory, idle memory, queue depth, rejected overload count and CPU under documented workloads. Compare equivalent features and payload sizes against the reference library and a no-op baseline.
