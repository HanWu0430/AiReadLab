from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ...database import connect
from ...rag import merge_paper_context_results, rrf_fuse_multi_query_results
from .registry import ToolContext, ToolRegistry, ToolResult, ToolSpec


_PAGE_MARKER_RE = re.compile(r"\[Page\s+(\d+)\]\s*", flags=re.IGNORECASE)


def _resolve_target_paper_id(ctx: ToolContext, args: dict[str, Any]) -> int | None:
    raw = args.get("paper_id") or args.get("paperId")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    if ctx.scope_type == "paper" and ctx.scope_id:
        return int(ctx.scope_id)
    ep = ctx.ephemeral_context.get("paperId")
    if ep is not None:
        try:
            return int(ep)
        except (TypeError, ValueError):
            pass
    return None


def _split_parsed_pages(parsed_text: str) -> dict[int, str]:
    text = (parsed_text or "").strip()
    if not text:
        return {}
    matches = list(_PAGE_MARKER_RE.finditer(text))
    if not matches:
        return {1: text}
    pages: dict[int, str] = {}
    for idx, match in enumerate(matches):
        page_num = int(match.group(1))
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        if body:
            pages[page_num] = body
    return pages


def _select_paper_file(paper: dict[str, Any], file_id: int | None = None) -> dict[str, Any] | None:
    files = paper.get("files") or []
    if not files:
        return None
    if file_id is not None:
        for item in files:
            if int(item.get("id") or 0) == int(file_id):
                return item
    # Prefer parsed files first
    for item in files:
        if (item.get("parsed_text") or "").strip():
            return item
    return files[0]


def _paper_has_parsed_text(paper: dict[str, Any]) -> bool:
    return any((item.get("parsed_text") or "").strip() for item in (paper.get("files") or []))


def _is_remote_file_path(path_value: str) -> bool:
    return "://" in path_value


def _has_parseable_local_file(paper: dict[str, Any]) -> bool:
    for item in paper.get("files") or []:
        if (item.get("parsed_text") or "").strip():
            continue
        raw_path = str(item.get("path") or "").strip()
        if not raw_path or _is_remote_file_path(raw_path):
            continue
        status = str(item.get("parse_status") or "").strip().lower()
        if status in {"missing", "failed"}:
            continue
        if Path(raw_path).is_file():
            return True
    return False


def _ensure_paper_parsed_if_local(ctx: ToolContext, paper_id: int, paper: dict[str, Any]) -> dict[str, Any]:
    """If a paper has an unparsed local PDF on disk, parse it once on demand in this turn."""
    if _paper_has_parsed_text(paper):
        return paper
    if paper_id in ctx.auto_parsed_paper_ids:
        return paper
    if not _has_parseable_local_file(paper):
        return paper
    ctx.auto_parsed_paper_ids.add(paper_id)
    from backend.app import main as main_app

    try:
        refreshed = main_app._parse_paper_impl(paper_id)
        if isinstance(refreshed, dict) and refreshed.get("id"):
            return refreshed
    except Exception:
        pass
    return paper


def _describe_unparsed_reason(paper: dict[str, Any]) -> tuple[str, str]:
    files = paper.get("files") or []
    if not files:
        return "no_pdf", "当前论文尚未关联本地 PDF 文件"
    statuses = {str(f.get("parse_status") or "").strip().lower() for f in files}
    has_local_existing = any(
        (str(f.get("path") or "").strip() and not _is_remote_file_path(str(f.get("path") or "")) and Path(str(f.get("path"))).is_file())
        for f in files
    )
    if has_local_existing:
        return "no_extractable_text", "当前论文的本地 PDF 暂无可提取的正文文本（可能是纯扫描版或暂未完成解析）"
    if "remote" in statuses:
        return "remote_not_downloaded", "当前论文的 PDF 仍在云端（未下载到本地），尚未解析正文"
    if "missing" in statuses:
        return "file_missing", "当前论文关联的本地 PDF 文件已丢失"
    return "pending_parse", "当前论文尚未解析 PDF 正文"


