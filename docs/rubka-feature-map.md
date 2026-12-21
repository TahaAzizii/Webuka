# Rubka feature migration map

Reference scope: public Rubka 8.1.14 package documentation and its published feature inventory. Documentation metadata can lag the package release; verify each protocol detail against the current Rubika Bot API before declaring compatibility.

Webuka is an independent implementation. Do not copy Rubka source code, implementation details, or proprietary assets. Reproduce documented public behavior with original code.

This file is a roadmap; the detailed branch status is maintained in [compatibility-matrix.md](compatibility-matrix.md).

## Current architecture

- Rust: every Bot API HTTP operation through the native client, connection pooling, bounded request admission, rate limiting, JSON serialization, streaming transfers, bounded update queue, atomic batch admission/drain, per-chat grouping, and built-in handler metadata matching.
- Python: public API syntax, decorators, user callback functions, message models, arbitrary user-defined predicates, middleware execution, conversations, plugins, state adapters and Sync facade.
- API extensibility: `bot.api.some_future_method(...)` maps snake_case to the Bot API method; `bot.api.call("methodName", ...)` is the explicit escape hatch. Both execute the actual HTTP request through Rust.
- Dispatch: Rust performs built-in route/command/callback/event selection and per-chat grouping; Python invokes user callbacks and arbitrary Python predicates. Handler concurrency remains bounded, FIFO within each chat, parallel across different chats.
- State: bounded in-memory and SQLite adapters; polling offset persistence can use the configured backend.
- Compatibility: typed errors, request/response bounds and explicit non-idempotent retry policy.

## 1. Developer experience and runtime

- [x] Async `Webot` and Sync `Bot`
- [x] Decorator-based message, callback, typed universal-update, legacy event and lifecycle handlers, including prefix-filtered inline queries
- [x] Runtime state, uptime and statistics
- [x] Nested Router, middleware and explicit plugin lifecycle
- [x] Rubka-compatible `@bot.middleware()` decorator syntax, with Webuka's ordered before/after/error phases
- [x] Async and Sync delayed message scheduling
- [x] One reusable background event loop for blocking Sync API/state calls
- [ ] Complete Sync conversation API and lifecycle resource close

## 2. Updates and delivery

- [~] Polling: native bounded queue, atomic batch admission, Rust per-chat grouping and built-in handler metadata matching; network polling loop/retry/offset orchestration remains Python
- [x] Optional state-backed offset save/load
- [~] ASGI webhook receiver with secret validation, body limit, bounded concurrency and deduplication; `updateBotEndpoints` now accepts all five registered endpoint types, including `ReceiveQuery`, with HTTPS URL validation
- [ ] Move polling loop, retry/backoff, reconnect and offset cursor policy into Rust
- [ ] Durable delivery semantics with explicit acknowledgement/replay guarantees
- [~] Added typed immutable models for file, sticker, poll/status, location/live-location, contact, forwarded-from and aux-data payloads, plus a typed Update envelope for messages, inline queries and pass-through unknown events; event-specific schemas remain
- [x] Automatic context extraction for `NewMessage`, `UpdatedMessage`, `ReceiveQuery` and generic event types; `on_typed_update` exposes common and event-specific fields while legacy `on_update` / `on_event` handlers retain raw-dictionary behavior

## 3. Message model and responses

- [x] Message context, reply/edit/delete, copy/forward and command arguments
- [x] `Message.session` and `InlineMessage.session` share bounded per-chat state with configurable LRU capacity and inactivity TTL
- [x] Opt-in bounded message history with `save_message`, `get_message` and `start_save_message`; persistence follows the configured state backend
- [x] Poll, location, contact and media reply helpers
- [x] Sticker send/reply helper
- [~] Message file metadata, MIME/type-based media categories, formatting metadata, text/link/update predicates and local sender profile fields added; remote author lookup and membership/admin/owner contracts still need verification
- [~] InlineMessage now also exposes reply/forward/command/chat-type, edit/time, contact/sticker/media classification, sender-profile and async author lookup metadata; malformed optional fields are normalized safely; complete schema and live API contract verification remain
- [~] `Markdown` and `HTML` formatting namespaces with escaped text, safe HTTP(S) links, and delimiter-safe code fences; exact parser behavior still needs live API validation

## 4. Keyboards and callbacks

- [x] ChatKeypad and InlineBuilder row-based APIs, including Rubka on_time_keyboard output, inherited inline button helpers on ChatKeypadBuilder, correct legacy button enum values and URL-link payload; Webuka retains one_time_keyboard as an input alias
- [x] Generic custom-button escape hatch
- [~] Named builders generate structured payloads for documented inline button families; location image URL and simple-keyboard payload compatibility are covered by unit tests; live API integration tests remain
- [ ] Validate every button payload against live API schemas
- [ ] Dedicated remove/disable keypad helpers and callback integration tests

## 5. Media and files

- [x] Upload URL negotiation, Rust multipart streaming and file ID extraction
- [x] File metadata lookup, streaming download and size boundaries
- [x] Image, video, document, file, music, voice, GIF and sticker helpers
- [~] Reuse existing file IDs and Rubka-compatible `re_send` / `resend_media` helpers added; bot avatar retrieval/download and GIF `.gif` filename compatibility added; no separate mini-GIF method exists in the inspected Rubka API
- [~] Rust-enforced size limits, native filename fallback and content-signature MIME sniffing for common media/document/archive types; dedicated bounded transfer admission is configurable; upload/download progress callbacks are available in Rust with synchronous Python callbacks; queued scheduling remains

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
- [~] Membership, admin and creator checks; endpoint response variants still need broader live contract verification
- [~] Member moderation and permission operation wrappers; server permission behavior remains to verify
- [~] Chat metadata, pinning and invite-link wrappers; API contract tests remain
- [~] Group/channel creation and leave-chat wrappers; permission tests remain

## 8. Operations and performance

- [x] Bounded bulk send/edit/delete
- [x] Async delayed send/edit/delete
- [x] Cancellable Sync scheduled-send handle with result and exception retrieval
- [x] Request concurrency and rate controls in Rust
- [x] Retry classification for read-only polling only; [ ] idempotency keys and safe retries for side-effecting calls
- [ ] Structured logging, redaction, metrics and tracing
- [ ] Reproducible benchmarks and performance regression gates
- [~] Rust-native bounded update ingress, batch grouping and built-in handler metadata matcher; user callbacks and arbitrary predicates intentionally remain Python
- [~] Wheel builds target Linux x86_64/ARM64, Windows x86_64, and macOS Intel/Apple Silicon for CPython 3.10–3.15; the full cross-platform test matrix and other architectures remain incomplete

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
