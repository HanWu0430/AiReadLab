from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

from .database import (
    connect,
    ensure_collections,
    ensure_tags,
    get_data_dir,
    init_db,
    json_dump,
    now_iso,
    record_sync_run,
    replace_collections,
    replace_tags,
    upsert_setting,
)


DEMO_SOURCE = "demo-fixture"
DEMO_COLLECTION = "Demo 验收样本"


DEMO_PAPERS: list[dict[str, Any]] = [
    {
        "key": "agentic-rag",
        "title": "Agentic Retrieval-Augmented Generation for Literature Review",
        "authors": ["Ada Lovelace", "Qian Chen"],
        "year": "2026",
        "doi": "10.9999/demo.agentic-rag",
        "arxiv_id": "2606.01001v1",
        "venue": "DemoConf 2026",
        "read_status": "reading",
        "tags": ["RAG", "Agent", "验收样本"],
        "collections": [DEMO_COLLECTION, "RAG 方向"],
        "abstract": (
            "This demo paper studies agentic retrieval augmented generation for literature review. "
            "It combines query planning, evidence reranking, citation-aware synthesis, and a material sufficiency gate."
        ),
        "parsed_text": """
Abstract
Agentic retrieval augmented generation helps researchers organize evidence from multiple papers. This demo article is designed for acceptance testing of local paper reading workflows.

Introduction
Literature review requires repeated discovery, reading, annotation, and synthesis. The platform should help a graduate student move from external discovery to local knowledge search without losing provenance.

Method
The method combines query decomposition, hybrid retrieval, evidence reranking, and citation-aware answer generation. Each evidence block keeps paper id, page number, section, and chunk metadata so the reader can jump back to the source.

Experiments
We evaluate the workflow with a small local fixture dataset. The acceptance scenario checks PDF parsing, section reconstruction, annotation highlighting, report previews, knowledge search, and research topic scoped Q&A.

Limitations
The fixture is intentionally small and does not replace real Zotero or Mendeley synchronization. It is meant to make smoke testing deterministic before using private libraries.

Conclusion
Agentic RAG can support paper triage when evidence boundaries are explicit and material insufficiency is reported rather than hidden.
""".strip(),
        "annotations": [
            {
                "text": "query decomposition, hybrid retrieval, evidence reranking",
                "translation": "查询拆解、混合检索和证据重排",
                "note": "验收：这条批注应进入知识库，并可追加到报告。",
                "page_number": 2,
                "color": "#f59e0b",
            },
            {
                "text": "material sufficiency gate",
                "translation": "材料充分性门控",
                "note": "验收：全库/主题问答证据不足时不应编造。",
                "page_number": 4,
                "color": "#22c55e",
            },
        ],
        "report": """# 阅读报告

## 1. 基础信息
- Demo 样本，用于验收 RAG、证据引用和报告 Markdown 预览。

## 2. 一句话结论
- 这篇样本文献强调 RAG 回答必须保留证据边界。

## 3. 后续行动
- 用“material sufficiency gate”检索知识库，并检查引用证据是否能定位到论文。
""",
    },
    {
        "key": "pdf-annotation-ui",
        "title": "Robust PDF Annotation Interfaces for Research Reading",
        "authors": ["Grace Hopper", "Lin Wang"],
        "year": "2025",
        "doi": "10.9999/demo.pdf-ui",
        "arxiv_id": "2509.02002v2",
        "venue": "UIST Demo Track",
        "read_status": "skimming",
        "tags": ["PDF", "Annotation", "UI", "验收样本"],
        "collections": [DEMO_COLLECTION, "阅读器体验"],
        "abstract": (
            "This demo paper focuses on PDF annotation user interfaces, color visibility, page navigation, "
            "markdown reports, and responsive reader layouts."
        ),
        "parsed_text": """
Abstract
Researchers need PDF readers that keep annotations visible and reports readable. This fixture covers color palettes, custom highlight colors, and narrow workspace layouts.

Introduction
PDF reading tools often fail when sidebars become crowded. A tabbed workspace and collapsible panels give the reader more room while preserving navigation.

Method
The interface groups page controls, zoom controls, search controls, document actions, annotation actions, and report actions into separate tool zones. Highlight color presets must always be visible, and the custom color button should be visually distinct.

Results
The smoke test checks single page mode, continuous scroll mode, thumbnails, bookmarks, search highlights, rotation, focus mode, and markdown preview dialogs.

Discussion
Dense academic workflows require compact typography, clear empty states, and a consistent visual language.

Conclusion
Reading interfaces become more reliable when visual hierarchy and state feedback are treated as first-class features.
""".strip(),
        "annotations": [
            {
                "text": "Highlight color presets must always be visible",
                "translation": "预设高亮颜色必须始终可见",
                "note": "验收：颜色按钮不应只在 hover 时显示。",
                "page_number": 3,
                "color": "#ef4444",
            },
            {
                "text": "markdown preview dialogs",
                "translation": "Markdown 预览弹窗",
                "note": "验收：报告内容应渲染成可读 Markdown，而不是源码。",
                "page_number": 4,
                "color": "#3b82f6",
            },
        ],
        "report": """# 阅读报告

## 1. 基础信息
- Demo 样本，用于验收 PDF 阅读器、批注色板、报告预览和 UI 响应式。

## 2. 一句话结论
- 阅读器体验的关键是空间组织、颜色可见性和明确状态反馈。

## 3. 后续行动
- 在 1440、1366、1024、768 宽度下逐项检查阅读区。
""",
    },
    {
        "key": "arxiv-discovery",
        "title": "Tracking New arXiv Papers with Persistent Candidate Pools",
        "authors": ["Alan Turing", "Mei Zhang"],
        "year": "2026",
        "doi": "10.9999/demo.discovery",
        "arxiv_id": "2606.03003v1",
        "venue": "arXiv cs.CL",
        "read_status": "unread",
        "tags": ["arXiv", "Discovery", "Candidate Pool", "验收样本"],
        "collections": [DEMO_COLLECTION, "论文发现"],
        "abstract": (
            "This demo paper describes saved discovery profiles, arXiv refresh workflows, persistent candidate pools, "
            "candidate notes, and import-to-knowledge processing."
        ),
        "parsed_text": """
Abstract
External discovery should not be a one-off search. Saved research profiles allow a researcher to refresh new arXiv papers and keep a persistent candidate pool.

Introduction
Paper discovery is useful only when candidates can be tracked, ignored, saved, imported, and revisited with notes.

Method
The system stores discovery profiles with query, source, arXiv category, year filters, PDF filters, open-access filters, and sort order. Candidate keys prefer DOI, then arXiv id, then external id, then normalized title.

Evaluation
The acceptance test creates saved, ignored, new, and imported candidates. Refreshing the same profile must not reset saved or ignored status.

Conclusion
Persistent candidate pools make arXiv tracking sustainable for long-running research projects.
""".strip(),
        "annotations": [
            {
                "text": "Candidate keys prefer DOI, then arXiv id",
                "translation": "候选去重优先 DOI，其次 arXiv ID",
                "note": "验收：重复刷新不应制造重复候选。",
                "page_number": 3,
                "color": "#a855f7",
            }
        ],
        "report": """# 阅读报告

## 1. 基础信息
- Demo 样本，用于验收外部论文发现、候选池、状态持久化和导入后入知识库。

## 2. 一句话结论
- 候选池要保护用户状态，刷新只更新候选字段和 lastSeenAt。

## 3. 后续行动
- 保存一个 cs.CL 方向，刷新候选后测试收藏、忽略、导入和备注。
""",
    },
]


