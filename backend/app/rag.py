from __future__ import annotations

import array
import json
import math
import re
import sqlite3
import struct
from operator import mul
from pathlib import Path
from typing import Any

from .pdf_tools import extract_pdf_toc


KNOWLEDGE_CHUNK_SIZE = 800
KNOWLEDGE_CHUNK_OVERLAP = 120
RRF_K = 60

_PAGE_MARKER_RE = re.compile(r"\[Page\s+(\d+)\]\s*", flags=re.IGNORECASE)

_CLASSIC_SECTION_RE = re.compile(
    r"^\s*(?:(?:\d+|[IVXLC]+)\.?\s+)?("
    r"abstract|introduction|background|related\s+work|method|methods|methodology|approach|"
    r"model|models|experiment|experiments|evaluation|results|discussion|analysis|"
    r"conclusion|conclusions|limitations|future\s+work|references|acknowledg(?:e)?ments?"
    r")\s*$",
    re.IGNORECASE,
)

_NUMBERED_EN_SECTION_RE = re.compile(
    r"^\s*((?:\d+(?:\.\d+){0,3}|[IVXLC]+|[A-Z](?:\.\d+){1,2}))\.?\s+([A-Z][A-Za-z0-9\s,:\-/()&]{2,76})\s*$"
)

_CHINESE_SECTION_RE = re.compile(
    r"^\s*(?:"
    r"(?:第[一二三四五六七八九十百\d]+[章节部分]\s*[^\n]{1,60})"
    r"|(?:(?:\d+(?:\.\d+){0,3}|[一二三四五六七八九十]+)[、.\s]\s*[\u4e00-\u9fff][^\n]{1,60})"
    r"|(?:摘要|引言|绪论|相关工作|研究背景|方法|研究方法|模型架构|实验|实验设置|实验结果|结果与分析|讨论|结论|总结与展望|局限性|参考文献|致谢)"
    r")\s*$"
)

_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*")


def normalize_chunk_content(text: Any) -> str:
    content = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    content = re.sub(r"[ \t]+", " ", content)
    content = re.sub(r"\n{3,}", "\n\n", content)
    return content.strip()


def split_parsed_pages_with_spans(parsed_text: str) -> list[dict[str, Any]]:
    """Parse `[Page N]` blocks into ordered page slices with character offsets."""
    raw = str(parsed_text or "")
    matches = list(_PAGE_MARKER_RE.finditer(raw))
    if not matches:
        return []
    pages: list[dict[str, Any]] = []
    for idx, match in enumerate(matches):
        page_num = int(match.group(1))
        body_start = match.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw)
        body = raw[body_start:body_end].strip()
        if not body:
            continue
        pages.append(
            {
                "pageNumber": page_num,
                "start": body_start,
                "end": body_end,
                "text": body,
            }
        )
    return pages


