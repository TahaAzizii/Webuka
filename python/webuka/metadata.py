"""Safe builders for Rubika message metadata.

Rubika measures metadata offsets in UTF-16 code units. This builder accepts
Python string indexes (code-point indexes, end-exclusive) and converts them
at serialization time to avoid common emoji-offset mistakes.
"""
from __future__ import annotations

from typing import Any


_METADATA_TYPES = frozenset({
    "Bold",
    "Italic",
    "Mono",
    "Underline",
    "Strike",
    "Spoiler",
    "Link",
    "MentionText",
    "Pre",
    "Quote",
})


class MessageMetadataBuilder:
    """Build and validate the `metadata` payload accepted by sendMessage.

    Use Python indexes for ranges: `bold(0, 4)` styles text[0:4]. The
    serialized `from_index` and `length` values are converted to UTF-16
    code units as required by the Rubika Bot API.
    """

    __slots__ = ("_text", "_parts")

    def __init__(self, text: str) -> None:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        self._utf16_length(text)
        self._text = text
        self._parts: list[dict[str, Any]] = []

    @staticmethod
    def _utf16_length(value: str) -> int:
        try:
            return len(value.encode("utf-16-le")) // 2
        except UnicodeEncodeError as exc:
            raise ValueError("text contains an invalid Unicode surrogate") from exc

    def add(
        self,
        metadata_type: str,
        start: int,
        end: int,
        *,
        link_url: str | None = None,
        mention_text_user_id: str | None = None,
    ) -> "MessageMetadataBuilder":
        if not isinstance(metadata_type, str) or metadata_type not in _METADATA_TYPES:
            raise ValueError(f"unsupported metadata type: {metadata_type!r}")
        if isinstance(start, bool) or not isinstance(start, int):
            raise TypeError("start must be an integer Python string index")
        if isinstance(end, bool) or not isinstance(end, int):
            raise TypeError("end must be an integer Python string index")
        if start < 0 or end <= start or end > len(self._text):
            raise ValueError("metadata range must satisfy 0 <= start < end <= len(text)")
        if len(self._parts) >= 30:
            raise ValueError("Rubika allows at most 30 metadata parts")

        if metadata_type == "Link":
            if not isinstance(link_url, str) or not link_url.strip():
                raise ValueError("Link metadata requires a non-empty link_url")
            if mention_text_user_id is not None:
                raise ValueError("mention_text_user_id is only valid for MentionText")
        elif metadata_type == "MentionText":
            if not isinstance(mention_text_user_id, str) or not mention_text_user_id.strip():
                raise ValueError("MentionText metadata requires a non-empty mention_text_user_id")
            if link_url is not None:
                raise ValueError("link_url is only valid for Link metadata")
        elif link_url is not None or mention_text_user_id is not None:
            raise ValueError("extra metadata fields are only valid for Link or MentionText")

        prefix_units = self._utf16_length(self._text[:start])
        range_units = self._utf16_length(self._text[start:end])
        part: dict[str, Any] = {
            "type": metadata_type,
            "from_index": prefix_units,
            "length": range_units,
        }
        if metadata_type == "Link":
            part["link_url"] = link_url
        elif metadata_type == "MentionText":
            part["mention_text_user_id"] = mention_text_user_id
        self._parts.append(part)
        return self

    def bold(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Bold", start, end)

    def italic(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Italic", start, end)

    def mono(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Mono", start, end)

    def underline(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Underline", start, end)

    def strike(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Strike", start, end)

    def spoiler(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Spoiler", start, end)

    def pre(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Pre", start, end)

    def quote(self, start: int, end: int) -> "MessageMetadataBuilder":
        return self.add("Quote", start, end)

    def link(self, start: int, end: int, url: str) -> "MessageMetadataBuilder":
        return self.add("Link", start, end, link_url=url)

    def mention(self, start: int, end: int, user_id: str) -> "MessageMetadataBuilder":
        """Add a mention; Rubika requires MentionText to be sent in a group chat."""
        return self.add("MentionText", start, end, mention_text_user_id=user_id)

    def build(self) -> dict[str, list[dict[str, Any]]]:
        """Return a fresh JSON-ready metadata payload."""
        return {"meta_data_parts": [part.copy() for part in self._parts]}

    def __len__(self) -> int:
        return len(self._parts)
