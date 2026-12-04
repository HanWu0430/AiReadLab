from __future__ import annotations

from pathlib import Path

import fitz

from backend.app.pdf_tools import inspect_pdf, sanitize_pdf_file, unwrap_pdf_bytes


def _make_pdf(path: Path, page_count: int, chars_per_page: int) -> None:
    doc = fitz.open()
    for _ in range(page_count):
        page = doc.new_page()
        text = ("word " * (chars_per_page // 5))
        page.insert_text((60, 80), text, fontsize=11)
    doc.save(str(path))
    doc.close()


def test_inspect_pdf_extracts_pages_beyond_180k_chars(tmp_path):
    # 每页约 2200 字符，90 页总计约 20 万字符：旧上限 180K 会截断尾部页面。
    pdf = tmp_path / "long.pdf"
    _make_pdf(pdf, page_count=90, chars_per_page=2200)
    page_count, text = inspect_pdf(pdf)
    assert page_count == 90
    assert "[Page 90]" in text
    assert "[Page 1]" in text
    # 全部页面都进入解析文本，不再被 180K 上限截断。
    import re

    markers = re.findall(r"\[Page (\d+)\]", text)
    assert int(markers[-1]) == 90


def test_inspect_and_sanitize_multipart_wrapped_pdf(tmp_path):
    raw_pdf = tmp_path / "clean.pdf"
    _make_pdf(raw_pdf, page_count=3, chars_per_page=120)
    pdf_bytes = raw_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")

    boundary = b"--KYUbdOQGtDrwZOyXS29R_Sso1FLJ-1fLrPG"
    wrapped_bytes = (
        boundary
        + b'\r\nContent-Disposition: form-data; name="file"\r\n'
        + b"Content-Type: application/octet-stream\r\n\r\n"
        + pdf_bytes
        + b"\r\n"
        + boundary
        + b"--\r\n"
    )
    wrapped_pdf = tmp_path / "mendeley-full_text.pdf"
    wrapped_pdf.write_bytes(wrapped_bytes)

    cleaned, changed = unwrap_pdf_bytes(wrapped_bytes)
    assert changed is True
    assert cleaned == pdf_bytes

    # Even before in-place sanitization, inspect_pdf must extract all 3 pages
    page_count, text = inspect_pdf(wrapped_pdf)
    assert page_count == 3
    assert "[Page 1]" in text
    assert "[Page 3]" in text

    # sanitize_pdf_file strips the multipart wrapper in-place and is idempotent
    assert sanitize_pdf_file(wrapped_pdf) is True
    assert wrapped_pdf.read_bytes().startswith(b"%PDF-")
    assert boundary not in wrapped_pdf.read_bytes()
    assert sanitize_pdf_file(wrapped_pdf) is False
