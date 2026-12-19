# Message metadata builder

Rubika's `sendMessage` method accepts a `metadata` object containing
`meta_data_parts`. Each part has a type, a start offset and a length. The
official schema measures offsets in UTF-16 code units, not Python code points;
emoji can therefore occupy two API units.

Webuka's `MessageMetadataBuilder` accepts ordinary Python string indexes
(start-inclusive, end-exclusive) and converts them to UTF-16 offsets.

```python
from webuka import MessageMetadataBuilder, Webot

text = "Hello 😀, read the guide"
metadata = (
    MessageMetadataBuilder(text)
    .bold(0, 5)
    .link(13, len(text), "https://example.com/guide")
    .build()
)

bot = Webot("YOUR_TOKEN")
await bot.send_message("CHAT_ID", text, metadata=metadata)
```

Supported metadata types from the current Bot API model are `Bold`,
`Italic`, `Mono`, `Underline`, `Strike`, `Spoiler`, `Link`,
`MentionText`, `Pre` and `Quote`. A message may contain at most 30 parts.
`Link` requires `link_url`; `MentionText` requires
`mention_text_user_id`. Rubika documents that `MentionText` must be sent in
a group chat; Webuka cannot determine that server-side chat condition locally.

The builder validates local ranges and fields but cannot guarantee that the
server accepts every metadata combination. API validation remains authoritative.
