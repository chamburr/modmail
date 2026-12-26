from __future__ import annotations

from typing import Any

PRIMARY = 1
SECONDARY = 2
SUCCESS = 3
DANGER = 4

SHORT = 1
PARAGRAPH = 2


def row(*components: dict[str, Any]) -> dict[str, Any]:
    return {"type": 1, "components": list(components)}


def button(
    label: str, custom_id: str, style: int = SECONDARY, disabled: bool = False
) -> dict[str, Any]:
    component = {"type": 2, "style": style, "label": label, "custom_id": custom_id}
    if disabled:
        component["disabled"] = True

    return component


def link_button(label: str, url: str) -> dict[str, Any]:
    return {"type": 2, "style": 5, "label": label, "url": url}


def option(
    label: str, value: str, description: str | None = None, default: bool = False
) -> dict[str, Any]:
    component = {"label": label[:100], "value": value}
    if description:
        component["description"] = description[:100]
    if default:
        component["default"] = True

    return component


def _select(
    kind: int,
    custom_id: str,
    placeholder: str | None,
    min_values: int,
    max_values: int,
) -> dict[str, Any]:
    component = {
        "type": kind,
        "custom_id": custom_id,
        "min_values": min_values,
        "max_values": max_values,
    }
    if placeholder:
        component["placeholder"] = placeholder

    return component


def string_select(
    custom_id: str,
    options: list[dict[str, Any]],
    placeholder: str | None = None,
    min_values: int = 1,
    max_values: int = 1,
) -> dict[str, Any]:
    component = _select(3, custom_id, placeholder, min_values, max_values)
    component["options"] = options
    return component


def user_select(
    custom_id: str,
    placeholder: str | None = None,
    min_values: int = 1,
    max_values: int = 1,
) -> dict[str, Any]:
    return _select(5, custom_id, placeholder, min_values, max_values)


def role_select(
    custom_id: str,
    placeholder: str | None = None,
    min_values: int = 1,
    max_values: int = 1,
    default: list[int] | None = None,
) -> dict[str, Any]:
    component = _select(6, custom_id, placeholder, min_values, max_values)
    if default:
        component["default_values"] = [{"id": str(x), "type": "role"} for x in default]

    return component


def channel_select(
    custom_id: str,
    placeholder: str | None = None,
    min_values: int = 1,
    max_values: int = 1,
    default: list[int] | None = None,
    channel_types: list[int] | None = None,
) -> dict[str, Any]:
    component = _select(8, custom_id, placeholder, min_values, max_values)
    if default:
        component["default_values"] = [{"id": str(x), "type": "channel"} for x in default]
    if channel_types:
        component["channel_types"] = channel_types

    return component


def text_input(
    custom_id: str,
    label: str,
    style: int = SHORT,
    value: str | None = None,
    required: bool = True,
    max_length: int | None = None,
    placeholder: str | None = None,
) -> dict[str, Any]:
    component = {
        "type": 4,
        "custom_id": custom_id,
        "label": label,
        "style": style,
        "required": required,
    }
    if value:
        component["value"] = value[:max_length] if max_length else value
    if max_length:
        component["max_length"] = max_length
    if placeholder:
        component["placeholder"] = placeholder

    return component


def file_upload(
    custom_id: str, min_values: int = 1, max_values: int = 1, required: bool = True
) -> dict[str, Any]:
    return {
        "type": 19,
        "custom_id": custom_id,
        "min_values": min_values,
        "max_values": max_values,
        "required": required,
    }


def label(text: str, component: dict[str, Any], description: str | None = None) -> dict[str, Any]:
    result = {"type": 18, "label": text[:45], "component": component}
    if description:
        result["description"] = description[:100]

    return result


def modal(custom_id: str, title: str, *inputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "custom_id": custom_id,
        "title": title[:45],
        "components": [x if x["type"] == 18 else row(x) for x in inputs],
    }
