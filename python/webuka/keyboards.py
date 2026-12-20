"""Validated builders for Rubika inline and chat keypads."""
from __future__ import annotations

from copy import deepcopy
from typing import Any
from urllib.parse import urlsplit


def create_simple_keyboard(buttons: list[list[str]]) -> dict[str, Any]:
    """Create Rubka-compatible text-only chat keypad rows."""
    if not isinstance(buttons, list):
        raise TypeError("buttons must be a list of rows")
    rows: list[dict[str, Any]] = []
    for row_index, row in enumerate(buttons):
        if not isinstance(row, list):
            raise TypeError(f"buttons[{row_index}] must be a list")
        if not row:
            raise ValueError(f"buttons[{row_index}] must not be empty")
        normalized: list[dict[str, str]] = []
        for button_index, text in enumerate(row):
            if not isinstance(text, str) or not text.strip():
                raise ValueError(
                    f"buttons[{row_index}][{button_index}] must be a non-empty string"
                )
            normalized.append({"text": text})
        rows.append({"buttons": normalized})
    if not rows:
        raise ValueError("buttons must contain at least one row")
    return {"rows": rows}


def _custom_button(button_type: str, button_id: str, text: str, **fields: Any) -> dict[str, Any]:
    if not isinstance(button_type, str) or not button_type.strip():
        raise ValueError("button type must be a non-empty string")
    if not isinstance(button_id, str) or not button_id.strip():
        raise ValueError("button id must be a non-empty string")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("button text must be a non-empty string")
    reserved = {"id", "type", "button_text"} & fields.keys()
    if reserved:
        raise ValueError(f"button fields cannot override reserved keys: {', '.join(sorted(reserved))}")
    return {"id": button_id, "type": button_type, "button_text": text, **deepcopy(fields)}


def _simple_button(button_id: str, text: str) -> dict[str, Any]:
    return _custom_button("Simple", button_id, text)


def _require_bool(value: Any, name: str) -> None:
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a boolean")


def _require_button(button: Any) -> None:
    if not isinstance(button, dict):
        raise TypeError("each keypad button must be a dictionary")
    if not isinstance(button.get("id"), str) or not button["id"].strip():
        raise ValueError("each keypad button must have a non-empty string id")
    if not isinstance(button.get("type"), str) or not button["type"].strip():
        raise ValueError("each keypad button must have a non-empty string type")
    if not isinstance(button.get("button_text"), str) or not button["button_text"].strip():
        raise ValueError("each keypad button must have non-empty button_text")


def _typed_button(button_type: str, button_id: str, text: str) -> dict[str, Any]:
    return _custom_button(button_type, button_id, text)


