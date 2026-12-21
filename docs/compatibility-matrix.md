# Rubka → Webuka Compatibility Inventory

This inventory describes the current branch, not a release guarantee. Status:
- [x] Implemented in Webuka with focused local/unit tests.
- [~] Public surface exists, but protocol coverage, edge cases, or external API verification remain.
- [ ] Not implemented yet.

A method name alone is not proof of compatibility. Before marking a feature complete, verify the live Rubika Bot API request/response contract and failure behavior.

## Developer API and runtime

- [x] `Webot` Async client and `Bot` Sync facade
- [x] Familiar `@bot.on_message(...)` and message-type decorators
- [x] Callback decorators: `on_callback`, `on_callback_query`, `callback_query_handler`, and `callback_query` share one filtered dispatch path; inline-query prefix filters are also supported
- [~] InlineMessage reply API and context metadata now cover reply/forward/command/chat type, edit/time, contact/sticker/media classification, sender-profile and async author lookups; full ReceiveQuery schema and callback variants still need contract verification
- [x] Startup, shutdown, stop, readiness and runtime statistics
- [x] Sync scheduled-task handle with cancel/result/exception and one reusable background event loop
- [x] Sync conversation context manager, manager methods and shutdown cancellation
- [x] Nested Router inclusion, cycle rejection and error isolation
- [~] Router stop/propagation controls
- [x] Before/after/error middleware manager
- [x] Rubka-compatible `@bot.middleware()` decorator syntax, backed by Webuka's ordered before-middleware manager
- [x] Explicit plugin load/unload lifecycle
- [ ] Context/dependency injection and automatic trusted plugin discovery

## Updates, polling and webhook

- [x] `getMe`, `getUpdates` and bounded polling
- [x] Stop interrupts idle and in-flight polling; cancellation cleans up child tasks
- [x] Per-chat FIFO dispatch with parallelism across unrelated chats
- [x] Optional offset persistence through the configured state backend
- [~] Offset persistence is durable only when the supplied backend is durable (for example SQLite)
- [~] Framework-independent ASGI webhook receiver with secret header, body cap, bounded concurrency and duplicate suppression
- [~] `updateBotEndpoints` wrapper accepts all five Rubika endpoint types (`ReceiveUpdate`, `ReceiveInlineMessage`, `ReceiveQuery`, `GetSelectionItem`, `SearchSelectionItems`) with HTTPS URL validation; selection endpoint request/response processing and full webhook lifecycle remain unverified
- [x] Polling retry for transport failures, transient HTTP statuses (408, 425, 429, 5xx), and explicitly retryable API errors, with capped exponential backoff; permanent API errors propagate
- [~] Reconnect policy is polling-only; webhook delivery retry remains the ASGI server/platform responsibility
- [~] Durable 24-hour deduplication for successful polling deliveries with provider `update_id` when SQLite is configured; marker read/write failures fail closed and prevent cursor commit, at-least-once crash/side-effect window remains, events without stable IDs are not deduplicated, and multi-process safety requires the polling lease
- [~] Typed immutable message payload models and Update envelope added for messages, inline queries and pass-through unknown events; event-specific schemas remain
- [x] `on_typed_update` delivers a typed `Update` for every update family, including generic events, messages and inline queries; common fields and event-specific `event_data` keys are available as attributes. `on_update` and `on_event` retain their legacy raw-dictionary behavior

## Messages and interactions

- [x] `sendMessage`, reply, edit, delete and forward
- [x] Poll, quiz, location and contact convenience methods
- [x] Message reply helpers for media, polls, keyboards and stickers
- [~] Message author, membership/admin/creator checks, copy and forward helpers; response schema tests remain
- [~] `sendSticker`, `send_button_join`, `send_button_link`, `closePoll` and translation wrappers; external API contract still needs live verification
- [x] Basic Message/InlineMessage context and raw payload access
- [x] `Message.session` and `InlineMessage.session` share bounded per-chat state with configurable LRU capacity and inactivity TTL
- [x] Public `SyncInlineMessage` wrapper export with blocking `reply()` / `answer()` methods
- [~] Message file metadata, MIME/type-based media categories, formatting metadata, text/link/update predicates and local sender profile fields added; full author schema and remaining protocol variants still need verification
- [x] Handler removal, event registration/removal and event dispatch
- [~] `setCommands` wrapper; server-side behavior needs integration tests
- [~] `Markdown` and `HTML` helpers provide escaped text, safe HTTP(S) links and delimiter-safe code fences; API parser compatibility and metadata formatting remain to verify
- [~] Copy-message helper; InlineMessage response helpers have expanded parity, but live request/response contract checks remain

