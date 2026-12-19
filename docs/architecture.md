# Webuka Architecture

## Product goal

Webuka is an independently implemented, Rust-first Python SDK for the Rubika Bot API. It preserves the approachable developer experience of Rubka while replacing the internal implementation with a native, resource-conscious architecture.

The public Python package is a thin ergonomic layer. Rust owns transport, serialization, bounded work queues, update ingestion, scheduling primitives, and high-volume dispatch infrastructure. Python owns user-authored handlers and extension points.

## Runtime layers

1. Python API — Robot/Bot, Message, Update, Context, decorators, filters, routers, middleware, keyboards and ergonomic helpers.
2. PyO3 boundary — small, typed calls; avoid repeated conversion of large payloads and avoid holding the GIL during network or CPU work.
3. Rust core — reusable Tokio runtime, pooled HTTP client, serde-based models, bounded channels, cancellation, backpressure, retries and metrics.
4. Rubika adapter — API v3 method names, payload schemas, response envelopes, upload handshake, polling and webhook delivery.

## Non-negotiable engineering rules

- No unbounded task spawning or unbounded in-memory queues.
- Apply backpressure and expose queue limits.
- Reuse HTTP connections; never create a client per request.
- Do not hold the Python GIL during I/O.
- Avoid copying message bodies unnecessarily; use shared byte buffers where practical.
- Make retries explicit, bounded, and safe for idempotency.
- Never log bot tokens or full token-bearing request URLs.
- Keep optional features optional; the minimal installation must stay small.
- Do not promise performance numbers before repeatable benchmarks.
- Every public feature needs tests, docs, and a resource/complexity note.

## Intended workspace

- crates/webuka-core: native extension and shared runtime.
- python/webuka: public Python API and typing.
- tests/: Python API and integration tests.
- crates/webuka-core/tests/: Rust unit/integration tests.
- docs/: API compatibility matrix, architecture and guides.
- examples/: minimal, polling, webhook, media, keyboard and group examples.

## Compatibility strategy

Compatibility means preserving documented behavior and recognizable ergonomics, not copying Rubka source code. The reference project currently declares a Rubka Exclusive License in its package metadata. Webuka will be implemented independently from public API documentation and observed request/response contracts, with its own code, tests, documentation and MIT license.

## Performance strategy

Use a single shared Tokio runtime and pooled HTTP client. Concurrency is bounded at each stage: update intake, dispatch, handler execution, uploads and scheduled work. Defaults must be conservative for small shared hosting, with configurable limits and predictable memory use. Benchmarks must report throughput, p50/p95/p99 latency, resident memory, idle memory, queue depth and CPU under documented workloads.