DEMO_CANDIDATES: list[dict[str, Any]] = [
    {
        "status": "new",
        "note": "新候选：用于验收收藏/忽略/备注。",
        "source": "arxiv",
        "external_id": "2606.04004v1",
        "title": "Fresh Agent Papers for Long Context Review",
        "authors": ["Demo Author"],
        "year": "2026",
        "doi": None,
        "arxiv_id": "2606.04004v1",
        "venue": "cs.CL",
        "abstract": "A fresh arXiv candidate used for candidate pool smoke testing.",
        "url": "https://arxiv.org/abs/2606.04004v1",
        "pdf_url": "https://arxiv.org/pdf/2606.04004v1",
        "citation_count": 0,
        "is_open_access": True,
        "submitted_at": "2026-06-15T08:00:00Z",
        "categories": ["cs.CL", "cs.AI"],
        "pdf_status": "available",
    },
    {
        "status": "saved",
        "note": "已收藏候选：再次刷新不应变回新候选。",
        "source": "semantic_scholar",
        "external_id": "DEMO-S2-001",
        "title": "Evaluation Protocols for Evidence-Grounded RAG",
        "authors": ["Citation Demo"],
        "year": "2025",
        "doi": "10.9999/demo.saved-candidate",
        "arxiv_id": None,
        "venue": "Demo Journal",
        "abstract": "A saved candidate for validating candidate status filters.",
        "url": "https://example.invalid/demo-saved",
        "pdf_url": "",
        "citation_count": 42,
        "is_open_access": False,
        "submitted_at": "2025-12-02T00:00:00Z",
        "categories": ["cs.IR"],
        "pdf_status": "missing",
    },
    {
        "status": "ignored",
        "note": "已忽略候选：隐藏忽略时不应显示。",
        "source": "crossref",
        "external_id": "10.9999/demo.ignored-candidate",
        "title": "A Marginally Related Retrieval Paper",
        "authors": ["Filter Demo"],
        "year": "2024",
        "doi": "10.9999/demo.ignored-candidate",
        "arxiv_id": None,
        "venue": "Crossref Demo",
        "abstract": "An ignored candidate for hideIgnored acceptance testing.",
        "url": "https://doi.org/10.9999/demo.ignored-candidate",
        "pdf_url": "https://example.invalid/no-access.pdf",
        "citation_count": 5,
        "is_open_access": False,
        "submitted_at": "2024-05-10T00:00:00Z",
        "categories": [],
        "pdf_status": "unauthorized",
    },
]


