# Rubka → Webuka Compatibility Inventory

This is the migration checklist. Status: [x] implemented with focused tests; [~] initial API/runtime exists but contract coverage or edge cases remain; [ ] not implemented. Every item must be checked against current Rubika docs and the Rubika Bot API contract before being called compatible.

## Developer API and runtime

- [x] `Webot` / `Bot` construction and configuration
- [x] Sync facade (without maintaining a second networking implementation)
- [x] Async facade
- [~] `run()`, graceful shutdown and cancellation (polling stop tested; reconnect/cancellation edge cases remain)
- [~] `on_message` and command handlers; callback handlers are not implemented
- [~] `on_inline_query` registration for `ReceiveQuery`; full inline query contract remains
- [~] Nested Router and handler groups; stop/propagation controls remain
- [x] Filters and filter composition
- [~] Ordered before/after/error middleware with short-circuit and error consumption
- [ ] Context and dependency injection
- [~] Global bounded handler concurrency and backpressure

## Updates and delivery

- [~] `getMe` convenience method (needs API contract tests)
- [~] `getUpdates` and offset handling (ordering/persistence need more work)
- [~] Polling lifecycle; retry policy and reconnect behavior remain
- [~] `updateBotEndpoints` API wrapper; receiver and verification remain
- [~] Framework-independent ASGI webhook receiver with body cap, secret header, bounded concurrency and bounded duplicate cache
- [~] `NewMessage` and `UpdatedMessage`; other documented update types remain
- [ ] Edited/deleted message and callback update coverage where exposed by API

## Messages and interactions

- [~] `sendMessage` and `Message.reply`
- [~] `editMessageText` and `deleteMessage`
- [~] `forwardMessage`
- [~] `sendPoll`
- [~] `sendLocation`
- [~] `sendContact`
- [~] `setCommands`
- [x] Basic `Message` properties and raw payload access
- [~] `InlineMessage` and callback context; broader API contract tests remain
- [~] Reply-to-message support
- [ ] Markdown, HTML and metadata formatting

## Keyboards

- [~] ChatKeypad builder and simple-button serialization
- [~] InlineBuilder and simple-button serialization
- [ ] All documented button types
- [ ] editChatKeypad / remove keypad
- [ ] editMessageKeypad and callback routing

## Files and media

- [~] requestSendFile upload handshake and file_id extraction
- [~] Rust multipart upload streaming with bounded file-size admission
- [ ] sendFile and media-specific convenience methods
- [ ] File IDs and getFile/download URL helpers
- [~] Image, video, document, audio, voice, music and GIF convenience methods; stickers remain
- [ ] File metadata, size limits and MIME validation
- [ ] Async file I/O and bounded upload concurrency

## Chats, groups and channels

- [ ] getChat, getChatAdmins, getChatMembers and getChatInfo
- [ ] getChatMember and member count
- [ ] addChatMembers, banChatMember, unbanChatMember
- [ ] restrict/promote/demote member operations where API supports them
- [ ] edit title, description and photo
- [ ] pin/unpin messages
- [ ] invite link export/revoke
- [ ] create group/channel and leave chat
- [ ] check_join helper, with documented limitations

## Utilities and optional integrations

- [ ] Bulk send/edit/delete with bounded concurrency
- [ ] Scheduled messages and lightweight job scheduler
- [ ] Structured logging and redaction
- [x] Typed API errors; retry classification remains
- [ ] Configuration via environment variables
- [ ] Optional Markdown/HTML helpers
- [ ] Optional Rubino/TV or other non-core modules only after their API and legal status are verified

## New Webuka-only capabilities (after compatibility)

- [~] Bounded update dispatch using an asyncio semaphore; native Rust dispatcher remains planned
- [ ] Low-memory streaming media pipeline
- [ ] Pluggable storage for update offsets
- [ ] Metrics and tracing hooks
- [ ] Rate-limit policy per bot and method
- [ ] Multi-bot runtime with isolation
- [ ] Plugin/extension API
- [ ] Benchmark suite and performance regression gates
- [ ] Small-host profile with conservative resource defaults

Do not mark an item complete because a method exists. It is complete only after contract tests, failure-path tests, docs and examples exist.
