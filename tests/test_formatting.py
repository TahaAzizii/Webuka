import pytest

from webuka import HTML, Markdown


def test_markdown_helpers_escape_user_text_before_formatting():
    assert Markdown.bold("hello **world**") == r"**hello \*\*world\*\***"
    assert Markdown.italic("a_b") == r"__a\_b__"
    assert Markdown.spoiler("a||b") == r"||a\|\|b||"
    assert Markdown.quote("first\nsecond") == "> first\n> second"


def test_markdown_code_fences_expand_to_avoid_closing_from_content():
    assert Markdown.code("a`b") == "`` a`b ``"
    assert Markdown.pre("a```b", "python") == "````python\na```b\n````"


def test_markdown_link_validates_and_encodes_url_delimiters():
    assert Markdown.link("[site]", "https://example.com/a(b)") == r"[\[site\]](https://example.com/a%28b%29)"
    for url in ("javascript:alert(1)", "//example.com", "https://", "data:text/html,x"):
        with pytest.raises(ValueError):
            Markdown.link("x", url)


def test_html_helpers_escape_text_and_link_attributes():
    assert HTML.bold("<script>alert('x')</script>") == "<b>&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;</b>"
    assert HTML.link('A "quote"', "https://example.com/?a=1&b=2") == '<a href="https://example.com/?a=1&amp;b=2">A &quot;quote&quot;</a>'
    assert HTML.quote("<b>not markup</b>") == "<blockquote>&lt;b&gt;not markup&lt;/b&gt;</blockquote>"


def test_formatters_reject_non_string_inputs_and_invalid_language():
    with pytest.raises(TypeError):
        Markdown.bold(1)
    with pytest.raises(ValueError):
        Markdown.pre("code", "python\n<bad>")


def test_parse_markdown_metadata_matches_rubika_wire_shape_and_utf16_offsets():
    from webuka.formatting import GlyphWeaver

    parsed = GlyphWeaver.parse("سلام **A😀** و __B__")
    assert parsed == {
        "text": "سلام A😀 و B",
        "metadata": {"meta_data_parts": [
            {"type": "Bold", "from_index": 5, "length": 3},
            {"type": "Italic", "from_index": 11, "length": 1},
        ]},
    }


def test_parse_html_to_rubika_metadata():
    from webuka.formatting import parse_text_metadata

    parsed = parse_text_metadata('<b>Hello</b> <a href="https://example.com">site</a>', "HTML")
    assert parsed["text"] == "Hello site"
    parts = parsed["metadata"]["meta_data_parts"]
    assert parts[0] == {"type": "Bold", "from_index": 0, "length": 5}
    assert parts[1] == {
        "type": "Link", "from_index": 6, "length": 4,
        "link_url": "https://example.com",
    }


def test_parse_metadata_rejects_unknown_mode():
    from webuka.formatting import parse_text_metadata

    with pytest.raises(ValueError):
        parse_text_metadata("hello", "XML")