def seed_demo_data(reset: bool = False) -> dict[str, Any]:
    init_db()
    data_dir = get_data_dir()
    pdf_dir = data_dir / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    now = now_iso()

    with connect() as conn:
        if reset:
            _delete_existing_demo_data(conn)

        paper_ids: list[int] = []
        for paper in DEMO_PAPERS:
            paper_id = _upsert_demo_paper(conn, paper, pdf_dir, now)
            paper_ids.append(paper_id)

        topic_id = _upsert_demo_topic(conn, paper_ids, now)
        profile_id = _upsert_demo_discovery_profile(conn, now)
        candidate_ids = [_upsert_demo_candidate(conn, profile_id, candidate, now) for candidate in DEMO_CANDIDATES]
        _mark_imported_demo_candidate(conn, profile_id, paper_ids[-1], now)
        chunk_count = _rebuild_demo_knowledge_chunks(conn, paper_ids, now)
        record_sync_run(
            conn,
            DEMO_SOURCE,
            "seed-demo-data",
            {
                "papers": len(paper_ids),
                "topicId": topic_id,
                "profileId": profile_id,
                "candidates": len(candidate_ids) + 1,
                "knowledgeChunks": chunk_count,
                "reset": reset,
            },
            status="success",
            message="本地演示/验收数据已写入。",
        )

    return {
        "papers": len(paper_ids),
        "topicId": topic_id,
        "profileId": profile_id,
        "candidates": len(candidate_ids) + 1,
        "knowledgeChunks": chunk_count,
        "dataDir": str(data_dir),
        "reset": reset,
    }


def _delete_existing_demo_data(conn: Any) -> None:
    paper_rows = conn.execute("SELECT id FROM papers WHERE source = ?", (DEMO_SOURCE,)).fetchall()
    paper_ids = [int(row["id"]) for row in paper_rows]
    conn.execute("DELETE FROM discovery_profiles WHERE name LIKE 'Demo %'")
    conn.execute("DELETE FROM research_topics WHERE name = 'Demo RAG 与论文发现验收主题'")
    if paper_ids:
        placeholders = ",".join("?" for _ in paper_ids)
        conn.execute(f"DELETE FROM papers WHERE id IN ({placeholders})", paper_ids)