def split_knowledge_text(
    text: str,
    max_chars: int = KNOWLEDGE_CHUNK_SIZE,
    overlap: int = KNOWLEDGE_CHUNK_OVERLAP,
) -> list[dict[str, Any]]:
    normalized = normalize_chunk_content(text)
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [{"content": normalized, "start": 0, "end": len(normalized)}]
    chunks: list[dict[str, Any]] = []
    start = 0
    length = len(normalized)
    safe_overlap = max(0, min(overlap, max_chars // 3))
    while start < length:
        end = min(length, start + max_chars)
        cut = end
        if end < length:
            min_cut = min(length, start + max(max_chars // 2, max_chars - 240))
            for marker in ("\n\n", "\n", "。", "？", "！", ". ", "? ", "! ", "; ", ", ", " "):
                pos = normalized.rfind(marker, min_cut, end)
                if pos > start:
                    cut = pos + len(marker)
                    break
        content = normalized[start:cut].strip()
        if content:
            chunks.append({"content": content, "start": start, "end": cut})
        if cut >= length:
            break
        next_start = max(start + 1, cut - safe_overlap)
        while next_start < length and normalized[next_start].isspace():
            next_start += 1
        start = next_start
    return chunks


def estimate_chunk_page(start_char: int, total_chars: int, page_count: Any) -> int | None:
    try:
        pages = int(page_count or 0)
    except (TypeError, ValueError):
        return None
    if pages <= 0 or total_chars <= 0:
        return None
    ratio = max(0.0, min(0.999999, start_char / max(1, total_chars)))
    return max(1, min(pages, int(ratio * pages) + 1))


def split_knowledge_text_page_aware(
    parsed_text: str,
    page_count: Any = None,
    *,
    max_chars: int = KNOWLEDGE_CHUNK_SIZE,
    overlap: int = KNOWLEDGE_CHUNK_OVERLAP,
) -> list[dict[str, Any]]:
    """Split PDF parsed text with exact page tracking when `[Page N]` markers exist."""
    pages = split_parsed_pages_with_spans(parsed_text)
    if not pages:
        raw_norm = normalize_chunk_content(parsed_text)
        total_len = max(1, len(raw_norm))
        chunks = split_knowledge_text(raw_norm, max_chars=max_chars, overlap=overlap)
        return [
            {
                **chunk,
                "pageStart": estimate_chunk_page(chunk["start"], total_len, page_count),
                "pageEnd": estimate_chunk_page(max(chunk["start"], chunk["end"] - 1), total_len, page_count),
            }
            for chunk in chunks
        ]

    all_chunks: list[dict[str, Any]] = []
    running_offset = 0
    for page_entry in pages:
        page_num = int(page_entry["pageNumber"])
        page_chunks = split_knowledge_text(page_entry["text"], max_chars=max_chars, overlap=overlap)
        for ch in page_chunks:
            all_chunks.append(
                {
                    "content": ch["content"],
                    "start": running_offset + int(ch["start"]),
                    "end": running_offset + int(ch["end"]),
                    "pageStart": page_num,
                    "pageEnd": page_num,
                }
            )
        running_offset += len(normalize_chunk_content(page_entry["text"])) + 2
    return all_chunks


def _normalize_section_heading(line: str) -> tuple[str, int] | None:
    text = re.sub(r"\s+", " ", str(line or "")).strip()
    if not text or len(text) > 95:
        return None
    if _PAGE_MARKER_RE.fullmatch(text):
        return None
    classic = _CLASSIC_SECTION_RE.match(text)
    if classic:
        keyword = classic.group(1)
        return " ".join(part.capitalize() for part in keyword.split()), 1
    if text.endswith((".", "。", ";", "；", ",", "，")):
        return None
    numbered = _NUMBERED_EN_SECTION_RE.match(text)
    if numbered:
        prefix, heading = numbered.group(1), numbered.group(2).strip()
        # Reject figure/table captions or plain numerical lines
        if re.match(r"^(?:fig(?:ure)?|table|eq(?:uation)?)\b", heading, flags=re.IGNORECASE):
            return None
        level = min(3, prefix.count(".") + 1) if "." in prefix else 1
        return f"{prefix} {heading}", level
    cn_match = _CHINESE_SECTION_RE.match(text)
    if cn_match:
        level = 2 if re.match(r"^\d+\.\d+", text) else 1
        return text, level
    return None


def _build_sections_from_toc(
    toc_entries: list[dict[str, Any]],
    pages: list[dict[str, Any]],
    limit_chars: int = 16_000,
) -> list[dict[str, Any]]:
    if len(toc_entries) < 2 or not pages:
        return []
    page_text_map = {int(p["pageNumber"]): str(p["text"]) for p in pages}
    max_page = max(page_text_map.keys())
    sections: list[dict[str, Any]] = []
    for idx, entry in enumerate(toc_entries):
        p_start = int(entry["page"])
        if idx + 1 < len(toc_entries):
            next_page = int(toc_entries[idx + 1]["page"])
            p_end = max(p_start, next_page if next_page == p_start else next_page - 1)
        else:
            p_end = max_page
        body_parts = [page_text_map[p] for p in range(p_start, p_end + 1) if p in page_text_map]
        body = re.sub(r"\n{3,}", "\n\n", "\n\n".join(body_parts).strip())[:limit_chars].strip()
        sections.append(
            {
                "title": entry["title"],
                "level": int(entry.get("level") or 1),
                "pageStart": p_start,
                "pageEnd": p_end,
                "text": body,
                "source": "toc",
            }
        )
    return [s for s in sections if s["text"] or s["title"]]


def extract_sections_enhanced(
    text: str,
    page_count: int | None = None,
    pdf_path: Path | None = None,
    limit_chars: int = 16_000,
) -> list[dict[str, Any]]:
    """Extract paper sections using PDF TOC first, then page-aware heading rules."""
    compact = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not compact.strip():
        return []

    pages = split_parsed_pages_with_spans(compact)
    if pdf_path is not None and pages:
        toc_entries = extract_pdf_toc(pdf_path)
        toc_sections = _build_sections_from_toc(toc_entries, pages, limit_chars=limit_chars)
        if toc_sections:
            return toc_sections

    lines = compact.split("\n")
    line_pages: list[int | None] = []
    current_page: int | None = None
    for line in lines:
        marker = _PAGE_MARKER_RE.match(line.strip())
        if marker:
            current_page = int(marker.group(1))
        line_pages.append(current_page)
    has_page_markers = any(p is not None for p in line_pages)

    starts: list[tuple[int, str, int]] = []
    for idx, line in enumerate(lines):
        parsed = _normalize_section_heading(line)
        if parsed:
            title, level = parsed
            starts.append((idx, title, level))

    if not starts:
        first_page = next((p for p in line_pages if p is not None), 1 if page_count else None)
        last_page = next((p for p in reversed(line_pages) if p is not None), page_count)
        cleaned = _PAGE_MARKER_RE.sub("", compact).strip()
        return [
            {
                "title": "正文",
                "level": 1,
                "pageStart": first_page,
                "pageEnd": last_page,
                "text": re.sub(r"\n{3,}", "\n\n", cleaned)[:limit_chars].strip(),
                "source": "heuristic",
            }
        ]

    sections: list[dict[str, Any]] = []
    total_lines = max(1, len(lines))
    for pos, (line_index, title, level) in enumerate(starts):
        next_index = starts[pos + 1][0] if pos + 1 < len(starts) else len(lines)
        raw_body_lines = [
            ln for ln in lines[line_index + 1 : next_index] if not _PAGE_MARKER_RE.fullmatch(ln.strip())
        ]
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(raw_body_lines).strip())[:limit_chars].strip()
        if has_page_markers:
            p_start = line_pages[line_index] or next((p for p in line_pages[line_index:next_index] if p is not None), None)
            p_end = next((p for p in reversed(line_pages[line_index:next_index]) if p is not None), p_start)
        else:
            p_start = estimate_chunk_page(line_index, total_lines, page_count) if page_count else None
            p_end = estimate_chunk_page(max(line_index, next_index - 1), total_lines, page_count) if page_count else None
        sections.append(
            {
                "title": title,
                "level": level,
                "pageStart": p_start,
                "pageEnd": p_end,
                "text": body,
                "source": "heuristic",
            }
        )
    return [s for s in sections if s["text"] or s["title"]]


def build_contextual_header(
    *,
    paper_title: str | None,
    year: str | None = None,
    section_title: str | None = None,
    source_type: str = "text",
    page_start: int | None = None,
    page_end: int | None = None,
) -> str:
    parts: list[str] = []
    clean_title = re.sub(r"\s+", " ", str(paper_title or "")).strip()
    if clean_title:
        title_part = f"Paper: {clean_title}"
        if year and str(year).strip():
            title_part += f" ({str(year).strip()})"
        parts.append(title_part)
    clean_section = re.sub(r"\s+", " ", str(section_title or "")).strip()
    if clean_section and clean_section != "正文":
        parts.append(f"Section: {clean_section}")
    elif source_type in {"annotation", "report"}:
        parts.append(f"Type: {source_type}")
    if page_start:
        if page_end and page_end != page_start:
            parts.append(f"Pages {page_start}-{page_end}")
        else:
            parts.append(f"Page {page_start}")
    if not parts:
        return ""
    return f"[{' | '.join(parts)}]"


def compose_search_text(header: str, content: str) -> str:
    clean_content = normalize_chunk_content(content)
    if not header:
        return clean_content
    if not clean_content:
        return header
    return f"{header}\n{clean_content}"


# ---------------------------------------------------------------------------
# CJK-aware FTS5 indexing & BM25 retrieval
# ---------------------------------------------------------------------------


def tokenize_for_fts(text: str) -> str:
    """Produce space-separated ASCII tokens + CJK bigrams/unigrams for SQLite FTS5 unicode61."""
    lowered = str(text or "").casefold()
    if not lowered:
        return ""
    tokens: list[str] = []
    for ascii_tok in _ASCII_TOKEN_RE.findall(lowered):
        tokens.append(ascii_tok)
        if any(sep in ascii_tok for sep in ("-", "_", ".", "/")):
            for sub in re.split(r"[-_./]+", ascii_tok):
                if len(sub) >= 2 and sub != ascii_tok:
                    tokens.append(sub)
    for seq in _CJK_SEQ_RE.findall(lowered):
        if len(seq) == 1:
            tokens.append(seq)
            continue
        tokens.append(seq)
        for i in range(len(seq) - 1):
            tokens.append(seq[i : i + 2])
        if len(seq) <= 6:
            tokens.extend(seq)
    return " ".join(tokens)


def build_fts_match_query(query: str) -> str:
    """Convert a free-form user query into a safe FTS5 MATCH expression."""
    lowered = re.sub(r"\s+", " ", str(query or "").strip()).casefold()
    if not lowered:
        return ""
    terms: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        clean = tok.replace('"', "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            terms.append(f'"{clean}"')

    for ascii_tok in _ASCII_TOKEN_RE.findall(lowered):
        _add(ascii_tok)
    for seq in _CJK_SEQ_RE.findall(lowered):
        if len(seq) == 1:
            _add(seq)
        elif len(seq) == 2:
            _add(seq)
        else:
            if len(seq) <= 8:
                _add(seq)
            for i in range(len(seq) - 1):
                _add(seq[i : i + 2])
    return " OR ".join(terms[:32])


def knowledge_fts_available(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'knowledge_chunks_fts'"
    ).fetchone()
    return bool(row)


def sync_knowledge_fts_paper(conn: sqlite3.Connection, paper_id: int | None = None) -> None:
    if not knowledge_fts_available(conn):
        return
    if paper_id is None:
        conn.execute("DELETE FROM knowledge_chunks_fts")
        rows = conn.execute(
            """
            SELECT kc.id, kc.paper_id, kc.source_type, kc.title, kc.content, kc.search_text,
                   p.title AS paper_title
            FROM knowledge_chunks kc
            JOIN papers p ON p.id = kc.paper_id
            """
        ).fetchall()
    else:
        conn.execute("DELETE FROM knowledge_chunks_fts WHERE paper_id = ?", (paper_id,))
        rows = conn.execute(
            """
            SELECT kc.id, kc.paper_id, kc.source_type, kc.title, kc.content, kc.search_text,
                   p.title AS paper_title
            FROM knowledge_chunks kc
            JOIN papers p ON p.id = kc.paper_id
            WHERE kc.paper_id = ?
            """,
            (paper_id,),
        ).fetchall()
    if not rows:
        return
    conn.executemany(
        """
        INSERT INTO knowledge_chunks_fts(chunk_id, paper_id, source_type, title, paper_title, search_terms)
        VALUES(?, ?, ?, ?, ?, ?)
        """,
        [
            (
                int(r["id"]),
                int(r["paper_id"]),
                str(r["source_type"]),
                tokenize_for_fts(str(r["title"] or "")),
                tokenize_for_fts(str(r["paper_title"] or "")),
                tokenize_for_fts(str(r["search_text"] or r["content"] or "")),
            )
            for r in rows
        ],
    )


def ensure_knowledge_fts_synced(conn: sqlite3.Connection) -> bool:
    if not knowledge_fts_available(conn):
        return False
    chunks_count = int(conn.execute("SELECT COUNT(*) AS c FROM knowledge_chunks").fetchone()["c"] or 0)
    fts_count = int(conn.execute("SELECT COUNT(*) AS c FROM knowledge_chunks_fts").fetchone()["c"] or 0)
    if chunks_count != fts_count:
        sync_knowledge_fts_paper(conn, paper_id=None)
    return True


def search_knowledge_fts_rows(
    conn: sqlite3.Connection,
    *,
    query: str,
    scope_sql: str,
    scope_params: list[Any],
    source_type: str | None,
    limit: int,
) -> list[tuple[Any, float]]:
    if not ensure_knowledge_fts_synced(conn):
        return []
    fts_expr = build_fts_match_query(query)
    if not fts_expr:
        return []
    conditions = ["knowledge_chunks_fts MATCH ?"]
    params: list[Any] = [fts_expr]
    if scope_sql:
        conditions.append(scope_sql)
        params.extend(scope_params)
    normalized_source_type = (source_type or "").strip().lower()
    if normalized_source_type and normalized_source_type != "all":
        conditions.append("kc.source_type = ?")
        params.append(normalized_source_type)
    where_sql = " AND ".join(conditions)
    try:
        rows = conn.execute(
            f"""
            SELECT
                kc.*,
                p.title AS paper_title,
                pf.original_name AS file_name,
                bm25(knowledge_chunks_fts, 1.2, 1.5, 2.0) AS bm25_rank
            FROM knowledge_chunks_fts
            JOIN knowledge_chunks kc ON kc.id = knowledge_chunks_fts.chunk_id
            JOIN papers p ON p.id = kc.paper_id
            LEFT JOIN paper_files pf ON pf.id = kc.file_id
            WHERE {where_sql}
            ORDER BY bm25_rank ASC, kc.id DESC
            LIMIT ?
            """,
            [*params, max(20, limit)],
        ).fetchall()
    except sqlite3.Error:
        return []
    return [(row, float(row["bm25_rank"] or 0.0)) for row in rows]


# ---------------------------------------------------------------------------
# Float32 BLOB vector encoding & fast cosine similarity
# ---------------------------------------------------------------------------


def encode_vector_blob(vector: list[float]) -> bytes:
    if not vector:
        return b""
    return struct.pack(f"<{len(vector)}f", *(float(v) for v in vector))


def decode_vector_any(raw_blob: Any, raw_json: Any) -> list[float] | array.array:
    if raw_blob is not None:
        buf = bytes(raw_blob) if isinstance(raw_blob, memoryview) else raw_blob
        if isinstance(buf, (bytes, bytearray)) and len(buf) >= 4 and len(buf) % 4 == 0:
            arr = array.array("f")
            arr.frombytes(buf)
            return arr
    if isinstance(raw_json, str) and raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                return [float(x) for x in parsed]
        except (json.JSONDecodeError, TypeError, ValueError):
            return []
    if isinstance(raw_json, list):
        try:
            return [float(x) for x in raw_json]
        except (TypeError, ValueError):
            return []
    return []


def l2_norm(vector: list[float] | array.array) -> float:
    if not vector:
        return 0.0
    return math.sqrt(sum(map(mul, vector, vector)))


def cosine_similarity_with_norm(
    query_vec: list[float],
    query_norm: float,
    target_vec: list[float] | array.array,
) -> float:
    if query_norm <= 0 or not target_vec:
        return 0.0
    if len(query_vec) != len(target_vec):
        size = min(len(query_vec), len(target_vec))
        if size == 0:
            return 0.0
        q_slice = query_vec[:size]
        t_slice = target_vec[:size]
        dot = sum(map(mul, q_slice, t_slice))
        q_n = math.sqrt(sum(map(mul, q_slice, q_slice)))
        t_n = math.sqrt(sum(map(mul, t_slice, t_slice)))
        if q_n <= 0 or t_n <= 0:
            return 0.0
        return dot / (q_n * t_n)
    dot = sum(map(mul, query_vec, target_vec))
    if dot <= 0:
        return 0.0
    target_norm = math.sqrt(sum(map(mul, target_vec, target_vec)))
    if target_norm <= 0:
        return 0.0
    return dot / (query_norm * target_norm)


def format_embedding_query(query: str, settings: dict[str, Any]) -> str:
    """Apply instruction prefix when using instruction-aware models like Qwen3-Embedding."""
    clean_query = str(query or "").strip()
    if not clean_query:
        return ""
    custom_instr = str(settings.get("embeddingQueryInstruction") or "").strip()
    model_name = str(settings.get("embeddingModel") or "").casefold()
    if custom_instr:
        if "query:" in custom_instr.casefold() or custom_instr.endswith((":", "：")):
            return f"{custom_instr} {clean_query}".strip()
        return f"Instruct: {custom_instr}\nQuery: {clean_query}"
    if "qwen3-embedding" in model_name:
        return (
            "Instruct: Given an academic research question, retrieve relevant passages from research papers\n"
            f"Query: {clean_query}"
        )
    return clean_query


# ---------------------------------------------------------------------------
# RRF fusion, cross-type deduplication & per-paper diversity
# ---------------------------------------------------------------------------


def _normalized_overlap_tokens(text: str) -> set[str]:
    lowered = str(text or "").casefold()
    tokens = set(_ASCII_TOKEN_RE.findall(lowered))
    for seq in _CJK_SEQ_RE.findall(lowered):
        if len(seq) == 1:
            tokens.add(seq)
        else:
            for i in range(len(seq) - 1):
                tokens.add(seq[i : i + 2])
    return tokens


def _is_near_duplicate_chunk(candidate: dict[str, Any], selected: dict[str, Any]) -> bool:
    if int(candidate.get("paperId") or 0) != int(selected.get("paperId") or 0):
        return False
    c_type = str(candidate.get("sourceType") or "")
    s_type = str(selected.get("sourceType") or "")
    # Suppress duplicate overlap primarily between text and section chunks of the same paper
    if {c_type, s_type} != {"text", "section"} and c_type != s_type:
        return False
    c_page = candidate.get("pageNumber")
    s_page = selected.get("pageNumber")
    if c_page and s_page and abs(int(c_page) - int(s_page)) > 1:
        return False
    c_tokens = _normalized_overlap_tokens(candidate.get("content") or candidate.get("snippet") or "")
    s_tokens = _normalized_overlap_tokens(selected.get("content") or selected.get("snippet") or "")
    if not c_tokens or not s_tokens:
        return False
    inter = len(c_tokens & s_tokens)
    smaller = min(len(c_tokens), len(s_tokens))
    return (inter / smaller) >= 0.72 if smaller > 0 else False


def _dedup_and_diversify_chunks(
    ranked: list[dict[str, Any]],
    *,
    source_type: str | None,
    limit: int,
    multi_paper: bool,
    max_per_paper: int = 3,
) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    suppress_dups = (source_type or "all").strip().lower() == "all"
    for item in ranked:
        if suppress_dups and any(_is_near_duplicate_chunk(item, prev) for prev in deduped):
            continue
        deduped.append(item)

    if not multi_paper or len(deduped) <= limit:
        return deduped[:limit]

    selected: list[dict[str, Any]] = []
    overflow: list[dict[str, Any]] = []
    per_paper_counts: dict[int, int] = {}
    for item in deduped:
        pid = int(item.get("paperId") or 0)
        count = per_paper_counts.get(pid, 0)
        if count < max_per_paper:
            selected.append(item)
            per_paper_counts[pid] = count + 1
            if len(selected) >= limit:
                break
        else:
            overflow.append(item)

    if len(selected) < limit and overflow:
        selected.extend(overflow[: limit - len(selected)])
    return selected[:limit]


def rrf_fuse_and_rank(
    keyword_items: list[dict[str, Any]],
    semantic_items: list[dict[str, Any]],
    *,
    source_type: str | None,
    limit: int,
    multi_paper: bool,
    max_per_paper: int = 3,
) -> list[dict[str, Any]]:
    """Fuse keyword and semantic rankings via RRF with deduplication and per-paper diversity."""
    merged: dict[int, dict[str, Any]] = {}
    rrf_norm = RRF_K + 1.0  # Scale so rank-0 in both lists ~= 1.0

    for rank, item in enumerate(keyword_items):
        item_id = int(item["id"])
        entry = dict(item)
        entry["keywordScore"] = int(item.get("score") or 0)
        entry["rrfKeyword"] = 0.45 * (rrf_norm / (RRF_K + rank + 1.0))
        entry["hybridScore"] = round(entry["rrfKeyword"], 6)
        merged[item_id] = entry

    for rank, item in enumerate(semantic_items):
        item_id = int(item["id"])
        sem_score = float(item.get("semanticScore") or 0.0)
        rrf_sem = 0.55 * (rrf_norm / (RRF_K + rank + 1.0)) + 0.05 * sem_score
        if item_id in merged:
            entry = merged[item_id]
        else:
            entry = dict(item)
        entry["semanticScore"] = sem_score
        if item.get("snippet") and not entry.get("snippet"):
            entry["snippet"] = item["snippet"]
        entry["hybridScore"] = round(float(entry.get("rrfKeyword") or 0.0) + rrf_sem, 6)
        merged[item_id] = entry

    ranked = sorted(
        merged.values(),
        key=lambda item: (
            -float(item.get("hybridScore") or 0.0),
            -float(item.get("semanticScore") or 0.0),
            -float(item.get("keywordScore") or 0.0),
            int(item.get("id") or 0),
        ),
    )
    for item in ranked:
        item.pop("rrfKeyword", None)

    return _dedup_and_diversify_chunks(
        ranked,
        source_type=source_type,
        limit=limit,
        multi_paper=multi_paper,
        max_per_paper=max_per_paper,
    )


def rrf_fuse_multi_query_results(
    per_query_items: list[list[dict[str, Any]]],
    *,
    source_type: str | None,
    limit: int,
    multi_paper: bool,
    max_per_paper: int = 3,
) -> list[dict[str, Any]]:
    """Fuse multiple bilingual query result lists via RRF without losing best scores."""
    if not per_query_items:
        return []
    if len(per_query_items) == 1:
        return _dedup_and_diversify_chunks(
            list(per_query_items[0]),
            source_type=source_type,
            limit=limit,
            multi_paper=multi_paper,
            max_per_paper=max_per_paper,
        )

    merged: dict[int, dict[str, Any]] = {}
    rrf_norm = RRF_K + 1.0
    for q_items in per_query_items:
        for rank, item in enumerate(q_items):
            item_id = int(item["id"])
            contrib = rrf_norm / (RRF_K + rank + 1.0)
            if item_id not in merged:
                entry = dict(item)
                entry["_multiRrf"] = contrib
                merged[item_id] = entry
            else:
                entry = merged[item_id]
                entry["_multiRrf"] = float(entry.get("_multiRrf") or 0.0) + contrib
                if float(item.get("semanticScore") or 0.0) > float(entry.get("semanticScore") or 0.0):
                    entry["semanticScore"] = item.get("semanticScore")
                if int(item.get("keywordScore") or 0) > int(entry.get("keywordScore") or 0):
                    entry["keywordScore"] = item.get("keywordScore")
                if float(item.get("hybridScore") or 0.0) > float(entry.get("hybridScore") or 0.0):
                    entry["hybridScore"] = item.get("hybridScore")

    ranked = sorted(
        merged.values(),
        key=lambda item: (
            -float(item.get("_multiRrf") or 0.0),
            -float(item.get("hybridScore") or 0.0),
            -float(item.get("semanticScore") or 0.0),
            int(item.get("id") or 0),
        ),
    )
    for item in ranked:
        multi_score = float(item.pop("_multiRrf", 0.0))
        item["multiQueryScore"] = round(multi_score, 6)

    return _dedup_and_diversify_chunks(
        ranked,
        source_type=source_type,
        limit=limit,
        multi_paper=multi_paper,
        max_per_paper=max_per_paper,
    )


def _stitch_adjacent_texts(texts: list[str]) -> str:
    """Join sequential chunk texts while removing overlapping suffix/prefix when present."""
    if not texts:
        return ""
    stitched = texts[0].strip()
    for nxt_raw in texts[1:]:
        nxt = nxt_raw.strip()
        if not nxt:
            continue
        max_overlap = min(len(stitched), len(nxt), 180)
        overlap_len = 0
        for size in range(max_overlap, 19, -1):
            if stitched.endswith(nxt[:size]):
                overlap_len = size
                break
        if overlap_len > 0:
            stitched = stitched + nxt[overlap_len:]
        else:
            stitched = f"{stitched}\n\n{nxt}"
    return stitched


def expand_chunk_neighbors(
    conn: sqlite3.Connection,
    chunk_id: int,
    *,
    window: int = 1,
) -> dict[str, Any] | None:
    """Fetch a knowledge chunk together with its adjacent neighbor chunks in the same paper/source."""
    safe_window = max(1, min(int(window or 1), 3))
    target = conn.execute(
        """
        SELECT kc.*, p.title AS paper_title, pf.original_name AS file_name
        FROM knowledge_chunks kc
        JOIN papers p ON p.id = kc.paper_id
        LEFT JOIN paper_files pf ON pf.id = kc.file_id
        WHERE kc.id = ?
        """,
        (int(chunk_id),),
    ).fetchone()
    if not target:
        return None

    target_idx = int(target["chunk_index"] or 0)
    neighbor_rows = conn.execute(
        """
        SELECT kc.*, p.title AS paper_title, pf.original_name AS file_name
        FROM knowledge_chunks kc
        JOIN papers p ON p.id = kc.paper_id
        LEFT JOIN paper_files pf ON pf.id = kc.file_id
        WHERE kc.paper_id = ?
          AND kc.source_type = ?
          AND kc.source_id = ?
          AND kc.chunk_index BETWEEN ? AND ?
        ORDER BY kc.chunk_index ASC
        """,
        (
            int(target["paper_id"]),
            str(target["source_type"]),
            int(target["source_id"]),
            max(0, target_idx - safe_window),
            target_idx + safe_window,
        ),
    ).fetchall()

    rows = neighbor_rows or [target]
    texts = [str(r["content"] or "") for r in rows if str(r["content"] or "").strip()]
    pages = [int(r["page_number"]) for r in rows if r["page_number"] is not None]
    end_pages = [
        int(r["page_end"])
        for r in rows
        if "page_end" in r.keys() and r["page_end"] is not None
    ]
    all_pages = pages + end_pages
    page_start = min(all_pages) if all_pages else None
    page_end = max(all_pages) if all_pages else None
    section_titles = [
        str(r["section_title"])
        for r in rows
        if "section_title" in r.keys() and r["section_title"] and str(r["section_title"]) != "正文"
    ]
    unique_sections = list(dict.fromkeys(section_titles))

    return {
        "chunkId": int(target["id"]),
        "paperId": int(target["paper_id"]),
        "paperTitle": str(target["paper_title"] or f"文献 #{target['paper_id']}"),
        "sourceType": str(target["source_type"]),
        "sourceId": int(target["source_id"]),
        "fileId": target["file_id"],
        "fileName": target["file_name"],
        "title": str(target["title"] or ""),
        "sectionTitles": unique_sections,
        "pageStart": page_start,
        "pageEnd": page_end,
        "chunkIds": [int(r["id"]) for r in rows],
        "chunkIndices": [int(r["chunk_index"]) for r in rows],
        "expandedText": _stitch_adjacent_texts(texts),
    }


def merge_paper_context_results(
    lexical_items: list[dict[str, Any]],
    semantic_items: list[dict[str, Any]],
    *,
    limit: int,
) -> list[dict[str, Any]]:
    """Combine single-paper lexical search results and semantic/hybrid chunk hits without redundancy."""
    merged: list[dict[str, Any]] = []
    seen_chunk_ids: set[int] = set()

    def _is_dup(candidate: dict[str, Any]) -> bool:
        cid = candidate.get("chunkId")
        if cid is not None and int(cid) in seen_chunk_ids:
            return True
        c_type = str(candidate.get("type") or candidate.get("sourceType") or "")
        c_page = candidate.get("pageNumber")
        c_tokens = _normalized_overlap_tokens(candidate.get("content") or candidate.get("snippet") or "")
        for existing in merged:
            e_type = str(existing.get("type") or existing.get("sourceType") or "")
            if {c_type, e_type} != {"text", "section"} and c_type != e_type:
                continue
            e_page = existing.get("pageNumber")
            if c_page and e_page and abs(int(c_page) - int(e_page)) > 1:
                continue
            e_tokens = _normalized_overlap_tokens(existing.get("content") or existing.get("snippet") or "")
            if not c_tokens or not e_tokens:
                continue
            smaller = min(len(c_tokens), len(e_tokens))
            if smaller > 0 and len(c_tokens & e_tokens) / smaller >= 0.72:
                return True
        return False

    def _make_lexical_entry(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": item.get("type") or "text",
            "title": item.get("title") or "正文片段",
            "snippet": item.get("snippet") or "",
            "content": item.get("snippet") or "",
            "fileId": item.get("fileId"),
            "fileName": item.get("fileName"),
            "pageNumber": item.get("pageNumber"),
            "sectionId": item.get("sectionId"),
            "annotationId": item.get("annotationId"),
            "reportKind": item.get("reportKind"),
            "score": item.get("score") or 0,
            "matchMode": "lexical",
        }

    def _make_semantic_entry(s_item: dict[str, Any]) -> dict[str, Any]:
        cid = s_item.get("id")
        stype = str(s_item.get("sourceType") or "text")
        return {
            "type": stype,
            "title": s_item.get("sectionTitle") or s_item.get("title") or "知识片段",
            "snippet": s_item.get("snippet") or str(s_item.get("content") or "")[:240],
            "content": str(s_item.get("content") or s_item.get("snippet") or ""),
            "chunkId": cid,
            "fileId": s_item.get("fileId"),
            "fileName": s_item.get("fileName"),
            "pageNumber": s_item.get("pageNumber"),
            "pageEnd": s_item.get("pageEnd"),
            "sectionTitle": s_item.get("sectionTitle"),
            "semanticScore": s_item.get("semanticScore"),
            "hybridScore": s_item.get("hybridScore"),
            "rerankScore": s_item.get("rerankScore"),
            "score": round(
                float(
                    s_item.get("rerankScore")
                    if s_item.get("rerankScore") is not None
                    else (s_item.get("hybridScore") or s_item.get("semanticScore") or 0.0)
                )
                * 100,
                2,
            ),
            "matchMode": "reranked" if s_item.get("rerankScore") is not None else "hybrid",
        }

    # When cross-encoder reranking ran on semantic candidates, trust reranked order first
    has_reranked = any(s.get("rerankScore") is not None for s in semantic_items)
    ordered_entries = (
        [_make_semantic_entry(s) for s in semantic_items] + [_make_lexical_entry(l) for l in lexical_items]
        if has_reranked
        else [_make_lexical_entry(l) for l in lexical_items] + [_make_semantic_entry(s) for s in semantic_items]
    )
    for entry in ordered_entries:
        if not _is_dup(entry):
            cid = entry.get("chunkId")
            if cid is not None:
                seen_chunk_ids.add(int(cid))
            merged.append(entry)
        if len(merged) >= limit * 2:
            break

    return merged[:limit]


# ---------------------------------------------------------------------------
# Phase 3: Cross-encoder Reranker formatting, parsing & post-fusion ranking
# ---------------------------------------------------------------------------


def build_rerank_document_text(item: dict[str, Any], *, max_chars: int = 1800) -> str:
    """Build clean contextual document text for cross-encoder reranking."""
    parts: list[str] = []
    paper_title = str(item.get("paperTitle") or "").strip()
    section_title = str(item.get("sectionTitle") or item.get("title") or "").strip()
    page_num = item.get("pageNumber")
    header_bits: list[str] = []
    if paper_title:
        header_bits.append(f"Paper: {paper_title}")
    if section_title and section_title not in {"正文", paper_title}:
        header_bits.append(f"Section: {section_title}")
    if page_num:
        header_bits.append(f"Page {page_num}")
    if header_bits:
        parts.append(f"[{' | '.join(header_bits)}]")
    body = str(item.get("content") or item.get("snippet") or "").strip()
    if body:
        parts.append(body)
    combined = "\n".join(parts).strip()
    return combined[:max_chars]


def parse_rerank_response(data: Any, doc_count: int) -> list[tuple[int, float]]:
    """Parse Jina/Cohere/llama.cpp (`results` list) or TEI (bare list) rerank payloads."""
    raw_items: list[Any] = []
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        if isinstance(data.get("results"), list):
            raw_items = data["results"]
        elif isinstance(data.get("data"), list):
            raw_items = data["data"]
        else:
            raise ValueError("Rerank response missing 'results' list.")
    else:
        raise ValueError("Rerank response must be a JSON object or list.")

    parsed: dict[int, float] = {}
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        raw_idx = entry.get("index")
        raw_score = entry.get("relevance_score")
        if raw_score is None:
            raw_score = entry.get("score")
        if raw_idx is None or raw_score is None:
            continue
        try:
            idx = int(raw_idx)
            score = float(raw_score)
        except (TypeError, ValueError):
            continue
        if 0 <= idx < doc_count and math.isfinite(score):
            parsed[idx] = score

    if not parsed and doc_count > 0:
        raise ValueError("Rerank response did not contain valid relevance scores.")
    return sorted(parsed.items(), key=lambda pair: (-pair[1], pair[0]))


def apply_rerank_scores(
    items: list[dict[str, Any]],
    scores: list[tuple[int, float]],
    *,
    source_type: str | None,
    limit: int,
    multi_paper: bool,
    max_per_paper: int = 3,
) -> list[dict[str, Any]]:
    """Attach cross-encoder rerank scores, re-order candidates, and enforce dedup/diversity."""
    if not items or not scores:
        return items[:limit]
    score_map = {idx: score for idx, score in scores}
    ranked_entries: list[tuple[int, float, int, dict[str, Any]]] = []
    for orig_pos, item in enumerate(items):
        entry = dict(item)
        if orig_pos in score_map:
            r_score = round(float(score_map[orig_pos]), 6)
            entry["rerankScore"] = r_score
            ranked_entries.append((0, -r_score, orig_pos, entry))
        else:
            ranked_entries.append((1, 0.0, orig_pos, entry))
    ranked_entries.sort(key=lambda tup: (tup[0], tup[1], tup[2]))
    reordered = [tup[3] for tup in ranked_entries]
    return _dedup_and_diversify_chunks(
        reordered,
        source_type=source_type,
        limit=limit,
        multi_paper=multi_paper,
        max_per_paper=max_per_paper,
    )