async def _handle_get_paper_outline(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    paper_id = _resolve_target_paper_id(ctx, args)
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="请指定要查询的 paper_id，或在论文会话中调用。")
    try:
        paper = main_app.get_paper(paper_id)
    except Exception as exc:
        return ToolResult(ok=False, summary=f"未找到论文 #{paper_id}", content=f"无法加载论文 #{paper_id}：{exc}")

    paper = _ensure_paper_parsed_if_local(ctx, paper_id, paper)

    files = paper.get("files") or []
    sections = paper.get("sections") or []
    annotations = paper.get("annotations") or []
    reports = paper.get("reports") or {}

    file_summaries = []
    for f in files:
        parsed_pages = _split_parsed_pages(f.get("parsed_text") or "")
        file_summaries.append(
            {
                "fileId": f.get("id"),
                "name": f.get("original_name") or Path(f.get("path") or "").name or "PDF",
                "pageCount": f.get("page_count") or len(parsed_pages) or None,
                "parsedPages": len(parsed_pages),
                "parseStatus": f.get("parse_status"),
            }
        )

    section_summaries = [
        {
            "sectionId": s.get("id"),
            "order": s.get("order"),
            "title": s.get("title"),
            "pageStart": s.get("pageStart"),
            "pageEnd": s.get("pageEnd"),
            "chars": len(str(s.get("text") or "")),
        }
        for s in sections[:60]
    ]

    has_parsed_text = any(item["parsedPages"] > 0 for item in file_summaries)
    has_sections = len(section_summaries) > 0
    reading_guidance: str | None = None
    if not has_parsed_text:
        _, reason_text = _describe_unparsed_reason(paper)
        reading_guidance = (
            f"{reason_text}。请勿继续调用 `read_paper_pages` 或 `read_paper_section`；"
            "请直接基于摘要、批注、已有报告或知识库证据作答，涉及正文细节处明确标注“材料不足”，并提示用户先下载或解析 PDF。"
        )
    elif not has_sections:
        reading_guidance = "已解析 PDF 正文页码但暂无结构化章节，请直接按页码调用 `read_paper_pages`，勿调用 `read_paper_section`。"

    data = {
        "paperId": paper.get("id"),
        "title": paper.get("title"),
        "authors": [a.get("name") for a in (paper.get("authors") or []) if a.get("name")][:12],
        "year": paper.get("year"),
        "venue": paper.get("venue"),
        "doi": paper.get("doi"),
        "arxivId": paper.get("arxiv_id"),
        "readStatus": paper.get("read_status"),
        "tags": paper.get("tags") or [],
        "collections": paper.get("collections") or [],
        "abstract": (paper.get("abstract") or "")[:2000],
        "hasParsedText": has_parsed_text,
        "hasSections": has_sections,
        "readingGuidance": reading_guidance,
        "files": file_summaries,
        "sections": section_summaries,
        "annotationCount": len(annotations),
        "availableReports": sorted(reports.keys()),
    }
    citation = {
        "paperId": paper.get("id"),
        "paperTitle": paper.get("title") or f"文献 #{paper_id}",
        "sourceType": "metadata",
        "title": "论文大纲与元数据",
        "snippet": (paper.get("abstract") or paper.get("title") or "")[:200],
    }
    status_note = "" if has_parsed_text else "（PDF 正文尚未解析）"
    return ToolResult(
        ok=True,
        summary=f"获取论文大纲：{len(section_summaries)} 个章节，{len(annotations)} 条批注{status_note}",
        content=json.dumps(data, ensure_ascii=False, indent=2),
        data=data,
        citations=[citation],
    )