## Keyboards

- [x] ChatKeypad builder, row serialization and Rubka-compatible `create_simple_keyboard` helper
- [x] InlineBuilder simple buttons, generic custom-button escape hatch, legacy `create_link_button` payload helper
- [~] Named builders for documented inline button families with structured payloads and optional legacy location image URL; live API integration tests remain
- [ ] Contract tests for every button payload and interactive response
- [~] `editChatKeypad` and `editMessageKeypad` API methods
- [~] `remove_keypad` and `edit_inline_keypad` helpers; API-level removal behavior still needs integration testing

## Files and media

- [x] `requestSendFile` upload negotiation and file_id extraction
- [x] Rust multipart streaming upload and bounded streaming download
- [x] `get_upload_url`, `getFile`, download URL and local download helpers
- [x] Image, photo, video, document, file, music, voice and GIF convenience methods
- [~] Sticker send/reply convenience methods; live API contract test remains
- [~] File-ID reuse and Rubka-compatible `re_send` / `resend_media` helpers added; bot avatar retrieval/download and GIF `.gif` filename compatibility added; a separate mini-GIF API is not present in the inspected Rubka implementation
- [~] Rust-enforced upload/download size cap, filename MIME fallback and content-signature sniffing for common images/audio/video/documents/archives; broader MIME validation remains
- [~] Dedicated Rust transfer semaphore bounds concurrent uploads/downloads independently from the shared request-admission limit; transfer progress callbacks are available in Rust with synchronous Python callbacks; queued scheduling remains

## Chats, groups and channels

### Public Bot API boundary

The official Rubika Bot API documentation's [groups and channels guide](https://rubika.ir/botapi/group-channel) currently names these group/channel operations: `sendMessage`, `editMessageText`, `deleteMessage`, `sendFile`, `sendPoll`, `banChatMember`, and `unbanChatMember`. The [methods reference](https://rubika.ir/botapi/methods) documents the corresponding ban/unban request fields.

The `edit_message_text` method accepts Rubka-compatible positional `parse_mode` and `meta_data` arguments; omitted or empty metadata falls back to the configured parser.

Webuka exposes additional group/member helpers (for example member/admin listings, promote/restrict, pin/unpin, invite-link management, and group/channel creation) to preserve a broad compatibility surface. Those names are **not verified as public Bot API endpoints by the cited documentation**. Keep them classified as unverified/extension methods until a reliable protocol source or a live integration test confirms the exact endpoint, request fields, response schema, permissions, and error behavior. Do not infer official support from snake_case-to-camelCase conversion alone.


- [~] Generic dynamic API proxy can call future chat/member/admin methods without editing Webuka
- [x] Ban/unban member convenience methods
- [x] `get_name` and `get_username` derive values from `getChat`; `get_name` preserves Rubka's `null` fallback even on lookup errors, while `get_username` preserves the missing-key `None` fallback and propagates lookup errors
- [~] Typed convenience wrappers for chat info/type, member/admin lists and counts; API schema integration tests remain
- [~] Membership, admin and owner checks at bot and message-context level; permission response variations remain
- [x] Membership/admin/creator checks and multi-chat JoinResult
- [x] send_bulk_message preserves Rubka's {chat_id: result_or_None} result shape and per-recipient error isolation, while retaining bounded concurrency and recipient limits
- [~] Add/restrict/promote/demote and bulk ban/unban wrappers; permissions and response schemas need integration tests
- [~] Chat title/description/photo management wrappers; photo upload contract remains
- [~] Pin/unpin messages and invite-link export/revoke wrappers; server API behavior remains to verify
- [~] Create group/channel and leave-chat wrappers; server-side permission behavior remains to verify

## Keyboards and callbacks

