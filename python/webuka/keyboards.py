"""Small, validated builders for Rubika inline and chat keypads."""
from __future__ import annotations

from copy import deepcopy
from typing import Any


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
    if not isinstance(button_id, str) or not button_id.strip():
        raise ValueError("button id must be a non-empty string")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("button text must be a non-empty string")
    return _custom_button("Simple", button_id, text)


class InlineBuilder:
    """Build inline keyboards using a fluent row/button API."""

    __slots__ = ("_rows",)

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []

    @staticmethod
    def button_simple(id: str, text: str) -> dict[str, Any]:
        return _simple_button(id, text)

    @staticmethod
    def button_custom(button_type: str, button_id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button(button_type, button_id, text, **fields)


    @staticmethod
    def button_open_chat(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("OpenChat", id, text, **fields)

    @staticmethod
    def button_join_channel(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("JoinChannel", id, text, **fields)

    @staticmethod
    def button_url_link(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Link", id, text, **fields)

    button_link = button_url_link

    @staticmethod
    def button_payment(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Payment", id, text, **fields)

    @staticmethod
    def button_calendar(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Calendar", id, text, **fields)

    @staticmethod
    def button_number_picker(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("NumberPicker", id, text, **fields)

    @staticmethod
    def button_string_picker(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("StringPicker", id, text, **fields)

    @staticmethod
    def button_selection(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Selection", id, text, **fields)

    button_selection_items = button_selection

    @staticmethod
    def button_location(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Location", id, text, **fields)

    @staticmethod
    def button_textbox(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Textbox", id, text, **fields)

    @staticmethod
    def button_camera_image(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("CameraImage", id, text, **fields)

    @staticmethod
    def button_camera_video(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("CameraVideo", id, text, **fields)

    @staticmethod
    def button_gallery_image(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("GalleryImage", id, text, **fields)

    @staticmethod
    def button_gallery_video(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("GalleryVideo", id, text, **fields)

    @staticmethod
    def button_file(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("File", id, text, **fields)

    @staticmethod
    def button_audio(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Audio", id, text, **fields)

    @staticmethod
    def button_record_audio(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("RecordAudio", id, text, **fields)

    @staticmethod
    def button_my_phone_number(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("MyPhoneNumber", id, text, **fields)

    @staticmethod
    def button_ask_my_phone_number(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("AskMyPhoneNumber", id, text, **fields)

    @staticmethod
    def button_my_location(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("MyLocation", id, text, **fields)

    @staticmethod
    def button_ask_location(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("AskLocation", id, text, **fields)

    @staticmethod
    def button_barcode(id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button("Barcode", id, text, **fields)

    def row(self, *buttons: dict[str, Any]) -> "InlineBuilder":
        if not buttons:
            raise ValueError("an inline keyboard row must contain at least one button")
        for button in buttons:
            if not isinstance(button, dict) or not button.get("type") or not button.get("button_text"):
                raise ValueError("each inline button must be a valid button dictionary")
        self._rows.append({"buttons": deepcopy(list(buttons))})
        return self

    def build(self) -> dict[str, Any]:
        if not self._rows:
            raise ValueError("cannot build an empty inline keyboard")
        return {"rows": deepcopy(self._rows)}


class ChatKeypadBuilder:
    """Build persistent chat keypads with the same row-oriented ergonomics."""

    __slots__ = ("_rows",)

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []

    @staticmethod
    def button(id: str, text: str) -> dict[str, Any]:
        return _simple_button(id, text)

    @staticmethod
    def button_custom(button_type: str, button_id: str, text: str, **fields: Any) -> dict[str, Any]:
        return _custom_button(button_type, button_id, text, **fields)

    def row(self, *buttons: dict[str, Any]) -> "ChatKeypadBuilder":
        if not buttons:
            raise ValueError("a chat keypad row must contain at least one button")
        for button in buttons:
            if not isinstance(button, dict) or not button.get("type") or not button.get("button_text"):
                raise ValueError("each keypad button must be a valid button dictionary")
        self._rows.append({"buttons": deepcopy(list(buttons))})
        return self

    def build(
        self, *, resize_keyboard: bool = True, on_time_keyboard: bool = False
    ) -> dict[str, Any]:
        if not self._rows:
            raise ValueError("cannot build an empty chat keypad")
        return {
            "rows": deepcopy(self._rows),
            "resize_keyboard": bool(resize_keyboard),
            "on_time_keyboard": bool(on_time_keyboard),
        }
