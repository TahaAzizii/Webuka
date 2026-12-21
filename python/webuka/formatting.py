"""Safe Markdown and HTML formatting helpers for message text."""
from __future__ import annotations

import html
import re
from urllib.parse import quote, urlsplit


_MARKDOWN_SPECIAL = re.compile(r"([\\\\`*_{}\[\]()#+.!|>~-])")


def _text(value: str, name: str = "text") -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    return value


def _url(value: str) -> str:
    value = _text(value, "url")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("url must be an absolute http:// or https:// URL")
    if any(ord(char) < 32 for char in value):
        raise ValueError("url must not contain control characters")
    return value


def escape_markdown(text: str) -> str:
    """Escape Markdown syntax characters so input is rendered as literal text."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", _text(text))


def escape_html(text: str) -> str:
    """Escape HTML text and attribute metacharacters."""
    return html.escape(_text(text), quote=True)


def _markdown_wrap(text: str, marker: str) -> str:
    return f"{marker}{escape_markdown(text)}{marker}"


def markdown_bold(text: str) -> str:
    return _markdown_wrap(text, "**")


def markdown_italic(text: str) -> str:
    return _markdown_wrap(text, "__")


def markdown_underline(text: str) -> str:
    return _markdown_wrap(text, "--")


def markdown_strikethrough(text: str) -> str:
    return _markdown_wrap(text, "~~")


def markdown_spoiler(text: str) -> str:
    return _markdown_wrap(text, "||")


def markdown_code(text: str) -> str:
    value = _text(text)
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", value)), default=0)
    fence = "`" * (longest + 1)
    return f"{fence} {value} {fence}"


def markdown_pre(text: str, language: str | None = None) -> str:
    value = _text(text)
    if language is not None:
        language = _text(language, "language")
        if language and not re.fullmatch(r"[A-Za-z0-9_+.-]{1,32}", language):
            raise ValueError("language must contain only letters, digits, _, +, . or -")
    longest = max((len(match.group(0)) for match in re.finditer(r"`+", value)), default=0)
    fence = "`" * max(3, longest + 1)
    suffix = language or ""
    return f"{fence}{suffix}\n{value}\n{fence}"


def markdown_link(label: str, url: str) -> str:
    label = escape_markdown(label)
    safe_url = quote(_url(url), safe=":/?#[]@!$&'*+,;=%-._~")
    return f"[{label}]({safe_url})"


def markdown_quote(text: str) -> str:
    value = escape_markdown(text)
    return "\n".join(f"> {line}" if line else ">" for line in value.splitlines())


def html_bold(text: str) -> str:
    return f"<b>{escape_html(text)}</b>"


def html_italic(text: str) -> str:
    return f"<i>{escape_html(text)}</i>"


def html_underline(text: str) -> str:
    return f"<u>{escape_html(text)}</u>"


def html_strikethrough(text: str) -> str:
    return f"<s>{escape_html(text)}</s>"


def html_code(text: str) -> str:
    return f"<code>{escape_html(text)}</code>"


def html_pre(text: str) -> str:
    return f"<pre>{escape_html(text)}</pre>"


def html_quote(text: str) -> str:
    return f"<blockquote>{escape_html(text)}</blockquote>"


def html_link(label: str, url: str) -> str:
    safe_url = html.escape(_url(url), quote=True)
    return f'<a href="{safe_url}">{escape_html(label)}</a>'


class Markdown:
    """Namespace of Markdown helpers; every text argument is escaped."""

    escape = staticmethod(escape_markdown)
    bold = staticmethod(markdown_bold)
    italic = staticmethod(markdown_italic)
    underline = staticmethod(markdown_underline)
    strikethrough = staticmethod(markdown_strikethrough)
    spoiler = staticmethod(markdown_spoiler)
    code = staticmethod(markdown_code)
    pre = staticmethod(markdown_pre)
    link = staticmethod(markdown_link)
    quote = staticmethod(markdown_quote)


class HTML:
    """Namespace of HTML helpers; text and link attributes are escaped."""

    escape = staticmethod(escape_html)
    bold = staticmethod(html_bold)
    italic = staticmethod(html_italic)
    underline = staticmethod(html_underline)
    strikethrough = staticmethod(html_strikethrough)
    code = staticmethod(html_code)
    pre = staticmethod(html_pre)
    quote = staticmethod(html_quote)
    link = staticmethod(html_link)


_METADATA_PATTERN = re.compile(
    r"(?P<pre>\`\`\`(?P<pre_c>[\s\S]*?)\`\`\`)"
    r"|(?P<bold>\*\*(?P<bold_c>.*?)\*\*)"
    r"|(?P<mono>\`(?P<mono_c>.*?)\`)"
    r"|(?P<italic>__(?P<italic_c>.*?)__)"
    r"|(?P<underline>--(?P<underline_c>.*?)--)"
    r"|(?P<link>\[(?P<link_text>.*?)\]\((?P<link_url>\S+?)\))"
    r"|(?P<quote>\$(?P<quote_c>[\s\S]*?)\$)"
    r"|(?P<quote_md>^>(?P<quote_md_c>.*?)(?:\n|$))"
    r"|(?P<strike>~~(?P<strike_c>.*?)~~)"
    r"|(?P<spoiler>\|\|(?P<spoiler_c>.*?)\|\|)",
    flags=re.DOTALL | re.MULTILINE,
)

_METADATA_TYPES = {
    "pre": "Pre", "bold": "Bold", "mono": "Mono", "italic": "Italic",
    "underline": "Underline", "strike": "Strike", "spoiler": "Spoiler",
    "quote": "Quote", "quote_md": "Quote", "link": "Link",
}


def _utf16_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _normalize_quotes(value: str) -> str:
    lines = value.splitlines()
    result: list[str] = []
    quote: list[str] = []
    for line in lines + [""]:
        if line.startswith(">"):
            quote.append(line[1:].strip())
        else:
            if quote:
                result.append("$" + "\n".join(quote) + "$")
                quote = []
            result.append(line)
    return "\n".join(result).strip()


def parse_text_metadata(text: str, parse_mode: str = "Markdown") -> dict[str, Any]:
    """Convert Rubika Markdown/HTML markup into plain text and UTF-16 metadata."""
    text = _text(text)
    if not isinstance(parse_mode, str):
        raise TypeError("parse_mode must be a string")
    mode = parse_mode.upper()
    if mode not in {"MARKDOWN", "HTML"}:
        raise ValueError("parse_mode must be 'Markdown' or 'HTML'")
    if mode == "HTML":
        replacements = (
            (r"<(?:b|strong)>(.*?)</(?:b|strong)>", r"**\1**"),
            (r"<(?:i|em)>(.*?)</(?:i|em)>", r"__\1__"),
            (r"<u>(.*?)</u>", r"--\1--"),
            (r"<(?:s|strike|del)>(.*?)</(?:s|strike|del)>", r"~~\1~~"),
            (r"<code>(.*?)</code>", r"\`\1\`"),
            (r"<blockquote>(.*?)</blockquote>", r"$\1$"),
            (r'<a\s+href=["\'](.*?)["\']>(.*?)</a>', r"[\2](\1)"),
            (r"<br\s*/?>", "\n"),
        )
        for pattern, replacement in replacements:
            text = re.sub(pattern, replacement, text, flags=re.DOTALL | re.IGNORECASE)
        text = html.unescape(text)

    source = _normalize_quotes(text)
    normalized = source
    metadata_parts: list[dict[str, Any]] = []
    utf16_removed = 0
    char_removed = 0
    for match in _METADATA_PATTERN.finditer(source):
        whole = match.group(0)
        start, end = match.span()
        from_index = _utf16_length(source[:start]) - utf16_removed
        char_start = start - char_removed
        kind = match.lastgroup
        if not kind:
            continue
        link_url = None
        if kind == "link":
            inner = match.group("link_text") or ""
            link_url = match.group("link_url")
            if link_url.startswith("u0"):
                kind = "mention"
        else:
            inner = match.group(f"{kind}_c") or ""
        if kind in {"quote", "quote_md", "bold", "italic", "underline", "spoiler", "strike", "mention"}:
            nested = parse_text_metadata(inner, "Markdown")
            inner = nested["text"]
            for part in nested.get("metadata", {}).get("meta_data_parts", []):
                part["from_index"] += from_index
                metadata_parts.append(part)
        if not inner:
            continue
        part = {
            "type": "MentionText" if kind == "mention" else _METADATA_TYPES.get(kind, "Unknown"),
            "from_index": from_index,
            "length": _utf16_length(inner),
        }
        if kind == "mention":
            part["mention_text_user_id"] = link_url
        elif link_url:
            part["type"] = "Link"
            part["link_url"] = link_url
        metadata_parts.append(part)
        normalized = normalized[:char_start] + inner + normalized[end - char_removed:]
        utf16_removed += _utf16_length(whole) - _utf16_length(inner)
        char_removed += (end - start) - len(inner)

    result: dict[str, Any] = {"text": normalized.strip()}
    if metadata_parts:
        result["metadata"] = {"meta_data_parts": metadata_parts}
    return result


class GlyphWeaver:
    """Rubka-compatible formatter for message text and metadata."""

    parse = staticmethod(parse_text_metadata)