- [x] Rubka-compatible chat keypad output uses `on_time_keyboard`; the former Webuka `one_time_keyboard` keyword remains accepted as an alias but is not emitted.
- [x] `ChatKeypadBuilder` inherits the inline button helper family, matching Rubka builder inheritance and method surface.
- [x] Legacy `button_link`, phone/location request button enum values, and positional `location_image_url` follow the inspected Rubka payload contract; nested URL buttons remain available through `button_url_link`.
- [~] Payloads still require live Bot API validation and callback integration tests.

## State, operations and extensibility

- [x] Bounded MemoryStateStore and SQLiteStateStore with TTL
- [x] Rubka-style `save_message`, `get_message` and `start_save_message` using the configured state backend; bounded retention and SQLite persistence
- [x] `Webot.get_extension(content_type)` MIME-to-file-extension helper
- [x] Rubka aliases `ban_member_chat` and `disable_inline_keyboard`
- [x] Extended `on_message_private` filters (chat/sender, media exclusions, text constraints); empty/malformed ID iterables are rejected
- [x] Extended `on_message_group` filters (chat/sender and media exclusions) with matching ID validation
- [x] Bulk send/edit/delete with bounded concurrency
- [x] Async scheduled send, delayed edit/delete and Sync scheduled task handle
- [x] Typed API/HTTP/transport/capacity/protocol/transfer errors with status-specific subclasses, structured `to_dict()` metadata, retryability hints and readable terminal formatting
- [~] Structured error taxonomy plus native bounded retries for allowlisted read-only API calls (connect/timeout, interrupted response streams and 408/425/429/5xx, capped exponential backoff, integer and HTTP-date Retry-After, configurable retry count/delays); upload/download retries, structured logging and trace context remain
- [x] Retry classification for idempotent `getUpdates` polling, including explicitly retryable API-level failures
- [ ] Idempotency keys and safe retries for side-effecting API calls
- [ ] Metrics/tracing hooks and performance benchmark suite
- [~] Rust-native bounded update queue, chat grouping and handler matching; Python still orchestrates callback execution
- [ ] Redis adapter and multi-process shared state
- [ ] Multi-bot runtime isolation
- [ ] Complete OS/architecture wheel matrix and release pipeline

## Performance and compatibility gates

- Native Rust owns HTTP transport, connection pooling, admission control, rate limiting, serialization and streaming transfers.
- Python owns ergonomic decorators, routing, middleware, conversations, plugins and user-facing models.
- Same-chat update order is preserved; unrelated chats remain concurrent.
- Do not retry non-idempotent sends blindly.
- Do not claim a speed advantage without reproducible benchmarks on identical workloads.
- Do not claim full Rubka parity until protocol tests, failure-path tests, docs and examples exist.


- Bulk edit/delete preserve Rubka's gather-style ordered result list and per-item exception values. Regression tests lock down ordering, exception isolation, invalid concurrency handling, and the configured concurrency ceiling; Webuka also validates batch inputs.


- Added `close()` as an async graceful-stop alias for Rubka compatibility. Webuka uses a Rust-owned transport whose resources follow native-client lifetime rather than an aiohttp session.
- Added the legacy `geteToken()` spelling as a direct `get_me()` compatibility method; unlike Rubka's print-and-swallow behavior, Webuka returns the API result and lets errors propagate.


### Sticker sending
- `send_sticker(chat_id, sticker_id, chat_keypad=None, disable_notification=False, inline_keypad=None, reply_to_message_id=None, chat_keypad_type=None)` preserves Rubka positional argument order and forwards the same optional payload fields.


### Media shortcut positional compatibility
- `send_photo`, `send_video`, `send_document`, `send_music`, and `send_voice` accept Rubka's positional keypad, reply, notification, parse-mode, and metadata options. Formatting is converted to API metadata before the file-send request.


### File, GIF, music and resend compatibility
- `send_file` and `re_send` match Rubka's positional file-upload contract; when both a path and file ID are supplied, the local path takes precedence.
- `send_gif` accepts all Rubka positional options and applies GIF filename rules.
- `send_music` preserves supported audio extensions and defaults to FLAC naming when no extension is available.
- `send_media` remains the lower-level explicit-source API and requires exactly one of `path` or `file_id`.