async def _handle_read_paper_pages(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    paper_id = _resolve_target_paper_id(ctx, args)
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="请指定 paper_id。")
    try:
        paper = main_app.get_paper(paper_id)
    except Exception as exc:
        return ToolResult(ok=False, summary=f"未找到论文 #{paper_id}", content=f"无法加载论文 #{paper_id}：{exc}")

    paper = _ensure_paper_parsed_if_local(ctx, paper_id, paper)

    file_id = args.get("file_id") or ctx.ephemeral_context.get("fileId")
    target_file = _select_paper_file(paper, int(file_id) if file_id else None)
    if not target_file or not (target_file.get("parsed_text") or "").strip():
        reason_code, reason_text = _describe_unparsed_reason(paper)
        return ToolResult(
            ok=True,
            summary="PDF 正文尚未解析（暂无可读页码）",
            content=(
                f"材料不足：{reason_text}，无法按页读取正文。"
                "请勿继续调用 `read_paper_pages` 或 `read_paper_section`；"
                "请基于已有摘要、批注或知识库证据作答，并提示用户先下载/解析 PDF。"
            ),
            data={"paperId": paper_id, "available": False, "reason": reason_code},
        )

    pages_map = _split_parsed_pages(target_file.get("parsed_text") or "")
    if not pages_map:
        return ToolResult(
            ok=True,
            summary="PDF 正文为空（暂无可读页码）",
            content="材料不足：PDF 解析结果为空，请勿重复按页读取；请提示用户重新解析 PDF。",
            data={"paperId": paper_id, "available": False, "reason": "empty_parsed_text"},
        )

    min_page = min(pages_map.keys())
    max_page = max(pages_map.keys())
    try:
        start_page = max(min_page, int(args.get("start_page") or 1))
    except (TypeError, ValueError):
        start_page = min_page
    try:
        raw_end = int(args.get("end_page") or start_page)
    except (TypeError, ValueError):
        raw_end = start_page
    # Limit to at most 4 pages per tool call to protect context window
    end_page = min(max_page, max(start_page, min(raw_end, start_page + 3)))

    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    total_chars = 0
    char_budget = 14_000
    read_pages: list[int] = []
    file_name = target_file.get("original_name") or Path(target_file.get("path") or "").name or "PDF"

    for p in range(start_page, end_page + 1):
        body = pages_map.get(p)
        if not body:
            continue
        remaining = char_budget - total_chars
        if remaining <= 200:
            parts.append(f"[注：第 {p} 页起超出单次读取字符上限，请分批读取后续页码]")
            break
        snippet_text = body[:remaining]
        truncated_note = "\n...[本页内容因长度限制截断]" if len(body) > remaining else ""
        parts.append(f"=== 第 {p} 页 ===\n{snippet_text}{truncated_note}")
        total_chars += len(snippet_text)
        read_pages.append(p)
        citations.append(
            {
                "paperId": paper_id,
                "paperTitle": paper.get("title") or f"文献 #{paper_id}",
                "sourceType": "text",
                "fileId": target_file.get("id"),
                "fileName": file_name,
                "pageNumber": p,
                "title": f"{file_name} · 第 {p} 页",
                "snippet": " ".join(body.split())[:220],
            }
        )

    if not parts:
        return ToolResult(
            ok=True,
            summary=f"第 {start_page}-{end_page} 页无正文内容（有效范围 {min_page}-{max_page}）",
            content=f"已解析页码范围为 {min_page}-{max_page}，未在请求的 {start_page}-{end_page} 页找到正文，请调整页码范围。",
            data={"paperId": paper_id, "available": False, "minPage": min_page, "maxPage": max_page},
        )

    header = f"论文《{paper.get('title')}》（总已解析页码：{min_page}-{max_page}，本次读取：{read_pages}）\n\n"
    return ToolResult(
        ok=True,
        summary=f"读取第 {read_pages[0]}-{read_pages[-1]} 页正文（共 {total_chars} 字）",
        content=header + "\n\n".join(parts),
        data={"paperId": paper_id, "fileId": target_file.get("id"), "pages": read_pages, "totalPages": max_page},
        citations=citations,
    )