def _upsert_demo_paper(conn: Any, paper: dict[str, Any], pdf_dir: Path, now: str) -> int:
    external_key = f"demo:{paper['key']}"
    authors = [{"name": name, "role": "author"} for name in paper["authors"]]
    existing = conn.execute("SELECT id FROM papers WHERE source = ? AND external_key = ?", (DEMO_SOURCE, external_key)).fetchone()
    values = (
        paper["title"],
        json_dump(authors),
        paper["year"],
        paper["doi"],
        paper["arxiv_id"],
        paper["venue"],
        paper["abstract"],
        DEMO_SOURCE,
        external_key,
        None,
        paper["read_status"],
        now,
    )
    if existing:
        paper_id = int(existing["id"])
        conn.execute(
            """
            UPDATE papers
            SET title = ?, authors_json = ?, year = ?, doi = ?, arxiv_id = ?, venue = ?,
                abstract = ?, source = ?, external_key = ?, zotero_key = ?, read_status = ?, updated_at = ?
            WHERE id = ?
            """,
            (*values, paper_id),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO papers(
                title, authors_json, year, doi, arxiv_id, venue, abstract,
                source, external_key, zotero_key, read_status, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*values, now),
        )
        paper_id = int(cursor.lastrowid)

    replace_tags(conn, paper_id, paper["tags"], DEMO_SOURCE)
    replace_collections(conn, paper_id, paper["collections"], DEMO_SOURCE)
    file_id = _upsert_demo_file(conn, paper_id, paper, pdf_dir, now)
    _replace_demo_sections(conn, paper_id, file_id, paper["parsed_text"], now)
    _replace_demo_annotations(conn, paper_id, file_id, paper["annotations"], now)
    _upsert_demo_report(conn, paper_id, paper["report"], now)
    return paper_id


def _upsert_demo_file(conn: Any, paper_id: int, paper: dict[str, Any], pdf_dir: Path, now: str) -> int:
    pdf_path = pdf_dir / f"demo-{paper['key']}.pdf"
    pdf_path.write_bytes(_demo_pdf_bytes(paper["title"], paper["parsed_text"]))
    pdf_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    original_name = f"demo-{paper['key']}.pdf"
    existing = conn.execute("SELECT id FROM paper_files WHERE paper_id = ? AND source = ? AND original_name = ?", (paper_id, DEMO_SOURCE, original_name)).fetchone()
    values = (
        paper_id,
        str(pdf_path),
        original_name,
        "application/pdf",
        pdf_hash,
        5,
        DEMO_SOURCE,
        "parsed",
        paper["parsed_text"],
        now,
    )
    if existing:
        file_id = int(existing["id"])
        conn.execute(
            """
            UPDATE paper_files
            SET path = ?, mime_type = ?, file_hash = ?, page_count = ?, parse_status = ?,
                parsed_text = ?, updated_at = ?
            WHERE id = ?
            """,
            (str(pdf_path), "application/pdf", pdf_hash, 5, "parsed", paper["parsed_text"], now, file_id),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO paper_files(
                paper_id, path, original_name, mime_type, file_hash, page_count,
                source, parse_status, parsed_text, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*values, now),
        )
        file_id = int(cursor.lastrowid)
    return file_id


