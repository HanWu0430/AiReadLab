from __future__ import annotations

from contextlib import contextmanager
import hashlib
import re
from pathlib import Path
from typing import Any, Iterator


_MULTIPART_HEADER_SCAN_BYTES = 16_384


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def unwrap_pdf_bytes(raw: bytes) -> tuple[bytes, bool]:
    """Strip HTTP multipart/form-data envelope or leading junk before `%PDF-`."""
    if not raw or raw.startswith(b"%PDF-"):
        return raw, False

    pdf_start = raw.find(b"%PDF-", 0, _MULTIPART_HEADER_SCAN_BYTES)
    if pdf_start <= 0:
        return raw, False

    if raw.startswith(b"--"):
        first_nl = raw.find(b"\n", 0, 256)
        if first_nl > 2:
            boundary = raw[:first_nl].strip()
            if boundary.startswith(b"--") and len(boundary) > 4:
                closing = raw.rfind(boundary + b"--")
                if closing > pdf_start:
                    pdf_end = closing
                    if pdf_end >= 2 and raw[pdf_end - 2 : pdf_end] == b"\r\n":
                        pdf_end -= 2
                    elif pdf_end >= 1 and raw[pdf_end - 1 : pdf_end] == b"\n":
                        pdf_end -= 1
                    return raw[pdf_start:pdf_end], True

    eof_idx = raw.rfind(b"%%EOF")
    if eof_idx > pdf_start:
        pdf_end = eof_idx + 5
        if raw[pdf_end : pdf_end + 2] == b"\r\n":
            pdf_end += 2
        elif raw[pdf_end : pdf_end + 1] == b"\n":
            pdf_end += 1
        return raw[pdf_start:pdf_end], True

    return raw[pdf_start:], True


def sanitize_pdf_file(path: Path) -> bool:
    """In-place unwrap a multipart/form-data wrapped PDF file on disk if detected."""
    try:
        if not path.exists() or not path.is_file():
            return False
        with path.open("rb") as handle:
            head = handle.read(4096)
    except OSError:
        return False

    if not head or head.startswith(b"%PDF-"):
        return False
    if not (head.startswith(b"--") and b"%PDF-" in head):
        return False
    lowered_head = head[: head.find(b"%PDF-")].lower()
    if b"content-disposition:" not in lowered_head and b"content-type:" not in lowered_head:
        return False

    try:
        raw = path.read_bytes()
    except OSError:
        return False
    cleaned, changed = unwrap_pdf_bytes(raw)
    if not changed or not cleaned.startswith(b"%PDF-"):
        return False

    try:
        import fitz  # type: ignore
    except Exception:
        fitz = None

    if fitz is not None:
        try:
            with fitz.open(stream=cleaned, filetype="pdf") as doc:
                if len(doc) <= 0:
                    return False
        except Exception:
            return False

    tmp = path.with_name(f"{path.name}.unwrap.tmp")
    try:
        tmp.write_bytes(cleaned)
        tmp.replace(path)
        return True
    except OSError:
        tmp.unlink(missing_ok=True)
        return False


@contextmanager
def _open_pdf_doc(path: Path) -> Iterator[Any]:
    try:
        import fitz  # type: ignore
    except Exception:
        yield None
        return

    doc = None
    try:
        try:
            doc = fitz.open(path)
            if len(doc) > 0:
                yield doc
                return
            doc.close()
            doc = None
        except Exception:
            if doc is not None:
                doc.close()
                doc = None

        # Fallback: unwrap multipart/leading-junk PDF in memory when direct open yields 0 pages or fails
        try:
            raw = path.read_bytes()
        except OSError:
            yield None
            return
        cleaned, changed = unwrap_pdf_bytes(raw)
        if not changed:
            yield None
            return
        try:
            doc = fitz.open(stream=cleaned, filetype="pdf")
            if len(doc) > 0:
                yield doc
                return
        except Exception:
            pass
        yield None
    finally:
        if doc is not None:
            doc.close()


