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
