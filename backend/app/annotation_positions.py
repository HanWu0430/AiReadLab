from __future__ import annotations

import json
import math
import re
from typing import Any


LOCAL_SCHEMA = "pdf-text-selection-v1"
EXTERNAL_SCHEMA = "external-annotation-position-v1"


def normalize_zotero_position(
    value: Any,
    page_number: int | None = None,
    page_size: tuple[float, float] | None = None,
) -> dict[str, Any] | None:
    return normalize_external_position(
        value,
        source_schema="zotero-annotation-position-v1",
        page_number=page_number,
        page_size=page_size,
        coordinate_origin="pdf-bottom-left",
    )


def normalize_mendeley_positions(
    value: Any,
    page_number: int | None = None,
    page_size: tuple[float, float] | None = None,
) -> dict[str, Any] | None:
    return normalize_external_position(
        value,
        source_schema="mendeley-annotation-position-v1",
        page_number=page_number,
        page_size=page_size,
        coordinate_origin="top-left",
    )


def normalize_external_position(
    value: Any,
    source_schema: str,
    page_number: int | None = None,
    page_size: tuple[float, float] | None = None,
    coordinate_origin: str = "top-left",
) -> dict[str, Any] | None:
    parsed = _parse_position(value)
    if parsed is None:
        return None

    resolved_page = _page_number(parsed, page_number)
    rects = _dedupe_rects(_collect_rects(parsed, resolved_page, page_size, coordinate_origin))
    source = {"schema": source_schema, "raw": parsed}

    if resolved_page and rects:
        page_width, page_height = page_size or (1, 1)
        return {
            "schema": LOCAL_SCHEMA,
            "pageNumber": resolved_page,
            "pageWidth": _round_dimension(page_width),
            "pageHeight": _round_dimension(page_height),
            "rects": rects,
            "source": source,
        }

    if resolved_page:
        return {
            "schema": EXTERNAL_SCHEMA,
            "pageNumber": resolved_page,
            "source": source,
        }

    return {
        "schema": EXTERNAL_SCHEMA,
        "source": source,
    }


def normalized_page_number(position: Any) -> int | None:
    return _page_number(_parse_position(position), None)


def _parse_position(value: Any) -> Any | None:
    if value in (None, "", []):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return value


def _page_number(value: Any, fallback: int | None) -> int | None:
    fallback_value = _positive_int(fallback)
    if isinstance(value, dict):
        for key in ("pageNumber", "page_number", "pageNo", "page_no", "page"):
            page = _positive_int(value.get(key))
            if page:
                return page
            if _is_zero(value.get(key)):
                return 1

        for key in ("pageIndex", "page_index"):
            page_index = _int_value(value.get(key))
            if page_index is not None and page_index >= 0:
                return page_index + 1

        for key in ("pageLabel", "page_label", "label"):
            page = _page_label_to_int(value.get(key))
            if page:
                return page

        for key in ("position", "positions", "rect", "rects", "coordinates", "bbox", "boundingBox"):
            page = _page_number(value.get(key), None)
            if page:
                return page

    if isinstance(value, list):
        for item in value:
            page = _page_number(item, None)
            if page:
                return page

    return fallback_value


def _collect_rects(
    value: Any,
    target_page: int | None,
    page_size: tuple[float, float] | None = None,
    coordinate_origin: str = "top-left",
    depth: int = 0,
) -> list[dict[str, float]]:
    if depth > 5:
        return []

    if isinstance(value, dict):
        record_page = _page_number(value, None)
        if target_page and record_page and record_page != target_page:
            return []

        local_page_size = _page_size(value) or page_size
        rects: list[dict[str, float]] = []
        rect = _rect_from_record(value, local_page_size, coordinate_origin)
        if rect:
            rects.append(rect)

        for key in (
            "rect",
            "rects",
            "rectangle",
            "rectangles",
            "bbox",
            "boundingBox",
            "bounding_box",
            "bounds",
            "box",
            "boxes",
            "coordinates",
            "quadPoints",
            "quad_points",
            "position",
            "positions",
            "target",
        ):
            if key in value:
                rects.extend(_collect_rects(value[key], target_page, local_page_size, coordinate_origin, depth + 1))
        return rects

    if isinstance(value, list):
        numeric_values = [_number(item) for item in value]
        if value and all(item is not None for item in numeric_values):
            rect = _rect_from_number_list([item for item in numeric_values if item is not None], page_size, coordinate_origin)
            return [rect] if rect else []

        rects = []
        for item in value:
            rects.extend(_collect_rects(item, target_page, page_size, coordinate_origin, depth + 1))
        return rects

    return []