def inspect_pdf(path: Path) -> tuple[int | None, str]:
    try:
        with _open_pdf_doc(path) as doc:
            if doc is None or len(doc) == 0:
                return None, ""
            pages = len(doc)
            parts: list[str] = []
            for index, page in enumerate(doc):
                text = page.get_text("text").strip()
                if text:
                    parts.append(f"[Page {index + 1}]\n{text}")
                # 宽松上限：仅防止极端 PDF（如数千页）拖垮本地库。历史上限 180K
                # 会截断长论文的参考文献章节，导致交叉引用跳转、检索和报告上下文缺失。
                if sum(len(part) for part in parts) > 2_000_000:
                    break
            return pages, "\n\n".join(parts)
    except Exception:
        return None, ""


def infer_pdf_title(path: Path, parsed_text: str | None = None) -> str | None:
    metadata_title = _normalize_pdf_title(_read_pdf_metadata_title(path))
    if _is_plausible_pdf_title(metadata_title):
        return metadata_title

    first_page_text = _first_page_text(parsed_text) or _read_pdf_first_page_text(path)
    if not first_page_text:
        return None

    lines: list[str] = []
    for raw_line in first_page_text.splitlines():
        line = _normalize_pdf_title_line(raw_line)
        if not line:
            continue
        if _is_pdf_title_body_start(line):
            break
        if _is_pdf_title_noise_line(line):
            continue
        lines.append(line)
    if not lines:
        return None

    best_score = float("-inf")
    best_title: str | None = None
    for start in range(min(8, len(lines))):
        for length in (1, 2, 3, 4):
            end = start + length
            if end > len(lines):
                continue
            candidate = " ".join(lines[start:end]).strip()
            score = _score_pdf_title_candidate(candidate, start, length)
            if score > best_score:
                best_score = score
                best_title = candidate

    normalized = _normalize_pdf_title(best_title)
    if not _is_plausible_pdf_title(normalized):
        return None
    return normalized


def get_pdf_page_size(path: Path, page_number: int | None) -> tuple[float, float] | None:
    if not page_number or page_number <= 0:
        return None
    try:
        with _open_pdf_doc(path) as doc:
            if doc is None:
                return None
            index = page_number - 1
            if index < 0 or index >= len(doc):
                return None
            rect = doc[index].rect
            return float(rect.width), float(rect.height)
    except Exception:
        return None


def extract_pdf_toc(path: Path) -> list[dict[str, Any]]:
    """Extract embedded PDF outline bookmarks as normalized heading entries."""
    try:
        if not path.is_file():
            return []
    except OSError:
        return []
    try:
        with _open_pdf_doc(path) as doc:
            if doc is None or len(doc) == 0:
                return []
            raw_toc = doc.get_toc(simple=True) or []
            total_pages = len(doc)
    except Exception:
        return []
    entries: list[dict[str, Any]] = []
    for item in raw_toc:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        try:
            level = max(1, min(int(item[0]), 4))
            title = re.sub(r"\s+", " ", str(item[1] or "")).strip()
            page = int(item[2])
        except (TypeError, ValueError):
            continue
        if not title or len(title) > 120 or page < 1 or page > total_pages:
            continue
        entries.append({"level": level, "title": title, "page": page})
    return entries


def _read_pdf_metadata_title(path: Path) -> str | None:
    try:
        with _open_pdf_doc(path) as doc:
            if doc is None:
                return None
            metadata = doc.metadata or {}
            return _normalize_pdf_title(metadata.get("title"))
    except Exception:
        return None


def _read_pdf_first_page_text(path: Path) -> str:
    try:
        with _open_pdf_doc(path) as doc:
            if doc is None or len(doc) == 0:
                return ""
            return doc[0].get_text("text").strip()
    except Exception:
        return ""


