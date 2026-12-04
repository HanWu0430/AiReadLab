from __future__ import annotations

from backend.app.annotation_positions import normalize_mendeley_positions, normalize_zotero_position


def test_normalize_zotero_pdf_rects_with_page_size():
    position = normalize_zotero_position(
        {"pageIndex": 2, "rects": [[61.2, 601.92, 244.8, 633.6]]},
        page_size=(612, 792),
    )

    assert position is not None
    assert position["schema"] == "pdf-text-selection-v1"
    assert position["pageNumber"] == 3
    assert position["pageWidth"] == 612
    assert position["pageHeight"] == 792
    assert position["rects"] == [{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.04}]


def test_normalize_mendeley_page_only_preserves_raw_source():
    position = normalize_mendeley_positions([{"page": 3}], page_number=3)

    assert position is not None
    assert position["schema"] == "external-annotation-position-v1"
    assert position["pageNumber"] == 3
    assert position["source"]["raw"] == [{"page": 3}]


def test_normalize_mendeley_rectangles_to_local_schema():
    position = normalize_mendeley_positions(
        [{"page": 3, "rectangles": [{"x": 0.2, "y": 0.25, "width": 0.3, "height": 0.05}]}],
        page_number=3,
    )

    assert position is not None
    assert position["schema"] == "pdf-text-selection-v1"
    assert position["pageNumber"] == 3
    assert position["rects"] == [{"x": 0.2, "y": 0.25, "width": 0.3, "height": 0.05}]