def _replace_demo_sections(conn: Any, paper_id: int, file_id: int, text: str, now: str) -> None:
    conn.execute("DELETE FROM paper_sections WHERE paper_id = ? AND source = ?", (paper_id, DEMO_SOURCE))
    raw_sections = _split_demo_sections(text)
    for index, section in enumerate(raw_sections, start=1):
        conn.execute(
            """
            INSERT INTO paper_sections(
                paper_id, file_id, title, level, section_order, page_start, page_end,
                text, source, created_at, updated_at
            ) VALUES(?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                paper_id,
                file_id,
                section["title"],
                index,
                min(index, 5),
                min(index + 1, 5),
                section["text"],
                DEMO_SOURCE,
                now,
                now,
            ),
        )


def _split_demo_sections(text: str) -> list[dict[str, str]]:
    titles = {"Abstract", "Introduction", "Method", "Experiments", "Evaluation", "Results", "Discussion", "Limitations", "Conclusion"}
    sections: list[dict[str, str]] = []
    current_title = "正文"
    current_lines: list[str] = []
    for raw_line in str(text).splitlines():
        line = raw_line.strip()
        if line in titles:
            if current_lines:
                sections.append({"title": current_title, "text": "\n".join(current_lines).strip()})
            current_title = line
            current_lines = []
        elif line:
            current_lines.append(line)
    if current_lines:
        sections.append({"title": current_title, "text": "\n".join(current_lines).strip()})
    return sections or [{"title": "正文", "text": text.strip()}]


def _replace_demo_annotations(conn: Any, paper_id: int, file_id: int, annotations: list[dict[str, Any]], now: str) -> None:
    conn.execute("DELETE FROM annotations WHERE paper_id = ? AND source = ?", (paper_id, DEMO_SOURCE))
    for index, annotation in enumerate(annotations, start=1):
        external_key = f"{DEMO_SOURCE}:{paper_id}:{index}"
        position = {
            "schema": "pdf-text-selection-v1",
            "pageNumber": annotation["page_number"],
            "rects": [{"left": 0.18, "top": 0.22 + index * 0.04, "width": 0.42, "height": 0.026}],
        }
        conn.execute(
            """
            INSERT INTO annotations(
                paper_id, file_id, text, translation, note, page_number, color,
                position_json, source, external_key, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                paper_id,
                file_id,
                annotation["text"],
                annotation.get("translation"),
                annotation.get("note"),
                annotation.get("page_number"),
                annotation.get("color") or "#facc15",
                json_dump(position),
                DEMO_SOURCE,
                external_key,
                now,
                now,
            ),
        )


def _upsert_demo_report(conn: Any, paper_id: int, content: str, now: str) -> None:
    conn.execute(
        """
        INSERT INTO reading_reports(paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at)
        VALUES(?, 'reading_report', ?, 'manual-demo', NULL, 'draft', NULL, ?, ?)
        ON CONFLICT(paper_id, kind) DO UPDATE SET
            content = excluded.content,
            provider = excluded.provider,
            model = excluded.model,
            status = excluded.status,
            finalized_at = excluded.finalized_at,
            updated_at = excluded.updated_at
        """,
        (paper_id, content, now, now),
    )


def _upsert_demo_topic(conn: Any, paper_ids: list[int], now: str) -> int:
    row = conn.execute("SELECT id FROM research_topics WHERE name = 'Demo RAG 与论文发现验收主题'").fetchone()
    if row:
        topic_id = int(row["id"])
        conn.execute(
            """
            UPDATE research_topics
            SET description = ?, query = ?, color = ?, summary = ?, summary_provider = 'manual-demo',
                summary_model = NULL, summary_updated_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (_demo_topic_description(), "material sufficiency candidate pool highlight color", "#287a68", _demo_topic_summary(), now, now, topic_id),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO research_topics(
                name, description, query, color, summary, summary_provider,
                summary_model, summary_updated_at, created_at, updated_at
            ) VALUES('Demo RAG 与论文发现验收主题', ?, ?, '#287a68', ?, 'manual-demo', NULL, ?, ?, ?)
            """,
            (_demo_topic_description(), "material sufficiency candidate pool highlight color", _demo_topic_summary(), now, now, now),
        )
        topic_id = int(cursor.lastrowid)
    for paper_id in paper_ids:
        conn.execute(
            """
            INSERT INTO research_topic_papers(topic_id, paper_id, note, added_at, updated_at)
            VALUES(?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, paper_id) DO UPDATE SET
                note = excluded.note,
                updated_at = excluded.updated_at
            """,
            (topic_id, paper_id, "Demo 验收：主题内检索/问答/摘要应只使用这些论文。", now, now),
        )
    return topic_id


def _demo_topic_description() -> str:
    return "用于测试研究主题、主题内知识检索、主题问答和主题摘要的本地演示数据。"


def _demo_topic_summary() -> str:
    return """## 主题概览
这个主题覆盖 RAG 证据边界、PDF 阅读 UI 和 arXiv 候选池三个验收场景。

## 核心问题
- 如何从外部发现候选进入本地知识库？
- 如何保证问答回答有证据引用？
- 如何让 PDF 阅读器在不同宽度下仍然可用？

## 下一步阅读计划
- 先验收候选池，再验收知识库检索，最后验收主题问答。
"""