class InlineBuilder:
    """Build inline keyboards with familiar, typed Rubika button helpers."""

    __slots__ = ("_rows",)

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []

    @property
    def rows(self) -> list[dict[str, Any]]:
        """Mutable row list, matching Rubka public builder attribute."""
        return self._rows

    @staticmethod
    def button_simple(id: str, text: str) -> dict[str, Any]:
        return _simple_button(id, text)

    @staticmethod
    def button_custom(button_type: str, button_id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button(button_type, button_id, text, **fields)

    @staticmethod
    def button_open_chat(
        id: str, text: str, object_guid: str, object_type: str = "User"
    ) -> dict[str, Any]:
        if not isinstance(object_guid, str) or not object_guid.strip():
            raise ValueError("object_guid must be a non-empty string")
        return _custom_button(
            "Link", id, text,
            button_link={
                "type": "openchat",
                "open_chat_data": {
                    "object_guid": object_guid,
                    "object_type": object_type,
                },
            },
        )

    @staticmethod
    def button_join_channel(
        id: str, text: str, username: str, ask_join: bool = False
    ) -> dict[str, Any]:
        username = username.strip().lstrip("@") if isinstance(username, str) else ""
        if not username:
            raise ValueError("username must be a non-empty channel username")
        _require_bool(ask_join, "ask_join")
        return _custom_button(
            "Link", id, text,
            button_link={
                "type": "joinchannel",
                "joinchannel_data": {
                    "username": username,
                    "ask_join": bool(ask_join),
                },
            },
        )

    @staticmethod
    def button_url_link(id: str, text: str, url: str) -> dict[str, Any]:
        if not isinstance(url, str) or not url.strip():
            raise ValueError("url must be a non-empty string")
        return _custom_button("Link", id, text, button_link={"type": "url", "link_url": url})

    @staticmethod
    def button_link(id: str, title: str, url: str) -> dict[str, Any]:
        """Build Rubka legacy Link button using its top-level url field."""
        if not isinstance(url, str):
            raise TypeError("url must be a string")
        parsed = urlsplit(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("url must be an absolute HTTP(S) URL")
        return _custom_button("Link", id, title, url=url.strip())

    @staticmethod
    def create_link_button(title: str, url: str) -> dict[str, Any]:
        """Return the legacy Rubka Link button payload without an explicit ID."""
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title must be a non-empty string")
        if not isinstance(url, str):
            raise TypeError("url must be a string")
        parsed = urlsplit(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("url must be an absolute HTTP(S) URL")
        return {"type": "Link", "button_text": title, "url": url.strip()}

    @staticmethod
    def button_payment(
        id: str, title: str, amount: int, description: str | None = None
    ) -> dict[str, Any]:
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            raise ValueError("amount must be a non-negative integer")
        payment: dict[str, Any] = {"title": title, "amount": amount}
        if description:
            payment["description"] = description
        return _custom_button("Payment", id, title, button_payment=payment)

    @staticmethod
    def button_calendar(
        id: str, title: str, type_: str,
        default_value: str | None = None,
        min_year: str | None = None,
        max_year: str | None = None,
    ) -> dict[str, Any]:
        if type_ not in {"DatePersian", "DateGregorian"}:
            raise ValueError("type_ must be DatePersian or DateGregorian")
        calendar: dict[str, Any] = {"title": title, "type": type_}
        if default_value is not None:
            calendar["default_value"] = default_value
        if min_year is not None:
            calendar["min_year"] = min_year
        if max_year is not None:
            calendar["max_year"] = max_year
        return _custom_button("Calendar", id, title, button_calendar=calendar)

    @staticmethod
    def button_number_picker(
        id: str, title: str, min_value: str, max_value: str,
        default_value: str | None = None,
    ) -> dict[str, Any]:
        picker: dict[str, Any] = {
            "title": title,
            "min_value": str(min_value),
            "max_value": str(max_value),
        }
        if default_value is not None:
            picker["default_value"] = str(default_value)
        return _custom_button("NumberPicker", id, title, button_number_picker=picker)

    @staticmethod
    def button_string_picker(
        id: str | None, title: str | None, items: list[str],
        default_value: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(items, list) or not items or not all(isinstance(item, str) for item in items):
            raise ValueError("items must be a non-empty list of strings")
        picker: dict[str, Any] = {"items": deepcopy(items)}
        if default_value is not None:
            picker["default_value"] = default_value
        if title:
            picker["title"] = title
        return {
            "id": id,
            "type": "StringPicker",
            "button_text": title or "انتخاب",
            "button_string_picker": picker,
        }

    @staticmethod
    def button_selection(
        id: str, text: str, selection: dict[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(selection, dict):
            raise TypeError("selection must be a dictionary")
        return _custom_button("Selection", id, text, button_selection=selection)

    @staticmethod
    def button_selection_items(
        id: str, button_text: str, selection_id: str, title: str,
        items: list[dict[str, Any]], search_type: str = "None",
        get_type: str = "Local", columns_count: int = 1,
        is_multi_selection: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise TypeError("items must be a list of dictionaries")
        if not isinstance(selection_id, str) or not selection_id.strip():
            raise ValueError("selection_id must be a non-empty string")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title must be a non-empty string")
        if not isinstance(search_type, str) or not search_type.strip():
            raise ValueError("search_type must be a non-empty string")
        if not isinstance(get_type, str) or not get_type.strip():
            raise ValueError("get_type must be a non-empty string")
        _require_bool(is_multi_selection, "is_multi_selection")
        if isinstance(columns_count, bool) or not isinstance(columns_count, int) or columns_count < 1:
            raise ValueError("columns_count must be a positive integer")
        selection = {
            "selection_id": selection_id,
            "title": title,
            "search_type": search_type,
            "get_type": get_type,
            "columns_count": str(columns_count),
            "is_multi_selection": bool(is_multi_selection),
            "items": deepcopy(items),
        }
        return _custom_button("Selection", id, button_text, button_selection=selection)

    @staticmethod
    def button_location(
        id: str, type_: str,
        location_image_url: str | None = None,
        default_pointer_location: dict[str, Any] | None = None,
        default_map_location: dict[str, Any] | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        if type_ not in {"Picker", "View"}:
            raise ValueError("type_ must be Picker or View")
        location: dict[str, Any] = {"type": type_}
        if location_image_url is not None:
            if not isinstance(location_image_url, str):
                raise TypeError("location_image_url must be a string")
            parsed = urlsplit(location_image_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("location_image_url must be an absolute HTTP(S) URL")
            location["location_image_url"] = location_image_url
        if default_pointer_location is not None:
            location["default_pointer_location"] = deepcopy(default_pointer_location)
        if default_map_location is not None:
            location["default_map_location"] = deepcopy(default_map_location)
        if title:
            location["title"] = title
        return _custom_button("Location", id, title or "موقعیت مکانی", button_location=location)

    @staticmethod
    def button_textbox(
        id: str, title: str | None, type_line: str, type_keypad: str,
        place_holder: str | None = None, default_value: str | None = None,
    ) -> dict[str, Any]:
        if type_line not in {"SingleLine", "MultiLine"}:
            raise ValueError("type_line must be SingleLine or MultiLine")
        if type_keypad not in {"String", "Number"}:
            raise ValueError("type_keypad must be String or Number")
        textbox: dict[str, Any] = {"type_line": type_line, "type_keypad": type_keypad}
        if place_holder is not None:
            textbox["place_holder"] = place_holder
        if default_value is not None:
            textbox["default_value"] = default_value
        if title:
            textbox["title"] = title
        return _custom_button("Textbox", id, title or "متن", button_textbox=textbox)

    @staticmethod
    def button_camera_image(id: str, text: str) -> dict[str, Any]:
        return _typed_button("CameraImage", id, text)

    @staticmethod
    def button_camera_video(id: str, text: str) -> dict[str, Any]:
        return _typed_button("CameraVideo", id, text)

    @staticmethod
    def button_gallery_image(id: str, text: str) -> dict[str, Any]:
        return _typed_button("GalleryImage", id, text)

    @staticmethod
    def button_gallery_video(id: str, text: str) -> dict[str, Any]:
        return _typed_button("GalleryVideo", id, text)

    @staticmethod
    def button_file(id: str, text: str) -> dict[str, Any]:
        return _typed_button("File", id, text)

    @staticmethod
    def button_audio(id: str, text: str) -> dict[str, Any]:
        return _typed_button("Audio", id, text)

    @staticmethod
    def button_record_audio(id: str, text: str) -> dict[str, Any]:
        return _typed_button("RecordAudio", id, text)

    @staticmethod
    def button_my_phone_number(id: str, text: str) -> dict[str, Any]:
        return _typed_button("MyPhoneNumber", id, text)

    @staticmethod
    def button_ask_my_phone_number(id: str, text: str) -> dict[str, Any]:
        return _typed_button("AskMyPhoneNumber", id, text)

    @staticmethod
    def button_my_location(id: str, text: str) -> dict[str, Any]:
        return _typed_button("MyLocation", id, text)

    @staticmethod
    def button_ask_location(id: str, text: str) -> dict[str, Any]:
        return _typed_button("AskLocation", id, text)

    @staticmethod
    def button_barcode(id: str, text: str) -> dict[str, Any]:
        return _typed_button("Barcode", id, text)

    def row(self, *buttons: dict[str, Any]) -> "InlineBuilder":
        if not buttons:
            raise ValueError("an inline keyboard row must contain at least one button")
        for button in buttons:
            _require_button(button)
        self._rows.append({"buttons": deepcopy(list(buttons))})
        return self

    def build(self) -> dict[str, Any]:
        if not self._rows:
            raise ValueError("cannot build an empty inline keyboard")
        return {"rows": deepcopy(self._rows)}


class ChatKeypadBuilder(InlineBuilder):
    """Rubka-compatible chat keypad builder with the full button helper surface."""

    __slots__ = ()

    def __init__(self) -> None:
        super().__init__()

    @staticmethod
    def button(id: str, text: str, type: str = "Simple") -> dict[str, Any]:
        return _typed_button(type, id, text)

    def row(self, *buttons: dict[str, Any]) -> "ChatKeypadBuilder":
        if not buttons:
            raise ValueError("a chat keypad row must contain at least one button")
        for button in buttons:
            _require_button(button)
        self._rows.append({"buttons": deepcopy(list(buttons))})
        return self

    def build(
        self,
        resize_keyboard: bool = True,
        on_time_keyboard: bool = False,
        *,
        one_time_keyboard: bool | None = None,
    ) -> dict[str, Any]:
        """Build a chat keypad; one_time_keyboard is a Webuka alias."""
        if one_time_keyboard is not None:
            on_time_keyboard = one_time_keyboard
        if not self._rows:
            raise ValueError("cannot build an empty chat keypad")
        _require_bool(resize_keyboard, "resize_keyboard")
        _require_bool(on_time_keyboard, "on_time_keyboard")
        return {
            "rows": deepcopy(self._rows),
            "resize_keyboard": resize_keyboard,
            "on_time_keyboard": on_time_keyboard,
        }