async def _handle_read_paper_section(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    paper_id = _resolve_target_paper_id(ctx, args)
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="请指定 paper_id。")
    try:
        paper = main_app.get_paper(paper_id)
    except Exception as exc:
        return ToolResult(ok=False, summary=f"未找到论文 #{paper_id}", content=f"无法加载论文 #{paper_id}：{exc}")

    paper = _ensure_paper_parsed_if_local(ctx, paper_id, paper)

    sections = paper.get("sections") or []
    if not sections:
        if _paper_has_parsed_text(paper):
            return ToolResult(
                ok=True,
                summary="暂无解析章节（可改用按页读取）",
                content="该论文已解析 PDF 正文但尚未提取结构化章节，请改用 `read_paper_pages` 按页读取。",
                data={"paperId": paper_id, "available": False, "hasParsedText": True},
            )
        _, reason_text = _describe_unparsed_reason(paper)
        return ToolResult(
            ok=True,
            summary="暂无解析章节与 PDF 正文",
            content=(
                f"材料不足：{reason_text}，暂无章节结构也无法按页读取正文。"
                "请勿继续调用 `read_paper_section` 或 `read_paper_pages`；"
                "请直接基于摘要、批注或知识库已有信息作答并提示用户先下载/解析 PDF。"
            ),
            data={"paperId": paper_id, "available": False, "hasParsedText": False},
        )

    target = None
    section_id = args.get("section_id")
    section_title = str(args.get("section_title") or "").strip().casefold()
    if section_id is not None:
        for s in sections:
            if int(s.get("id") or 0) == int(section_id):
                target = s
                break
    if target is None and section_title:
        for s in sections:
            if section_title in str(s.get("title") or "").casefold():
                target = s
                break
    if target is None:
        available_titles = [f"#{s.get('id')} {s.get('title')}" for s in sections[:20]]
        return ToolResult(
            ok=True,
            summary="未匹配到指定章节",
            content="未找到匹配的章节。当前可用章节：" + "；".join(available_titles),
            data={"paperId": paper_id, "available": False, "sections": available_titles},
        )

    text = str(target.get("text") or "").strip()
    clipped = text[:8_000]
    suffix = "\n...[章节较长，已截断至前 8000 字符；可结合页码调用 read_paper_pages 续读]" if len(text) > 8_000 else ""
    citation = {
        "paperId": paper_id,
        "paperTitle": paper.get("title") or f"文献 #{paper_id}",
        "sourceType": "section",
        "sectionId": target.get("id"),
        "fileId": target.get("fileId"),
        "fileName": target.get("fileName"),
        "pageNumber": target.get("pageStart"),
        "title": target.get("title") or "论文章节",
        "snippet": " ".join(text.split())[:220],
    }
    return ToolResult(
        ok=True,
        summary=f"读取章节《{target.get('title')}》（第 {target.get('pageStart') or '?'} 页，{len(clipped)} 字）",
        content=f"## {target.get('title')}（第 {target.get('pageStart') or '?'} - {target.get('pageEnd') or '?'} 页）\n\n{clipped}{suffix}",
        data={"paperId": paper_id, "sectionId": target.get("id"), "title": target.get("title")},
        citations=[citation],
    )


