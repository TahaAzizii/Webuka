# Rubka feature migration map

Reference scope: the public Rubka package documentation and PyPI release metadata visible during the Webuka planning pass (Rubka 8.1.14). This is a feature inventory, not a claim that Webuka already implements these features. Re-check the live reference before each compatibility milestone.

Webuka is an independent implementation. Do not copy Rubka source files, implementation details, or proprietary assets. Reproduce documented public behavior and API contracts with original code.

## 1. Developer experience and runtime

- [x] Robot construction and configuration
- [x] Familiar `@bot.on_message(...)` decorator
- [x] Sync and Async user-facing modes
- [x] Start, stop, startup and shutdown lifecycle
- [ ] Graceful cancellation and cleanup
- [ ] Multiple bots in one process with isolation
- [ ] Environment-based configuration and safe token handling

## 2. Updates and handlers

- [x] Polling
- [ ] Webhook delivery
- [x] Message handlers and command matching
- [x] Callback handlers
- [~] Inline interaction handlers and InlineMessage response API; full inline query contract remains
- [~] Event handler registration and dispatch; removal API remains
- [ ] Update normalization and typed update models
- [ ] Handler groups, ordering and propagation/stop rules
- [x] Error handlers and structured error context

## 3. Filters and routing

- [x] Text, command, regex and message-type filters
- [ ] Sender/chat filters
- [ ] Callback data filters
- [ ] Filter composition (AND, OR, NOT)
- [ ] Router objects and nested routers
- [ ] Middleware lifecycle and context injection
- [ ] Plugin loader with explicit trust boundaries

## 4. Message model and responses

- [x] Basic Message model
- [ ] InlineMessage and complete Update models
- [x] Reply and reply-to support
- [ ] Text, metadata, Markdown and HTML helpers
- [x] Edit and delete operations
- [ ] Forward operations
- [ ] Poll, location and contact helpers
- [ ] Raw payload access for forward compatibility
- [ ] Convenience getters such as chat name and username

## 5. Keyboards and callbacks

- [~] ChatKeypadBuilder (simple buttons and row serialization)
- [~] InlineBuilder (simple buttons and row serialization)
- [ ] Row and button builder ergonomics
- [ ] Simple, link, payment, calendar, location and picker buttons
- [ ] Camera, gallery, file, audio and recording buttons
- [ ] Phone-number and location request buttons
- [ ] Textbox, barcode and selection controls
- [ ] Edit/remove keypad operations
- [ ] Callback parsing and callback handler routing

## 6. Media and files

- [ ] File, image, video, music, voice, GIF and sticker helpers
- [ ] Upload URL negotiation and file upload
- [ ] Download URL and file download
- [ ] File ID reuse
- [ ] Streaming uploads/downloads (no whole-file buffering by default)
- [ ] MIME, size and path validation
- [ ] Bounded parallel media transfers

## 7. Conversations and state

- [ ] Ask/wait-for-message
- [ ] Choice and confirmation prompts
- [ ] Wait-for-callback
- [ ] Cancel pending conversation
- [ ] Inspect and clear pending conversations
- [ ] Per-chat/user state storage interface
- [ ] Optional persistence adapters (memory, SQLite, Redis)
- [ ] Timeouts, cancellation and restart semantics

## 8. Group, channel and membership tools

- [ ] Chat information
- [ ] Member/admin lists and counts where API supports them
- [ ] Membership checks and force-join helper
- [ ] Ban/unban and supported moderation operations
- [ ] Channel/group metadata and invite links where API supports them
- [ ] Permission-aware errors and capability checks

## 9. Operations and advanced tooling

- [ ] Bulk messaging with strict concurrency and rate controls
- [ ] Scheduling and job lifecycle
- [ ] Runtime statistics and uptime
- [ ] Structured logging with secret redaction
- [ ] Metrics and tracing hooks
- [ ] Configurable rate limits per bot/method
- [ ] Retry classification; never blindly retry non-idempotent sends
- [ ] Bounded queues, backpressure and overload behavior
- [ ] Health checks and graceful shutdown
- [ ] Plugin API and optional integrations

## Compatibility policy

A feature is not complete merely because a method with the expected name exists. It must have:
1. Verified request and response schema against Rubika's current Bot API.
2. Tests for valid input, invalid input, API errors, transport errors and cancellation.
3. Documentation and a runnable example.
4. Defined concurrency, memory and retry behavior.
5. A compatibility note if the underlying Bot API cannot support the behavior.

## Webuka implementation priorities

1. Stabilize the Rust transport, API error model, bounded request admission and test pipeline.
2. Build the typed Rubika API client and method catalog.
3. Build the Update engine and Rust dispatcher with bounded queues.
4. Add the familiar Python decorator/Message API as a thin adapter.
5. Add keyboards, media streaming, conversations, group/channel helpers.
6. Add sync facade, plugin system, metrics and persistence adapters.
7. Benchmark and publish platform-specific wheels.
