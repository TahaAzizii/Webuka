# Rubika Bot API v3 Contract Notes

This document records the protocol boundary Webuka must preserve. Verify every method and field against the current official Rubika Bot API reference before implementation.

## Request envelope

- Base URL: https://botapi.rubika.ir/v3
- Method: HTTP POST
- Content type: application/json
- Method URL shape: /{bot_token}/{method_name}
- Request parameters are JSON in the request body.

## Response envelope

Successful responses commonly use a status field and a data field. The transport must return the decoded response without assuming Telegram's ok/result envelope. API-level failures must be interpreted separately from HTTP transport failures.

## Update delivery

- Polling uses getUpdates and offset_id.
- Webhook registration uses updateBotEndpoints.
- Preserve update identifiers and ordering; do not silently drop events.
- The API's exact update types and payload fields must be modeled from the official schema.

## Message and keyboard payloads

- Chat identifiers and message identifiers are strings.
- sendMessage accepts chat_id and text, with optional chat_keypad, inline_keypad, chat_keypad_type, notification and reply fields as documented by Rubika.
- Chat keypads and inline keypads have distinct payload shapes; do not normalize them into a Telegram-specific object in the transport layer.

## Media

File sending uses a multi-step upload flow in the documented API. Implement it as a streaming pipeline: request upload metadata, stream bytes to the supplied upload endpoint, then invoke the final send method. Never read an entire large file into memory by default.

## Security

The bot token is embedded in the request path. Therefore:
- never log full request URLs;
- redact tokens from tracing and error output;
- do not include tokens in exception messages;
- keep tokens out of repr/debug output and diagnostics.

## Source of truth

The official Rubika Bot API reference is the authority for endpoint methods and schemas. The Rubka library documentation and implementation are compatibility references, not authority to assume that every convenience method maps to a supported API method.

## Verified payload details

- `setCommands` receives its command list in `bot_commands`.
- `updateBotEndpoints` receives `url` and `type`; documented endpoint types include `ReceiveUpdate`, `ReceiveInlineMessage`, `ReceiveQuery`, `GetSelectionItem` and `SearchSelectionItems`.
- `editChatKeypad` requires `chat_keypad_type="New"` together with `chat_keypad`, or `chat_keypad_type="Remove"` to remove the persistent chat keypad.
- `editMessageKeypad` is a separate operation for an inline keypad attached to a specific message.

These details are covered by local request-payload regression tests. Local payload tests do not prove that the live service accepts a request for a particular bot, chat or permission state.