async def _handle_search_paper_context(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    paper_id = _resolve_target_paper_id(ctx, args)
    raw_queries: list[str] = []
    single_q = str(args.get("query") or "").strip()
    if single_q:
        raw_queries.append(single_q)
    if isinstance(args.get("queries"), list):
        for q_item in args["queries"]:
            clean_q = str(q_item or "").strip()
            if clean_q and clean_q not in raw_queries:
                raw_queries.append(clean_q)
    search_queries = raw_queries[:3]
    scope = str(args.get("scope") or "all").strip().lower()
    if scope not in {"all", "metadata", "text", "sections", "annotations", "reports"}:
        scope = "all"
    limit = max(1, min(int(args.get("limit") or 8), 15))
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="请指定 paper_id。")
    if not search_queries:
        return ToolResult(ok=False, summary="缺少检索关键词", content="请提供检索关键词 query 或 queries。")

    paper = main_app.get_paper(paper_id)
    paper = _ensure_paper_parsed_if_local(ctx, paper_id, paper)

    lexical_results: list[dict[str, Any]] = []
    for q_text in search_queries:
        lexical_results.extend(main_app._search_paper_context(paper, q_text, scope, limit))
    lexical_results.sort(key=lambda item: (-int(item.get("score") or 0), str(item.get("title") or "")))

    semantic_items: list[dict[str, Any]] = []
    if ctx.knowledge_mode_enabled:
        scope_to_source = {
            "all": "all",
            "metadata": "metadata",
            "text": "text",
            "sections": "section",
            "annotations": "annotation",
            "reports": "report",
        }
        mapped_source = scope_to_source.get(scope, "all")
        try:
            with connect() as conn:
                if main_app._knowledge_mode_enabled(conn):
                    main_app._ensure_knowledge_fresh_lightweight(conn, paper_ids=[paper_id])
                    try:
                        emb_status = main_app._knowledge_embedding_status(conn, paper_id=paper_id)
                        if emb_status.get("configured") and (emb_status.get("pending", 0) > 0 or emb_status.get("staleEmbeddings", 0) > 0):
                            batch_limit = 64 if emb_status.get("provider") in {"local", "ollama"} else 24
                            await main_app._rebuild_knowledge_embeddings(conn, paper_id=paper_id, limit=batch_limit)
                    except Exception:
                        pass

                    per_q_hybrid: list[list[dict[str, Any]]] = []
                    is_multi_q = len(search_queries) > 1
                    for q_text in search_queries:
                        h_res = await main_app._hybrid_search_knowledge_chunks(
                            conn,
                            query=q_text,
                            paper_id=paper_id,
                            source_type=mapped_source,
                            limit=max(limit * 2, 12),
                            apply_rerank=not is_multi_q,
                        )
                        per_q_hybrid.append(h_res.get("items") or [])
                    if not is_multi_q:
                        semantic_items = per_q_hybrid[0][:limit]
                    else:
                        fused_single = rrf_fuse_multi_query_results(
                            per_q_hybrid,
                            source_type=mapped_source,
                            limit=min(30, max(limit * 3, 20)),
                            multi_paper=False,
                        )
                        semantic_items, _ = await main_app._rerank_knowledge_items(
                            conn,
                            query=search_queries[0],
                            items=fused_single,
                            source_type=mapped_source,
                            limit=limit,
                            multi_paper=False,
                        )
        except Exception:
            semantic_items = []

    merged_results = merge_paper_context_results(lexical_results, semantic_items, limit=limit)
    citations: list[dict[str, Any]] = []
    lines: list[str] = []
    for idx, item in enumerate(merged_results, start=1):
        page_num = item.get("pageNumber")
        page_end = item.get("pageEnd") or page_num
        if page_num and page_end and page_end != page_num:
            page_text = f" · 第 {page_num}-{page_end} 页"
        elif page_num:
            page_text = f" · 第 {page_num} 页"
        else:
            page_text = ""
        chunk_id = item.get("chunkId")
        chunk_hint = f" (chunk_id={chunk_id})" if chunk_id else ""
        body = str(item.get("content") or item.get("snippet") or "").strip()[:950]
        lines.append(f"{idx}. [{item.get('type')}] {item.get('title')}{page_text}{chunk_hint}\n   {body}")
        citations.append(
            {
                "paperId": paper_id,
                "paperTitle": paper.get("title") or f"文献 #{paper_id}",
                "sourceType": item.get("type") or "text",
                "chunkId": chunk_id,
                "fileId": item.get("fileId"),
                "fileName": item.get("fileName"),
                "pageNumber": page_num,
                "sectionId": item.get("sectionId"),
                "annotationId": item.get("annotationId"),
                "reportKind": item.get("reportKind"),
                "title": item.get("title") or "正文片段",
                "snippet": str(item.get("snippet") or body)[:220],
            }
        )
    query_label = " / ".join(search_queries)
    if not lines:
        if _paper_has_parsed_text(paper):
            hint = "建议换用更简短的英文原文核心词或调用 `read_paper_pages`。"
        else:
            hint = "注意：当前论文尚无已解析 PDF 正文，本次仅在元数据与批注中检索；请勿调用 `read_paper_pages` 或 `read_paper_section`。"
        return ToolResult(
            ok=True,
            summary=f"单篇检索“{query_label}”无匹配结果",
            content=f"在论文《{paper.get('title')}》中未检索到与“{query_label}”匹配的片段。{hint}",
            data=[],
        )
    return ToolResult(
        ok=True,
        summary=f"单篇检索“{query_label}”命中 {len(merged_results)} 条片段",
        content="\n\n".join(lines),
        data=merged_results,
        citations=citations,
    )