def _upsert_demo_discovery_profile(conn: Any, now: str) -> int:
    row = conn.execute("SELECT id FROM discovery_profiles WHERE name = 'Demo arXiv cs.CL 追踪'").fetchone()
    values = ("Demo arXiv cs.CL 追踪", "agentic rag evidence", "arxiv", "cs.CL", 2024, 2026, 1, 1, "submitted-desc", now, now, now)
    if row:
        profile_id = int(row["id"])
        conn.execute(
            """
            UPDATE discovery_profiles
            SET query = ?, source = ?, arxiv_category = ?, year_from = ?, year_to = ?, only_open_access = ?,
                only_with_pdf = ?, sort = ?, last_refreshed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (values[1], values[2], values[3], values[4], values[5], values[6], values[7], values[8], now, now, profile_id),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO discovery_profiles(
                name, query, source, arxiv_category, year_from, year_to,
                only_open_access, only_with_pdf, sort, last_refreshed_at, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        profile_id = int(cursor.lastrowid)
    return profile_id


def _upsert_demo_candidate(conn: Any, profile_id: int, candidate: dict[str, Any], now: str) -> int:
    candidate_key = _demo_candidate_key(candidate)
    row = conn.execute("SELECT id FROM discovery_candidates WHERE profile_id = ? AND candidate_key = ?", (profile_id, candidate_key)).fetchone()
    values = (
        profile_id,
        candidate_key,
        candidate["source"],
        candidate["external_id"],
        candidate["title"],
        json_dump([{"name": name, "role": "author"} for name in candidate["authors"]]),
        candidate["year"],
        candidate["doi"],
        candidate["arxiv_id"],
        candidate["venue"],
        candidate["abstract"],
        candidate["url"],
        candidate["pdf_url"],
        candidate["pdf_status"],
        now,
        _pdf_status_message(candidate["pdf_status"]),
        200 if candidate["pdf_status"] == "available" else None,
        "application/pdf" if candidate["pdf_status"] == "available" else None,
        1024 if candidate["pdf_status"] == "available" else None,
        candidate["citation_count"],
        int(bool(candidate["is_open_access"])),
        candidate["submitted_at"],
        now,
        json_dump(candidate["categories"]),
        candidate["status"],
        candidate["note"],
        None,
        now,
        now,
        now,
        now,
    )
    if row:
        candidate_id = int(row["id"])
        conn.execute(
            """
            UPDATE discovery_candidates
            SET source = ?, external_id = ?, title = ?, authors_json = ?, year = ?, doi = ?,
                arxiv_id = ?, venue = ?, abstract = ?, url = ?, pdf_url = ?, pdf_status = ?,
                pdf_checked_at = ?, pdf_error = ?, pdf_http_status = ?, pdf_content_type = ?,
                pdf_content_length = ?, citation_count = ?, is_open_access = ?, submitted_at = ?,
                candidate_updated_at = ?, categories_json = ?, status = ?, note = ?,
                paper_id = ?, last_seen_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (*values[2:27], now, now, candidate_id),
        )
    else:
        cursor = conn.execute(
            """
            INSERT INTO discovery_candidates(
                profile_id, candidate_key, source, external_id, title, authors_json, year, doi,
                arxiv_id, venue, abstract, url, pdf_url, pdf_status, pdf_checked_at, pdf_error,
                pdf_http_status, pdf_content_type, pdf_content_length, citation_count,
                is_open_access, submitted_at, candidate_updated_at, categories_json, status,
                note, paper_id, first_seen_at, last_seen_at, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        candidate_id = int(cursor.lastrowid)
    return candidate_id


def _mark_imported_demo_candidate(conn: Any, profile_id: int, paper_id: int, now: str) -> None:
    paper = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
    candidate = {
        "status": "imported",
        "note": "已导入候选：应显示打开论文入口。",
        "source": "arxiv",
        "external_id": paper["arxiv_id"],
        "title": paper["title"],
        "authors": [author.get("name") for author in __import__("json").loads(paper["authors_json"])],
        "year": paper["year"],
        "doi": paper["doi"],
        "arxiv_id": paper["arxiv_id"],
        "venue": paper["venue"],
        "abstract": paper["abstract"],
        "url": f"https://arxiv.org/abs/{paper['arxiv_id']}",
        "pdf_url": f"https://arxiv.org/pdf/{paper['arxiv_id']}",
        "citation_count": 2,
        "is_open_access": True,
        "submitted_at": "2026-06-10T00:00:00Z",
        "categories": ["cs.CL"],
        "pdf_status": "available",
    }
    candidate_id = _upsert_demo_candidate(conn, profile_id, candidate, now)
    conn.execute("UPDATE discovery_candidates SET status = 'imported', paper_id = ?, updated_at = ? WHERE id = ?", (paper_id, now, candidate_id))


def _demo_candidate_key(candidate: dict[str, Any]) -> str:
    if candidate.get("doi"):
        return f"doi:{str(candidate['doi']).casefold()}"
    if candidate.get("arxiv_id"):
        return f"arxiv:{str(candidate['arxiv_id']).casefold()}"
    if candidate.get("external_id"):
        return f"{candidate['source']}:{str(candidate['external_id']).casefold()}"
    return f"title:{'-'.join(str(candidate['title']).casefold().split())}"


def _pdf_status_message(status: str) -> str:
    return {
        "available": "PDF 链接可访问。",
        "missing": "候选没有提供 PDF 链接。",
        "unauthorized": "PDF 需要权限或被拒绝访问。",
    }.get(status, "PDF 状态待确认。")


def _rebuild_demo_knowledge_chunks(conn: Any, paper_ids: list[int], now: str) -> int:
    for paper_id in paper_ids:
        conn.execute("DELETE FROM knowledge_chunks WHERE paper_id = ?", (paper_id,))
        _insert_demo_metadata_chunk(conn, paper_id, now)
        _insert_demo_file_chunks(conn, paper_id, now)
        _insert_demo_section_chunks(conn, paper_id, now)
        _insert_demo_annotation_chunks(conn, paper_id, now)
        _insert_demo_report_chunks(conn, paper_id, now)
    row = conn.execute("SELECT COUNT(*) AS count FROM knowledge_chunks WHERE paper_id IN (%s)" % ",".join("?" for _ in paper_ids), paper_ids).fetchone()
    from .main import _knowledge_source_signature

    upsert_setting(conn, "knowledge_chunks_signature", _knowledge_source_signature(conn))
    return int(row["count"] or 0)


def _insert_demo_metadata_chunk(conn: Any, paper_id: int, now: str) -> None:
    row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
    tags = [tag["name"] for tag in conn.execute("SELECT t.name FROM paper_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.paper_id = ?", (paper_id,)).fetchall()]
    content = "\n".join([row["title"], row["authors_json"], row["venue"] or "", row["abstract"] or "", " ".join(tags)])
    _insert_demo_chunk(conn, paper_id, "metadata", paper_id, 0, None, None, row["title"], content, {"tags": tags}, now)


def _insert_demo_file_chunks(conn: Any, paper_id: int, now: str) -> None:
    rows = conn.execute("SELECT * FROM paper_files WHERE paper_id = ? AND source = ?", (paper_id, DEMO_SOURCE)).fetchall()
    for row in rows:
        _insert_demo_chunk(
            conn,
            paper_id,
            "text",
            int(row["id"]),
            0,
            int(row["id"]),
            1,
            row["original_name"],
            row["parsed_text"] or "",
            {"fileName": row["original_name"], "parseStatus": row["parse_status"]},
            now,
        )


def _insert_demo_section_chunks(conn: Any, paper_id: int, now: str) -> None:
    rows = conn.execute("SELECT * FROM paper_sections WHERE paper_id = ? AND source = ? ORDER BY section_order", (paper_id, DEMO_SOURCE)).fetchall()
    for row in rows:
        _insert_demo_chunk(
            conn,
            paper_id,
            "section",
            int(row["id"]),
            0,
            row["file_id"],
            row["page_start"],
            row["title"],
            f"{row['title']}\n\n{row['text']}",
            {"pageStart": row["page_start"], "pageEnd": row["page_end"], "source": DEMO_SOURCE},
            now,
        )


def _insert_demo_annotation_chunks(conn: Any, paper_id: int, now: str) -> None:
    rows = conn.execute("SELECT * FROM annotations WHERE paper_id = ? AND source = ?", (paper_id, DEMO_SOURCE)).fetchall()
    for row in rows:
        content = "\n".join(value for value in [row["text"], row["translation"], row["note"]] if value)
        _insert_demo_chunk(conn, paper_id, "annotation", int(row["id"]), 0, row["file_id"], row["page_number"], "Annotation", content, {"color": row["color"]}, now)


def _insert_demo_report_chunks(conn: Any, paper_id: int, now: str) -> None:
    rows = conn.execute("SELECT * FROM reading_reports WHERE paper_id = ? AND provider = 'manual-demo'", (paper_id,)).fetchall()
    for row in rows:
        _insert_demo_chunk(conn, paper_id, "report", int(row["id"]), 0, None, None, "阅读报告", row["content"], {"kind": row["kind"], "status": row["status"]}, now)


def _insert_demo_chunk(
    conn: Any,
    paper_id: int,
    source_type: str,
    source_id: int,
    chunk_index: int,
    file_id: int | None,
    page_number: int | None,
    title: str,
    content: str,
    metadata: dict[str, Any],
    now: str,
) -> None:
    normalized = "\n".join(line.strip() for line in str(content or "").splitlines() if line.strip())
    if not normalized:
        return
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    conn.execute(
        """
        INSERT INTO knowledge_chunks(
            paper_id, source_type, source_id, chunk_index, file_id, page_number,
            title, content, content_hash, metadata_json, source_updated_at, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(paper_id, source_type, source_id, chunk_index) DO UPDATE SET
            file_id = excluded.file_id,
            page_number = excluded.page_number,
            title = excluded.title,
            content = excluded.content,
            content_hash = excluded.content_hash,
            metadata_json = excluded.metadata_json,
            source_updated_at = excluded.source_updated_at,
            updated_at = excluded.updated_at
        """,
        (paper_id, source_type, source_id, chunk_index, file_id, page_number, title, normalized, digest, json_dump(metadata), now, now, now),
    )


def _demo_pdf_bytes(title: str, parsed_text: str) -> bytes:
    try:
        import fitz  # type: ignore

        doc = fitz.open()
        sections = _split_demo_sections(parsed_text)
        for index in range(5):
            page = doc.new_page(width=612, height=792)
            section = sections[index % len(sections)]
            header = f"{title}\nDemo acceptance PDF - page {index + 1}"
            body = f"{section['title']}\n\n{section['text']}"
            page.insert_textbox(fitz.Rect(72, 54, 540, 112), header, fontsize=12, fontname="helv", color=(0.1, 0.1, 0.1))
            page.insert_textbox(fitz.Rect(72, 130, 540, 720), body, fontsize=10, fontname="helv", color=(0.15, 0.15, 0.15))
        data = doc.tobytes()
        doc.close()
        return data
    except Exception:
        return _minimal_pdf_bytes(title)


def _minimal_pdf_bytes(title: str) -> bytes:
    safe_title = "".join(ch if 32 <= ord(ch) < 127 and ch not in "\\()" else " " for ch in title)[:80]
    stream = f"BT /F1 16 Tf 72 720 Td ({safe_title}) Tj ET".encode("ascii", "replace")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"5 0 obj << /Length " + str(len(stream)).encode("ascii") + b" >> stream\n" + stream + b"\nendstream endobj\n",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(output))
        output.extend(obj)
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed local demo data for AiReadLab acceptance testing.")
    parser.add_argument("--reset", action="store_true", help="Remove previous demo-fixture records before seeding.")
    args = parser.parse_args()
    result = seed_demo_data(reset=args.reset)
    print(
        "Demo data ready: "
        f"papers={result['papers']}, candidates={result['candidates']}, "
        f"knowledgeChunks={result['knowledgeChunks']}, dataDir={result['dataDir']}"
    )


if __name__ == "__main__":
    main()