def _rect_from_record(
    record: dict[str, Any],
    page_size: tuple[float, float] | None,
    coordinate_origin: str,
) -> dict[str, float] | None:
    local_page_size = _page_size(record) or page_size

    x = _first_number(record, "x", "left")
    y = _first_number(record, "y", "top")
    width = _first_number(record, "width", "w")
    height = _first_number(record, "height", "h")
    if x is not None and y is not None and width is not None and height is not None:
        return _normalize_rect(x, y, width, height, local_page_size, coordinate_origin)

    left = _first_number(record, "left", "x1")
    top = _first_number(record, "top", "y1")
    right = _first_number(record, "right", "x2")
    bottom = _first_number(record, "bottom", "y2")
    if left is not None and top is not None and right is not None and bottom is not None:
        return _normalize_rect(left, top, right - left, bottom - top, local_page_size, coordinate_origin)

    top_left = record.get("top_left") or record.get("topLeft")
    bottom_right = record.get("bottom_right") or record.get("bottomRight")
    if isinstance(top_left, dict) and isinstance(bottom_right, dict):
        left = _first_number(top_left, "x", "left")
        top = _first_number(top_left, "y", "top")
        right = _first_number(bottom_right, "x", "right")
        bottom = _first_number(bottom_right, "y", "bottom")
        if left is not None and top is not None and right is not None and bottom is not None:
            return _normalize_rect(left, top, right - left, bottom - top, local_page_size, coordinate_origin)

    return None


def _rect_from_number_list(
    values: list[float],
    page_size: tuple[float, float] | None,
    coordinate_origin: str,
) -> dict[str, float] | None:
    if len(values) >= 8:
        points = values[:8]
        xs = points[0::2]
        ys = points[1::2]
        return _normalize_rect(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys), page_size, coordinate_origin)

    if len(values) >= 4:
        x1, y1, x2, y2 = values[:4]
        if x2 > x1 and y2 > y1:
            return _normalize_rect(x1, y1, x2 - x1, y2 - y1, page_size, coordinate_origin)
        return _normalize_rect(x1, y1, x2, y2, page_size, coordinate_origin)

    return None


def _normalize_rect(
    x: float,
    y: float,
    width: float,
    height: float,
    page_size: tuple[float, float] | None,
    coordinate_origin: str,
) -> dict[str, float] | None:
    if not all(_finite(item) for item in (x, y, width, height)):
        return None
    if width <= 0 or height <= 0:
        return None

    if _is_ratio_rect(x, y, width, height):
        return _clip_rect(x, _top_left_y(y, height, coordinate_origin), width, height)

    if page_size:
        page_width, page_height = page_size
        if page_width > 0 and page_height > 0 and x < page_width * 1.5 and y < page_height * 1.5:
            normalized_y = y / page_height
            normalized_height = height / page_height
            return _clip_rect(
                x / page_width,
                _top_left_y(normalized_y, normalized_height, coordinate_origin),
                width / page_width,
                normalized_height,
            )

    return None


def _clip_rect(x: float, y: float, width: float, height: float) -> dict[str, float] | None:
    left = min(max(x, 0), 1)
    top = min(max(y, 0), 1)
    right = min(max(x + width, 0), 1)
    bottom = min(max(y + height, 0), 1)
    if right <= left or bottom <= top:
        return None
    return {
        "x": _round_ratio(left),
        "y": _round_ratio(top),
        "width": _round_ratio(right - left),
        "height": _round_ratio(bottom - top),
    }


def _is_ratio_rect(x: float, y: float, width: float, height: float) -> bool:
    return 0 <= x <= 1 and 0 <= y <= 1 and 0 < width <= 1 and 0 < height <= 1


def _top_left_y(y: float, height: float, coordinate_origin: str) -> float:
    if coordinate_origin == "pdf-bottom-left":
        return 1 - y - height
    return y


def _page_size(record: dict[str, Any]) -> tuple[float, float] | None:
    pairs = (
        ("pageWidth", "pageHeight"),
        ("page_width", "page_height"),
        ("pdfWidth", "pdfHeight"),
        ("pdf_width", "pdf_height"),
    )
    for width_key, height_key in pairs:
        width = _number(record.get(width_key))
        height = _number(record.get(height_key))
        if width and height and width > 0 and height > 0:
            return width, height

    for key in ("pageSize", "page_size", "size"):
        value = record.get(key)
        if isinstance(value, dict):
            width = _first_number(value, "width", "w")
            height = _first_number(value, "height", "h")
            if width and height and width > 0 and height > 0:
                return width, height
        if isinstance(value, list) and len(value) >= 2:
            width = _number(value[0])
            height = _number(value[1])
            if width and height and width > 0 and height > 0:
                return width, height

    return None


def _dedupe_rects(rects: list[dict[str, float]]) -> list[dict[str, float]]:
    seen: set[tuple[float, float, float, float]] = set()
    result = []
    for rect in rects:
        key = (rect["x"], rect["y"], rect["width"], rect["height"])
        if key in seen:
            continue
        seen.add(key)
        result.append(rect)
    return result


def _first_number(record: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _number(record.get(key))
        if value is not None:
            return value
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _int_value(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _positive_int(value: Any) -> int | None:
    number = _int_value(value)
    if number is None or number <= 0:
        return None
    return number


def _is_zero(value: Any) -> bool:
    number = _int_value(value)
    return number == 0


def _page_label_to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    match = re.search(r"\d+", str(value))
    return int(match.group(0)) if match else None


def _finite(value: float) -> bool:
    return math.isfinite(value)


def _round_ratio(value: float) -> float:
    return max(0, min(1, round(value, 5)))


def _round_dimension(value: float) -> float | int:
    rounded = round(value, 5)
    return int(rounded) if float(rounded).is_integer() else rounded