async def _handle_list_paper_annotations(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    paper_id = _resolve_target_paper_id(ctx, args)
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="请指定 paper_id。")
    paper = main_app.get_paper(paper_id)
    annotations = list(paper.get("annotations") or [])
    keyword = str(args.get("query") or "").strip().casefold()
    page_filter = args.get("page_number")
    limit = max(1, min(int(args.get("limit") or 30), 60))

    filtered = []
    for ann in annotations:
        page_num = ann.get("page_number") or main_app._annotation_page_from_position(ann.get("position"))
        if page_filter is not None and page_num != int(page_filter):
            continue
        if keyword:
            haystack = " ".join(str(ann.get(k) or "") for k in ("text", "translation", "note")).casefold()
            if keyword not in haystack:
                continue
        filtered.append((page_num, ann))

    lines: list[str] = []
    citations: list[dict[str, Any]] = []
    for idx, (page_num, ann) in enumerate(filtered[:limit], start=1):
        parts = [f"{idx}. [第 {page_num or '?'} 页] 原文：{ann.get('text') or ''}"]
        if ann.get("translation"):
            parts.append(f"译文：{ann['translation']}")
        if ann.get("note"):
            parts.append(f"笔记：{ann['note']}")
        lines.append(" | ".join(parts))
        citations.append(
            {
                "paperId": paper_id,
                "paperTitle": paper.get("title") or f"文献 #{paper_id}",
                "sourceType": "annotation",
                "annotationId": ann.get("id"),
                "fileId": ann.get("file_id"),
                "pageNumber": page_num,
                "title": f"批注 #{ann.get('id')}",
                "snippet": str(ann.get("note") or ann.get("text") or "")[:200],
            }
        )

    if not lines:
        return ToolResult(ok=True, summary="当前论文暂无匹配批注", content="当前论文暂无符合条件的批注记录。", data=[])
    return ToolResult(
        ok=True,
        summary=f"获取 {len(lines)} 条论文批注",
        content="\n".join(lines),
        data=[ann for _, ann in filtered[:limit]],
        citations=citations[:8],
    )


async def _handle_get_paper_report(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    paper_id = _resolve_target_paper_id(ctx, args)
    kind = str(args.get("kind") or "reading_report").strip()
    if kind not in {"pre_read", "reading_report"}:
        kind = "reading_report"
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="请指定 paper_id。")
    paper = main_app.get_paper(paper_id)
    report = (paper.get("reports") or {}).get(kind)
    if not report or not str(report.get("content") or "").strip():
        return ToolResult(
            ok=True,
            summary=f"当前论文尚未生成 {kind}",
            content=f"论文《{paper.get('title')}》当前没有已保存的 `{kind}` 报告。",
            data=None,
        )
    content = str(report.get("content") or "")
    clipped = content[:8_000]
    citation = {
        "paperId": paper_id,
        "paperTitle": paper.get("title") or f"文献 #{paper_id}",
        "sourceType": "report",
        "reportKind": kind,
        "title": "预读卡片" if kind == "pre_read" else "阅读报告",
        "snippet": " ".join(content.split())[:200],
    }
    return ToolResult(
        ok=True,
        summary=f"读取{citation['title']}（{len(content)} 字，状态：{report.get('status') or 'draft'}）",
        content=clipped,
        data={"paperId": paper_id, "kind": kind, "status": report.get("status")},
        citations=[citation],
    )