def _first_page_text(parsed_text: str | None) -> str:
    text = str(parsed_text or "").strip()
    if not text:
        return ""
    marker = text.find("[Page 2]")
    if marker > 0:
        text = text[:marker]
    if "[Page 1]" in text:
        text = text.split("[Page 1]", 1)[1]
    return text.strip()


def _normalize_pdf_title(value: object | None) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "")).strip(" \t\r\n-–—•·*")
    return text or None


def _normalize_pdf_title_line(value: str) -> str:
    text = re.sub(r"\s+", " ", value).strip(" \t\r\n-–—•·*")
    text = re.sub(r"^\d+[\.\)]\s*", "", text)
    text = re.sub(r"^[\[(]?\d+[\])]?[\.\)]?\s*", "", text)
    if re.fullmatch(r"\d+", text):
        return ""
    if re.fullmatch(r"page\s+\d+", text, flags=re.I):
        return ""
    return text


def _is_pdf_title_noise_line(text: str) -> bool:
    lowered = text.casefold()
    if re.search(r"\b(ieee transactions|journal draft|proceedings|preprint|manuscript|arxiv)\b", lowered):
        return True
    if re.fullmatch(r"(anonymous\s+authors?|authors?|author information omitted)", lowered):
        return True
    if re.search(r"\b(copyright|accepted|submitted|conference|workshop|volume|vol\.|issue|issn|isbn)\b", lowered):
        return True
    return False


def _is_pdf_title_body_start(text: str) -> bool:
    return bool(re.match(r"^(abstract|keywords?|index terms|introduction|i\.\s+introduction)\b", text, flags=re.I))


def _score_pdf_title_candidate(candidate: str, start: int, length: int) -> float:
    text = _normalize_pdf_title(candidate) or ""
    if len(text) < 6 or len(text) > 220:
        return -100.0
    lowered = text.casefold()
    if re.search(r"(@|https?://|www\.)", text, flags=re.I):
        return -100.0
    if re.fullmatch(r"[\d\W_]+", text):
        return -100.0
    if re.search(r"\b(abstract|keywords?|introduction|references?|acknowledg(?:e)?ments?)\b", lowered):
        return -18.0

    alpha_count = sum(ch.isalpha() or "\u4e00" <= ch <= "\u9fff" for ch in text)
    digit_count = sum(ch.isdigit() for ch in text)
    punctuation_count = sum(ch in ",;:!?()[]{}<>/\\|@#%$^&*=+" for ch in text)
    word_count = len(text.split())

    score = alpha_count * 1.2 - digit_count * 0.5 - punctuation_count * 0.8
    if 4 <= word_count <= 24:
        score += 10
    elif word_count < 4:
        score += 2
    else:
        score -= 2

    if 20 <= len(text) <= 160:
        score += 8
    elif len(text) < 12:
        score -= 6
    else:
        score -= 8

    if start == 0:
        score += 12
    elif start == 1:
        score += 6
    elif start == 2:
        score += 2
    else:
        score -= start

    if length == 1:
        score += 2
    elif length == 2:
        score += 4
    elif length == 3:
        score += 5
    else:
        score += 1

    if re.search(r"\b(University|Institute|Department|School|Laboratory|Center|Centre|Email|Affiliation|Abstract|Keywords|Authors?)\b", text, flags=re.I):
        score -= 12
    if _is_pdf_title_noise_line(text):
        score -= 35
    if re.search(r"\b(arxiv|doi)\b", lowered):
        score -= 4
    return score


def _is_plausible_pdf_title(value: str | None) -> bool:
    text = _normalize_pdf_title(value)
    if not text:
        return False
    if len(text) < 6 or len(text) > 220:
        return False
    if re.search(r"(@|https?://|www\.)", text, flags=re.I):
        return False
    if re.fullmatch(r"[\d\W_]+", text):
        return False
    if re.fullmatch(r"(abstract|keywords?|introduction|references?)", text, flags=re.I):
        return False
    return True
