# Rubka feature migration map

Reference scope: public Rubka 8.1.14 package documentation and its published feature inventory. Documentation metadata can lag the package release; verify each protocol detail against the current Rubika Bot API before declaring compatibility.

Webuka is an independent implementation. Do not copy Rubka source code, implementation details, or proprietary assets. Reproduce documented public behavior with original code.

This file is a roadmap; the detailed branch status is maintained in [compatibility-matrix.md](compatibility-matrix.md).

## Current architecture

- Rust: HTTP transport, connection pooling, bounded request admission, rate limiting, serialization, streaming uploads/downloads.
- Python: ergonomic API, decorators, message models, filters, routers, middleware, conversations, plugins, state adapters and Sync facade.
- API extensibility: `bot.api.some_future_method(...)` maps snake_case to the Bot API method; `bot.api.call("methodName", ...)` is the explicit escape hatch.
- Dispatch: bounded handler concurrency, FIFO within each chat, parallel execution across different chats.
- State: bounded in-memory and SQLite adapters; polling offset persistence can use the configured backend.
- Compatibility: typed errors, request/response bounds and explicit non-idempotent retry policy.

## 1. Developer experience and runtime

- [x] Async `Webot` and Sync `Bot`
- [x] Decorator-based message, callback, event and lifecycle handlers
- [x] Runtime state, uptime and statistics
- [x] Nested Router, middleware and explicit plugin lifecycle
- [x] Async and Sync delayed message scheduling
- [x] One reusable background event loop for blocking Sync API/state calls
- [ ] Complete Sync conversation API and lifecycle resource close

## 2. Updates and delivery

- [x] Polling, bounded dispatch and per-chat FIFO
- [x] Optional state-backed offset save/load
- [~] ASGI webhook receiver with secret validation, body limit, bounded concurrency and deduplication
- [ ] Retry/backoff, reconnect and complete webhook lifecycle
- [ ] Durable exactly-once/at-least-once delivery semantics
- [ ] Complete typed Update model coverage

## 3. Message model and responses

- [x] Message context, reply/edit/delete, copy/forward and command arguments
- [x] Poll, location, contact and media reply helpers
- [x] Sticker send/reply helper
- [~] Message author info/name/username and membership/admin/owner checks; full media metadata and all update predicates remain
- [ ] Complete InlineMessage response surface
- [ ] Markdown/HTML formatting helpers with safe escaping

## 4. Keyboards and callbacks

- [x] ChatKeypad and InlineBuilder row-based APIs, including send-button join/URL helpers
- [x] Generic custom-button escape hatch
- [~] Named builders generate structured payloads for documented inline button families; live API integration tests remain
- [ ] Validate every button payload against live API schemas
- [ ] Dedicated remove/disable keypad helpers and callback integration tests

## 5. Media and files

- [x] Upload URL negotiation, Rust multipart streaming and file ID extraction
- [x] File metadata lookup, streaming download and size boundaries
- [x] Image, video, document, file, music, voice, GIF and sticker helpers
- [ ] Mini-GIF, resend and bot-avatar helpers
- [ ] Transfer progress, richer MIME validation and bounded parallel transfer scheduling

## 6. Conversations and state

- [x] Ask, wait-for-message, choice, confirmation and callback waits
- [x] Bounded pending conversation capacity
- [x] Memory and SQLite state adapters with TTL
- [x] Optional polling-offset persistence through the state interface
- [ ] Redis/multi-process state adapter
- [ ] Complete Sync conversation context manager and restart semantics

## 7. Group, channel and membership tools

- [~] Generic API proxy for methods not yet wrapped
- [x] Ban/unban member convenience methods
- [~] Typed chat/member/admin information wrappers; API response schemas need integration tests
- [ ] Membership, admin and creator checks
- [~] Member moderation and permission operation wrappers; server permission behavior remains to verify
- [~] Chat metadata, pinning and invite-link wrappers; API contract tests remain
- [~] Group/channel creation and leave-chat wrappers; permission tests remain

## 8. Operations and performance

- [x] Bounded bulk send/edit/delete
- [x] Async delayed send/edit/delete
- [x] Cancellable Sync scheduled-send handle with result and exception retrieval
- [x] Request concurrency and rate controls in Rust
- [ ] Retry classification and idempotency-aware policy
- [ ] Structured logging, redaction, metrics and tracing
- [ ] Reproducible benchmarks and performance regression gates
- [ ] Rust-native bounded update dispatcher
- [ ] Complete wheel build/test matrix for supported OS and architectures

## Compatibility gates

A feature is not complete merely because a method with the expected name exists. It must have:
1. Verified request and response schema against the current Bot API.
2. Tests for valid input, invalid input, API errors, transport errors and cancellation.
3. Documentation and a runnable example.
4. Defined concurrency, memory and retry behavior.
5. A compatibility note when the underlying API cannot support the behavior.

## Execution order

1. Debug and stabilize the current Python/Rust boundary and CI.
2. Complete protocol-level tests for current message, keyboard and media APIs.
3. Add typed group/channel/member helpers and membership checks.
4. Add retry/backoff only for operations proven safe to retry.
5. Complete offset durability, webhook lifecycle and reconnect semantics.
6. Optimize Sync runtime and add performance benchmarks.
7. Validate all target wheels before considering a public package release.