def register_paper_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="get_paper_outline",
            group="paper_read",
            label="读取论文大纲",
            description="获取论文元数据、摘要、PDF 页数、章节目录与批注数量（不含全文，适合第一步全局定位）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer", "description": "论文 ID；在当前论文会话中可省略。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("paper", "topic", "library", "global"),
            handler=_handle_get_paper_outline,
        )
    )
    registry.register(
        ToolSpec(
            name="read_paper_pages",
            group="paper_read",
            label="按页读取正文",
            description="按页码范围精确读取论文已解析 PDF 正文（每次最多 4 页，适合查具体方法、公式、实验表或结论；仅当 get_paper_outline 显示 hasParsedText=true 时调用）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer", "description": "论文 ID；当前论文会话可省略。"},
                    "start_page": {"type": "integer", "description": "起始页码（从 1 开始）。"},
                    "end_page": {"type": "integer", "description": "结束页码（最多比 start_page 多 3 页）。"},
                    "file_id": {"type": "integer", "description": "可选 PDF 文件 ID。"},
                },
                "required": ["start_page"],
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("paper", "topic", "library", "global"),
            handler=_handle_read_paper_pages,
        )
    )
    registry.register(
        ToolSpec(
            name="read_paper_section",
            group="paper_read",
            label="读取论文章节",
            description="按章节 ID 或标题关键词读取结构化章节正文（仅当 get_paper_outline 显示 hasSections=true 且返回了章节目录时调用）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer", "description": "论文 ID；当前论文会话可省略。"},
                    "section_id": {"type": "integer", "description": "章节 ID（来自 get_paper_outline）。"},
                    "section_title": {"type": "string", "description": "章节标题关键词，如 Method / Experiments。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            handler=_handle_read_paper_section,
        )
    )
    registry.register(
        ToolSpec(
            name="search_paper_context",
            group="paper_read",
            label="单篇资料检索",
            description="在指定论文的元数据、正文、章节、批注、报告中检索匹配片段（知识库模式下自动结合中英跨语言语义向量与 BM25 混合检索）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer", "description": "论文 ID；当前论文会话可省略。"},
                    "query": {"type": "string", "description": "检索关键词或问题（中英文均可）。"},
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：扩展的多个中英双语检索词（最多 3 条）。",
                    },
                    "scope": {
                        "type": "string",
                        "enum": ["all", "metadata", "text", "sections", "annotations", "reports"],
                        "description": "检索范围，默认 all。",
                    },
                    "limit": {"type": "integer", "description": "返回条数，默认 8。"},
                },
                "required": ["query"],
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("paper",),
            handler=_handle_search_paper_context,
        )
    )
    registry.register(
        ToolSpec(
            name="list_paper_annotations",
            group="annotations_read",
            label="读取论文批注",
            description="列出指定论文的用户高亮原文、译文与手写笔记。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer", "description": "论文 ID；当前论文会话可省略。"},
                    "query": {"type": "string", "description": "可选关键词过滤。"},
                    "page_number": {"type": "integer", "description": "可选页码过滤。"},
                    "limit": {"type": "integer", "description": "最多返回条数，默认 30。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("paper",),
            handler=_handle_list_paper_annotations,
        )
    )
    registry.register(
        ToolSpec(
            name="get_paper_report",
            group="report_read",
            label="读取已有报告",
            description="读取论文已保存的预读卡片（pre_read）或阅读报告（reading_report）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer", "description": "论文 ID；当前论文会话可省略。"},
                    "kind": {"type": "string", "enum": ["pre_read", "reading_report"]},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            handler=_handle_get_paper_report,
        )
    )
