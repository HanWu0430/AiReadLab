from __future__ import annotations

import json
from typing import Any

from ...database import connect
from ...discovery import DiscoveryError, search_discovery
from ...rag import expand_chunk_neighbors, rrf_fuse_multi_query_results
from ..papertables import (
    filter_papertable_rows,
    get_papertable,
    list_session_papertables,
    run_search_and_rank_pipeline,
    stream_extract_papertable_columns,
)
from .registry import ToolContext, ToolRegistry, ToolResult, ToolSpec


async def _handle_search_library_papers(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    query = str(args.get("query") or "").strip()
    collection = str(args.get("collection") or "").strip() or None
    tag = str(args.get("tag") or "").strip() or None
    read_status = str(args.get("read_status") or "").strip() or None
    limit = max(1, min(int(args.get("limit") or 12), 25))

    papers = main_app.list_papers(
        query=query or None,
        collection=collection,
        tag=tag,
        readStatus=read_status,
    )
    selected = papers[:limit]
    if not selected:
        return ToolResult(ok=True, summary="本地文献库未找到匹配论文", content="本地文献库中未找到符合条件的论文。", data=[])

    lines: list[str] = []
    citations: list[dict[str, Any]] = []
    for idx, paper in enumerate(selected, start=1):
        authors = ", ".join(a.get("name", "") for a in (paper.get("authors") or [])[:3] if a.get("name"))
        abstract_preview = " ".join(str(paper.get("abstract") or "").split())[:220]
        collections_str = ", ".join(paper.get("collections") or []) or "无"
        lines.append(
            f"{idx}. [论文 #{paper['id']}] {paper.get('title') or '未命名论文'} "
            f"({paper.get('year') or '未知年份'} | {authors or '未知作者'} | 状态：{paper.get('read_status')})\n"
            f"   集合：{collections_str} | 标签：{', '.join(paper.get('tags') or []) or '无'} | 批注：{paper.get('annotation_count', 0)}\n"
            f"   摘要：{abstract_preview or '无摘要'}"
        )
        citations.append(
            {
                "paperId": paper["id"],
                "paperTitle": paper.get("title") or f"文献 #{paper['id']}",
                "sourceType": "metadata",
                "title": paper.get("title") or f"文献 #{paper['id']}",
                "snippet": abstract_preview or str(paper.get("title") or ""),
            }
        )
    return ToolResult(
        ok=True,
        summary=f"在本地文献库找到 {len(selected)} 篇论文（总匹配 {len(papers)} 篇）",
        content="\n\n".join(lines),
        data=[{"id": p["id"], "title": p.get("title"), "year": p.get("year")} for p in selected],
        citations=citations[:8],
    )


async def _handle_search_knowledge_base(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    raw_queries: list[str] = []
    single_q = str(args.get("query") or "").strip()
    if single_q:
        raw_queries.append(single_q)
    if isinstance(args.get("queries"), list):
        for q_item in args["queries"]:
            clean_q = str(q_item or "").strip()
            if clean_q and clean_q not in raw_queries:
                raw_queries.append(clean_q)
    search_queries = raw_queries[:4]
    if not search_queries:
        return ToolResult(ok=False, summary="缺少检索词", content="请提供检索问题 query 或 queries 列表。")

    source_type = str(args.get("source_type") or "all").strip().lower()
    limit = max(1, min(int(args.get("limit") or 8), 16))
    paper_id = args.get("paper_id")
    collection = str(args.get("collection") or "").strip() or None
    tag = str(args.get("tag") or "").strip() or None
    topic_id = args.get("topic_id")
    if topic_id is None and ctx.scope_type == "topic" and ctx.scope_id:
        topic_id = ctx.scope_id

    with connect() as conn:
        if not main_app._knowledge_mode_enabled(conn):
            return ToolResult(
                ok=False,
                summary="当前处于基础阅读模式",
                content="知识库模式未开启；请改用单篇工具或 `search_library_papers`。",
            )

        paper_ids: list[int] | None = None
        if topic_id is not None:
            paper_ids = main_app._research_topic_paper_ids(conn, int(topic_id), require=False)
            if not paper_ids:
                return ToolResult(ok=True, summary="当前研究主题暂无论文", content="当前研究主题尚未加入论文，无法检索主题知识块。", data=[])
        if collection or tag:
            scoped_ids = main_app._paper_ids_matching_library_scope(conn, collection=collection, tag=tag)
            if paper_ids is not None:
                scoped_set = set(scoped_ids)
                paper_ids = [pid for pid in paper_ids if pid in scoped_set]
            else:
                paper_ids = scoped_ids
            if not paper_ids:
                scope_desc = " / ".join(filter(None, [f"集合「{collection}」" if collection else "", f"标签「{tag}」" if tag else ""]))
                return ToolResult(
                    ok=True,
                    summary=f"{scope_desc} 下暂无论文",
                    content=f"本地文献库中 {scope_desc} 下未找到匹配的论文，请核对集合或标签名称。",
                    data=[],
                )

        # 轻量 O(N_papers) 脏数据检查，避免每次检索对全库正文做全量 SHA-256 哈希
        sync_scope_ids = [int(paper_id)] if paper_id is not None else paper_ids
        main_app._ensure_knowledge_fresh_lightweight(conn, paper_ids=sync_scope_ids)

        # 若已配置 Embedding 且目标范围内存在新增/过期片段，按范围补齐向量（失败静默回退关键词）
        try:
            emb_status = main_app._knowledge_embedding_status(
                conn,
                paper_id=int(paper_id) if paper_id is not None else None,
                paper_ids=paper_ids,
            )
            if emb_status.get("configured") and (emb_status.get("pending", 0) > 0 or emb_status.get("staleEmbeddings", 0) > 0):
                batch_limit = 128 if emb_status.get("provider") in {"local", "ollama"} else 32
                await main_app._rebuild_knowledge_embeddings(
                    conn,
                    paper_id=int(paper_id) if paper_id is not None else None,
                    paper_ids=paper_ids,
                    limit=batch_limit,
                )
        except Exception:
            pass

        per_query_items: list[list[dict[str, Any]]] = []
        warning: str | None = None
        rerank_meta: dict[str, Any] = {"enabled": False, "applied": False, "warning": None}
        multi_paper = paper_id is None and (paper_ids is None or len(paper_ids) > 1)
        is_multi_query = len(search_queries) > 1
        recall_per_query = limit if not is_multi_query else max(limit * 2, 16)
        for q_text in search_queries:
            res = await main_app._hybrid_search_knowledge_chunks(
                conn,
                query=q_text,
                paper_id=int(paper_id) if paper_id is not None else None,
                paper_ids=paper_ids,
                source_type=source_type,
                limit=recall_per_query,
                apply_rerank=not is_multi_query,
            )
            per_query_items.append(res.get("items") or [])
            if res.get("semanticWarning") and not warning:
                warning = res.get("semanticWarning")
            if not is_multi_query and isinstance(res.get("rerank"), dict):
                rerank_meta = res["rerank"]

        if not is_multi_query:
            items = per_query_items[0][:limit]
        else:
            fused_pool = rrf_fuse_multi_query_results(
                per_query_items,
                source_type=source_type,
                limit=min(40, max(limit * 3, 24)),
                multi_paper=multi_paper,
                max_per_paper=5,
            )
            items, rerank_meta = await main_app._rerank_knowledge_items(
                conn,
                query=search_queries[0],
                items=fused_pool,
                source_type=source_type,
                limit=limit,
                multi_paper=multi_paper,
                max_per_paper=3,
            )

    if not items:
        msg = "知识库未召回与该问题相关的知识块。"
        if warning:
            msg += f"（语义检索提示：{warning}）"
        return ToolResult(ok=True, summary="知识库检索无命中", content=msg, data=[])

    lines: list[str] = []
    if warning:
        lines.append(f"> 语义检索提示：{warning}")
    if rerank_meta.get("warning"):
        lines.append(f"> Reranker 精排回退提示：{rerank_meta['warning']}（已回退到 RRF 融合排序）")
    citations: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        chunk_id = item.get("id")
        p_start = item.get("pageNumber")
        p_end = item.get("pageEnd") or p_start
        if p_start and p_end and p_end != p_start:
            page_text = f" · 第 {p_start}-{p_end} 页"
        elif p_start:
            page_text = f" · 第 {p_start} 页"
        else:
            page_text = ""
        sec_title = str(item.get("sectionTitle") or "").strip()
        sec_label = f" · 章节《{sec_title}》" if sec_title and sec_title != "正文" and sec_title != item.get("title") else ""
        rerank_badge = f" · 精排={float(item['rerankScore']):.3f}" if item.get("rerankScore") is not None else ""
        full_body = str(item.get("content") or item.get("snippet") or "").strip()[:1100]
        hint_parts = [f"chunk_id={chunk_id}"]
        if item.get("paperId") and p_start:
            hint_parts.append(f"可调用 expand_chunk_context(chunk_id={chunk_id}) 或 read_paper_pages(paper_id={item['paperId']}, start_page={p_start}, end_page={p_start})")
        else:
            hint_parts.append(f"可调用 expand_chunk_context(chunk_id={chunk_id})")
        lines.append(
            f"{idx}. [论文 #{item.get('paperId')}] {item.get('paperTitle') or '未知论文'} | "
            f"{item.get('sourceType')} / {item.get('title') or ''}{sec_label}{page_text}{rerank_badge} ({'；'.join(hint_parts)})\n"
            f"   {full_body}"
        )
        citations.append(
            {
                "paperId": item.get("paperId"),
                "paperTitle": item.get("paperTitle") or f"文献 #{item.get('paperId')}",
                "sourceType": item.get("sourceType") or "text",
                "chunkId": chunk_id,
                "fileId": item.get("fileId"),
                "fileName": item.get("fileName"),
                "pageNumber": p_start,
                "title": sec_title or item.get("title") or "知识片段",
                "snippet": str(item.get("snippet") or full_body)[:220],
            }
        )
    summary_tags: list[str] = []
    if len(search_queries) > 1:
        summary_tags.append(f"{len(search_queries)} 路检索词")
    if rerank_meta.get("applied"):
        summary_tags.append("Rerank 精排")
    tag_desc = f"（{' · '.join(summary_tags)}）" if summary_tags else ""
    return ToolResult(
        ok=True,
        summary=f"知识库混合检索{tag_desc}命中 {len(items)} 条证据",
        content="\n\n".join(lines),
        data=items,
        citations=citations,
    )


async def _handle_expand_chunk_context(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    raw_chunk_id = args.get("chunk_id") or args.get("chunkId")
    try:
        chunk_id = int(raw_chunk_id)
    except (TypeError, ValueError):
        return ToolResult(ok=False, summary="缺少有效 chunk_id", content="请提供从检索结果中获得的整数 chunk_id。")

    try:
        window = max(1, min(int(args.get("window") or 1), 3))
    except (TypeError, ValueError):
        window = 1

    with connect() as conn:
        if not main_app._knowledge_mode_enabled(conn):
            return ToolResult(
                ok=False,
                summary="当前处于基础阅读模式",
                content="知识库模式未开启，请改用 `read_paper_pages` 或 `read_paper_section`。",
            )
        expanded = expand_chunk_neighbors(conn, chunk_id, window=window)

    if not expanded:
        return ToolResult(ok=False, summary=f"未找到知识块 #{chunk_id}", content=f"知识块 #{chunk_id} 不存在或已被更新重建。")

    p_start = expanded.get("pageStart")
    p_end = expanded.get("pageEnd") or p_start
    page_span = (
        f"第 {p_start}-{p_end} 页" if p_start and p_end and p_end != p_start else (f"第 {p_start} 页" if p_start else "页码未知")
    )
    sections_str = " / ".join(expanded.get("sectionTitles") or [])
    header_parts = [f"论文《{expanded['paperTitle']}》(#{expanded['paperId']})", expanded["sourceType"], page_span]
    if sections_str:
        header_parts.append(f"章节：{sections_str}")
    body = str(expanded.get("expandedText") or "")[:4500]
    citation = {
        "paperId": expanded["paperId"],
        "paperTitle": expanded["paperTitle"],
        "sourceType": expanded["sourceType"],
        "chunkId": expanded["chunkId"],
        "fileId": expanded.get("fileId"),
        "fileName": expanded.get("fileName"),
        "pageNumber": p_start,
        "title": sections_str or expanded.get("title") or "扩展上下文",
        "snippet": " ".join(body.split())[:220],
    }
    return ToolResult(
        ok=True,
        summary=f"展开知识块 #{chunk_id} 上下文（合并 {len(expanded['chunkIds'])} 个连续块，{page_span}）",
        content=f"[{' | '.join(header_parts)} | 涵盖 chunk_ids={expanded['chunkIds']}]\n\n{body}",
        data=expanded,
        citations=[citation],
    )


async def _handle_list_research_topics(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    query = str(args.get("query") or "").strip().casefold()
    limit = max(1, min(int(args.get("limit") or 20), 50))
    topics = main_app.list_research_topics()
    if query:
        topics = [
            t
            for t in topics
            if query in str(t.get("name") or "").casefold()
            or query in str(t.get("description") or "").casefold()
            or query in str(t.get("summary") or "").casefold()
        ]
    selected = topics[:limit]
    if not selected:
        return ToolResult(ok=True, summary="暂无匹配的研究主题", content="本地库中暂无研究主题；需要沉淀跨文献综述时可调用 `save_topic_synthesis` 新建主题。", data=[])
    lines = []
    for idx, t in enumerate(selected, start=1):
        has_summary = "已有综述" if str(t.get("summary") or "").strip() else "暂无综述"
        lines.append(
            f"{idx}. [主题 #{t['id']}] {t.get('name')}（{t.get('paperCount', 0)} 篇论文 | {has_summary}）\n"
            f"   说明：{t.get('description') or '无'}"
        )
    return ToolResult(
        ok=True,
        summary=f"找到 {len(selected)} 个研究主题",
        content="\n\n".join(lines),
        data=[{"id": t["id"], "name": t.get("name"), "paperCount": t.get("paperCount", 0)} for t in selected],
    )


async def _handle_get_topic_overview(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    from backend.app import main as main_app

    topic_id = args.get("topic_id")
    if topic_id is None and ctx.scope_type == "topic":
        topic_id = ctx.scope_id
    if topic_id is None:
        topic_id = ctx.ephemeral_context.get("topicId")
    if not topic_id:
        return ToolResult(ok=False, summary="缺少 topic_id", content="请指定研究主题 ID。")

    with connect() as conn:
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (int(topic_id),)).fetchone()
        if not row:
            return ToolResult(ok=False, summary=f"未找到研究主题 #{topic_id}", content=f"研究主题 #{topic_id} 不存在。")
        detail = main_app._research_topic_detail(conn, row)

    papers = detail.get("papers") or []
    summary_data = {
        "topicId": detail.get("id"),
        "name": detail.get("name"),
        "description": detail.get("description"),
        "query": detail.get("query"),
        "paperCount": len(papers),
        "summary": str(detail.get("summary") or "")[:2000],
        "papers": [
            {
                "paperId": p.get("id"),
                "title": p.get("title"),
                "year": p.get("year"),
                "venue": p.get("venue"),
                "topicNote": p.get("topicNote"),
                "abstract": str(p.get("abstract") or "")[:360],
            }
            for p in papers[:30]
        ],
    }
    return ToolResult(
        ok=True,
        summary=f"获取主题《{detail.get('name')}》概览（{len(papers)} 篇论文）",
        content=json.dumps(summary_data, ensure_ascii=False, indent=2),
        data=summary_data,
    )


async def _handle_search_external_papers(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query") or "").strip()
    source = str(args.get("source") or "arxiv").strip().lower()
    if source not in {"all", "arxiv", "openalex", "semantic_scholar", "crossref"}:
        source = "arxiv"
    limit = max(1, min(int(args.get("limit") or 8), 15))
    year_from = args.get("year_from")
    year_to = args.get("year_to")
    arxiv_category = str(args.get("arxiv_category") or "").strip() or None

    if not query and not (source == "arxiv" and arxiv_category):
        return ToolResult(ok=False, summary="缺少外部检索词", content="请提供检索关键词 query 或 arXiv 分类。")

    try:
        result = await search_discovery(
            query,
            source=source,
            limit=limit,
            year_from=int(year_from) if year_from else None,
            year_to=int(year_to) if year_to else None,
            arxiv_category=arxiv_category,
        )
    except DiscoveryError as exc:
        return ToolResult(ok=False, summary="外部论文检索失败", content=f"外部检索失败：{exc}")
    except Exception as exc:
        return ToolResult(ok=False, summary="外部论文检索异常", content=f"外部检索异常：{exc}")

    items = result.get("results") or result.get("items") or []
    if not items:
        return ToolResult(ok=True, summary="外部学术检索无结果", content="未从外部学术数据源检索到候选论文。", data=[])

    compact_items = []
    lines = []
    for idx, item in enumerate(items[:limit], start=1):
        authors = ", ".join(a.get("name", "") for a in (item.get("authors") or [])[:3] if isinstance(a, dict) and a.get("name"))
        abstract = " ".join(str(item.get("abstract") or "").split())[:260]
        arxiv_id = item.get("arxiv_id") or item.get("arxivId")
        compact_items.append(
            {
                "title": item.get("title"),
                "authors": item.get("authors") or [],
                "year": item.get("year"),
                "doi": item.get("doi"),
                "arxivId": arxiv_id,
                "venue": item.get("venue"),
                "source": item.get("source"),
                "url": item.get("url"),
                "pdfUrl": item.get("pdfUrl"),
                "citationCount": item.get("citationCount"),
                "abstract": abstract,
            }
        )
        lines.append(
            f"{idx}. {item.get('title')} ({item.get('year') or '?'} | {item.get('source')} | {authors or '未知作者'})\n"
            f"   DOI: {item.get('doi') or '-'} | arXiv: {arxiv_id or '-'} | PDF: {'有' if item.get('pdfUrl') else '无'}\n"
            f"   摘要: {abstract or '无'}"
        )

    return ToolResult(
        ok=True,
        summary=f"外部学术检索（{source}）找到 {len(compact_items)} 篇候选论文",
        content="\n\n".join(lines),
        data=compact_items,
    )


async def _handle_search_and_rank_papers(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    user_intent = str(args.get("user_intent") or args.get("query") or "").strip()
    raw_queries = args.get("queries")
    queries = [str(q).strip() for q in raw_queries if str(q).strip()] if isinstance(raw_queries, list) else None
    if not user_intent and queries:
        user_intent = queries[0]
    if not user_intent and not args.get("arxiv_category"):
        return ToolResult(ok=False, summary="缺少检索主题", content="请提供检索意图 user_intent 或英文关键词 queries。")

    source = str(args.get("source") or "auto").strip().lower()
    if source not in {"auto", "all", "arxiv", "openalex", "semantic_scholar", "crossref"}:
        source = "auto"

    def _int_or_none(val: Any) -> int | None:
        if val in (None, "", 0):
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    year_from = _int_or_none(args.get("year_from"))
    year_to = _int_or_none(args.get("year_to"))
    target_count = _int_or_none(args.get("target_count")) or 20
    target_count = max(1, min(target_count, 40))
    arxiv_category = str(args.get("arxiv_category") or "").strip() or None
    table_name = str(args.get("table_name") or "").strip() or None
    only_open_access = bool(args.get("only_open_access", False))
    only_with_pdf = bool(args.get("only_with_pdf", False))

    try:
        papertable = await run_search_and_rank_pipeline(
            conn_factory=connect,
            session_id=ctx.session_id,
            message_id=ctx.assistant_message_id,
            turn_id=ctx.turn_id,
            user_intent=user_intent or f"arXiv {arxiv_category}",
            queries=queries,
            source=source,
            arxiv_category=arxiv_category,
            year_from=year_from,
            year_to=year_to,
            target_count=target_count,
            only_open_access=only_open_access,
            only_with_pdf=only_with_pdf,
            table_name=table_name,
            on_progress=ctx.on_progress,
        )
    except Exception as exc:
        return ToolResult(ok=False, summary="AI 文献检索筛选失败", content=f"检索筛选异常：{exc}")

    qmeta = papertable.get("queryMeta") or {}
    funnel = qmeta.get("funnel") or {}
    rows = papertable.get("rows") or []

    compact_rows = []
    for idx, row in enumerate(rows, start=1):
        rel = row.get("relevance") or {}
        compact_rows.append(
            {
                "rank": idx,
                "rowId": row.get("rowId"),
                "title": row.get("title"),
                "year": row.get("year"),
                "source": row.get("source"),
                "docType": row.get("docType"),
                "score": rel.get("score"),
                "tag": rel.get("tag"),
                "reasoning": rel.get("reasoning"),
                "hasPdf": bool(row.get("pdfUrl")),
                "doi": row.get("doi"),
                "arxivId": row.get("arxivId"),
                "localPaperId": row.get("localPaperId"),
                "abstractSnippet": str(row.get("abstract") or "")[:180],
            }
        )

    payload_for_llm = {
        "papertableId": papertable["id"],
        "papertableName": papertable["name"],
        "expandedQueries": qmeta.get("expandedQueries") or [],
        "yearFrom": qmeta.get("yearFrom"),
        "yearTo": qmeta.get("yearTo"),
        "funnel": funnel,
        "caveats": qmeta.get("caveats") or [],
        "errors": qmeta.get("errors") or [],
        "rows": compact_rows,
    }
    return ToolResult(
        ok=True,
        summary=f"已生成文献表 {papertable['name']}（{len(rows)} 篇）",
        content=json.dumps(payload_for_llm, ensure_ascii=False, indent=2),
        data={
            "papertableId": papertable["id"],
            "name": papertable["name"],
            "rowCount": len(rows),
            "queryMeta": qmeta,
        },
        papertables=[papertable],
        suggestions=papertable.get("suggestions") or [],
    )


async def _handle_get_papertable(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    table_id = str(args.get("papertable_id") or "").strip()
    with connect() as conn:
        if table_id:
            pt = get_papertable(conn, table_id)
        else:
            tables = list_session_papertables(conn, ctx.session_id)
            if not tables:
                return ToolResult(ok=False, summary="当前会话暂无文献表", content="当前会话还没有生成 `.papertable` 文献表。")
            pt = tables[0]

    rows = pt.get("rows") or []
    compact_rows = []
    for idx, row in enumerate(rows, start=1):
        rel = row.get("relevance") or {}
        compact_rows.append(
            {
                "rank": idx,
                "rowId": row.get("rowId"),
                "title": row.get("title"),
                "authors": [a.get("name") for a in (row.get("authors") or [])[:5] if isinstance(a, dict)],
                "year": row.get("year"),
                "source": row.get("source"),
                "venue": row.get("venue"),
                "score": rel.get("score"),
                "tag": rel.get("tag"),
                "reasoning": rel.get("reasoning"),
                "doi": row.get("doi"),
                "arxivId": row.get("arxivId"),
                "pdfUrl": row.get("pdfUrl"),
                "url": row.get("url"),
                "localPaperId": row.get("localPaperId"),
                "abstract": str(row.get("abstract") or "")[:450],
            }
        )
    return ToolResult(
        ok=True,
        summary=f"已读取文献表 {pt['name']}（{len(rows)} 篇）",
        content=json.dumps(
            {
                "papertableId": pt["id"],
                "name": pt["name"],
                "queryMeta": pt.get("queryMeta") or {},
                "rows": compact_rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        data={"papertableId": pt["id"], "name": pt["name"], "rowCount": len(rows)},
    )


def _resolve_target_papertable_id(ctx: ToolContext, args: dict[str, Any]) -> str | None:
    explicit = str(args.get("papertable_id") or "").strip()
    if explicit:
        return explicit
    from_ctx = str(ctx.ephemeral_context.get("activePapertableId") or "").strip()
    if from_ctx:
        return from_ctx
    with connect() as conn:
        tables = list_session_papertables(conn, ctx.session_id)
    return tables[0]["id"] if tables else None


async def _handle_add_papertable_columns(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    table_id = _resolve_target_papertable_id(ctx, args)
    if not table_id:
        return ToolResult(ok=False, summary="当前会话暂无文献表", content="请先生成或指定一张 `.papertable` 文献表，再提取新增分析列。")

    raw_columns = args.get("columns")
    if not isinstance(raw_columns, list) or not raw_columns:
        return ToolResult(ok=False, summary="缺少分析列定义", content="请传入要提取的 columns 列表（如 method、datasets、metrics）。")

    overwrite = bool(args.get("overwrite", False))
    if ctx.on_progress:
        await ctx.on_progress("extracting_columns", f"正在为文献表提取 {len(raw_columns)} 个结构化分析列...")

    final_table: dict[str, Any] | None = None
    streamed_updates = False
    try:
        async for evt_name, evt_data in stream_extract_papertable_columns(
            conn_factory=connect,
            table_id=table_id,
            columns_input=raw_columns,
            overwrite=overwrite,
        ):
            if evt_name == "papertable_updated":
                final_table = evt_data
            if ctx.on_sse_event is not None:
                streamed_updates = True
                await ctx.on_sse_event(evt_name, evt_data)
    except Exception as exc:
        return ToolResult(ok=False, summary="结构化列提取失败", content=f"提取分析列异常：{exc}")

    if not final_table:
        return ToolResult(ok=False, summary="未生成列数据", content="未能完成列提取。")

    custom_cols = [c for c in (final_table.get("columns") or []) if c.get("kind") == "custom"]
    rows = final_table.get("rows") or []
    compact_rows = []
    for idx, row in enumerate(rows, start=1):
        cc = row.get("customCells") or {}
        compact_rows.append(
            {
                "rank": idx,
                "rowId": row.get("rowId"),
                "title": row.get("title"),
                "extracted": {c["key"]: (cc.get(c["key"]) or {}).get("value", "") for c in custom_cols},
            }
        )

    return ToolResult(
        ok=True,
        summary=f"已为 {final_table['name']} 提取完成 {len(custom_cols)} 个分析列（{len(rows)} 篇）",
        content=json.dumps(
            {
                "papertableId": final_table["id"],
                "name": final_table["name"],
                "columns": [{"key": c["key"], "label": c["label"]} for c in custom_cols],
                "rows": compact_rows,
            },
            ensure_ascii=False,
            indent=2,
        ),
        data={"papertableId": final_table["id"], "columnCount": len(custom_cols), "rowCount": len(rows)},
        updated_papertables=[] if streamed_updates else [final_table],
    )


async def _handle_filter_papertable(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    table_id = _resolve_target_papertable_id(ctx, args)
    if not table_id:
        return ToolResult(ok=False, summary="当前会话暂无文献表", content="当前会话还没有 `.papertable` 文献表可供筛选。")

    def _opt_int(val: Any) -> int | None:
        if val in (None, ""):
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    def _opt_list(val: Any) -> list[str] | None:
        if not isinstance(val, list):
            return None
        items = [str(x).strip() for x in val if str(x).strip()]
        return items or None

    with connect() as conn:
        outcome = filter_papertable_rows(
            conn,
            table_id=table_id,
            min_score=_opt_int(args.get("min_score")),
            max_score=_opt_int(args.get("max_score")),
            relevance_tags=_opt_list(args.get("relevance_tags")),
            sources=_opt_list(args.get("sources")),
            doc_types=_opt_list(args.get("doc_types")),
            year_from=_opt_int(args.get("year_from")),
            year_to=_opt_int(args.get("year_to")),
            require_pdf=args.get("require_pdf") if isinstance(args.get("require_pdf"), bool) else None,
            require_open_access=args.get("require_open_access") if isinstance(args.get("require_open_access"), bool) else None,
            require_in_library=args.get("require_in_library") if isinstance(args.get("require_in_library"), bool) else None,
            include_keywords=_opt_list(args.get("include_keywords")),
            exclude_keywords=_opt_list(args.get("exclude_keywords")),
            keep_row_ids=_opt_list(args.get("keep_row_ids")),
            remove_row_ids=_opt_list(args.get("remove_row_ids")),
            sort_by=str(args.get("sort_by")).strip() if args.get("sort_by") else None,
            limit=_opt_int(args.get("limit")),
            save_as_new_table=bool(args.get("save_as_new_table", False)),
            new_table_name=str(args.get("new_table_name") or "").strip() or None,
        )

    pt = outcome["papertable"]
    if not outcome["ok"]:
        return ToolResult(ok=False, summary="筛选命中 0 篇（未修改原表）", content=outcome["message"])

    rows = pt.get("rows") or []
    summary_payload = {
        "papertableId": pt["id"],
        "name": pt["name"],
        "createdNew": outcome["createdNew"],
        "beforeCount": outcome["beforeCount"],
        "afterCount": outcome["afterCount"],
        "removedCount": outcome["removedCount"],
        "remainingTitles": [{"rank": i + 1, "rowId": r.get("rowId"), "title": r.get("title"), "score": (r.get("relevance") or {}).get("score")} for i, r in enumerate(rows)],
    }
    return ToolResult(
        ok=True,
        summary=outcome["message"],
        content=json.dumps(summary_payload, ensure_ascii=False, indent=2),
        data=summary_payload,
        papertables=[pt] if outcome["createdNew"] else [],
        updated_papertables=[] if outcome["createdNew"] else [pt],
    )


def register_knowledge_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="search_library_papers",
            group="library_read",
            label="检索本地文献库",
            description="按关键词、集合（文件夹）、标签或阅读状态搜索本地文献库中的论文列表。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索关键词（标题、作者、摘要、全文、批注等）。"},
                    "collection": {"type": "string", "description": "可选集合/文件夹名称筛选。"},
                    "tag": {"type": "string", "description": "可选标签筛选。"},
                    "read_status": {"type": "string", "description": "可选阅读状态筛选。"},
                    "limit": {"type": "integer", "description": "返回数量上限，默认 12。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("library", "global"),
            handler=_handle_search_library_papers,
        )
    )
    registry.register(
        ToolSpec(
            name="search_knowledge_base",
            group="knowledge_read",
            label="知识库混合检索",
            description="在本地知识库中进行关键词+语义混合检索（支持传入中英双语 queries 列表，并可按单篇论文、集合或标签限定范围），返回带 chunk_id、论文、章节和页码的完整知识块。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "主检索问题或关键词（中文或英文）。"},
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：扩展的多个检索表达（推荐同时传入中文和英文学术关键词，最多 4 条），将使用 RRF 自动融合排序。",
                    },
                    "source_type": {
                        "type": "string",
                        "enum": ["all", "metadata", "text", "section", "annotation", "report"],
                        "description": "限定知识块类型，默认 all。",
                    },
                    "paper_id": {"type": "integer", "description": "可选：限定在单篇论文内检索。"},
                    "collection": {"type": "string", "description": "可选：限定在指定集合（文件夹）的论文范围内检索。"},
                    "tag": {"type": "string", "description": "可选：限定在指定标签的论文范围内检索。"},
                    "topic_id": {"type": "integer", "description": "可选：兼容历史研究主题 ID。"},
                    "limit": {"type": "integer", "description": "返回条数，默认 8。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            requires_knowledge_mode=True,
            default_for_scopes=("paper", "topic", "library", "global"),
            handler=_handle_search_knowledge_base,
        )
    )
    registry.register(
        ToolSpec(
            name="expand_chunk_context",
            group="knowledge_read",
            label="展开知识块前后文",
            description="根据检索返回的 chunk_id 拉取前后相邻知识块并拼接为连贯上下文（适合公式/实验表/跨段论证被切分时做 Small-to-Big 扩展）。",
            parameters={
                "type": "object",
                "properties": {
                    "chunk_id": {"type": "integer", "description": "知识块 ID（来自 search_knowledge_base 或 search_paper_context）。"},
                    "window": {"type": "integer", "description": "前后各扩展的块数（1 到 3，默认 1）。"},
                },
                "required": ["chunk_id"],
            },
            scopes=("paper", "topic", "library", "global"),
            requires_knowledge_mode=True,
            default_for_scopes=("paper", "topic", "library", "global"),
            handler=_handle_expand_chunk_context,
        )
    )
    registry.register(
        ToolSpec(
            name="list_research_topics",
            group="knowledge_read",
            label="列出研究主题",
            description="查看本地已有的研究主题清单（含主题 ID、论文数量和是否已有综述），便于读取历史综述或归档新结论。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "可选：按主题名称或说明筛选。"},
                    "limit": {"type": "integer", "description": "返回数量上限，默认 20。"},
                },
            },
            scopes=("topic", "library", "global", "paper"),
            requires_knowledge_mode=True,
            default_for_scopes=("topic", "library", "global"),
            handler=_handle_list_research_topics,
        )
    )
    registry.register(
        ToolSpec(
            name="get_topic_overview",
            group="knowledge_read",
            label="获取研究主题概览",
            description="获取当前或指定研究主题的说明、包含的论文列表、备注和已有主题摘要。",
            parameters={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "integer", "description": "研究主题 ID；在主题会话中可省略。"},
                },
            },
            scopes=("topic", "library", "global", "paper"),
            requires_knowledge_mode=True,
            default_for_scopes=("topic",),
            handler=_handle_get_topic_overview,
        )
    )
    registry.register(
        ToolSpec(
            name="search_external_papers",
            group="discovery_read",
            label="外部学术检索",
            description="从 arXiv、OpenAlex、Semantic Scholar、Crossref 检索外部候选论文。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词（英文学术表达效果最佳）。"},
                    "source": {
                        "type": "string",
                        "enum": ["arxiv", "openalex", "semantic_scholar", "crossref", "all"],
                        "description": "数据源，默认 arxiv。",
                    },
                    "arxiv_category": {"type": "string", "description": "可选 arXiv 分类，如 cs.CL / cs.AI / cs.LG。"},
                    "year_from": {"type": "integer", "description": "可选起始年份。"},
                    "year_to": {"type": "integer", "description": "可选结束年份。"},
                    "limit": {"type": "integer", "description": "返回数量，默认 8。"},
                },
                "required": ["query"],
            },
            scopes=("paper", "topic", "library", "global"),
            handler=_handle_search_external_papers,
        )
    )
    registry.register(
        ToolSpec(
            name="search_and_rank_papers",
            group="discovery_read",
            label="AI 检索筛选并生成文献表",
            description=(
                "执行完整的学术文献发现与筛选流水线：自动扩展英文学术检索词，并发检索 arXiv/OpenAlex/Semantic Scholar/Crossref，"
                "跨源去重后逐篇进行相关性评分与理由生成，并持久化生成可交互的 `.papertable` 文献表。"
                "适用于用户要求找文献、筛论文、做方向调研或指定年份/篇数的检索请求。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "user_intent": {"type": "string", "description": "用户的完整检索需求描述（保留主题、年份、篇数等限制）。"},
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：扩展后的 2-4 条英文学术检索词；若不传将自动进行同义词学术扩展。",
                    },
                    "source": {
                        "type": "string",
                        "enum": ["auto", "arxiv", "openalex", "semantic_scholar", "crossref"],
                        "description": "学术数据源，默认 auto（多源并发）。",
                    },
                    "arxiv_category": {"type": "string", "description": "可选 arXiv 分类，如 cs.CV / cs.CL / cs.AI。"},
                    "year_from": {"type": "integer", "description": "可选起始年份，如 2026。"},
                    "year_to": {"type": "integer", "description": "可选结束年份，如 2026。"},
                    "target_count": {"type": "integer", "description": "目标筛选论文数量（1-40），默认 20。"},
                    "only_open_access": {"type": "boolean", "description": "是否仅保留开放获取论文。"},
                    "only_with_pdf": {"type": "boolean", "description": "是否仅保留带 PDF 链接的论文。"},
                    "table_name": {"type": "string", "description": "可选英文 snake_case 文献表文件名（无需扩展名）。"},
                },
                "required": ["user_intent"],
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("library", "global"),
            handler=_handle_search_and_rank_papers,
        )
    )
    registry.register(
        ToolSpec(
            name="get_papertable",
            group="discovery_read",
            label="读取文献表详情",
            description="读取当前会话已生成的 `.papertable` 文献表中的论文条目、相关性评分与摘要，用于多轮追问对比或方法梳理。",
            parameters={
                "type": "object",
                "properties": {
                    "papertable_id": {"type": "string", "description": "可选文献表 ID；省略则读取当前会话最新生成的一张表。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("library", "global"),
            handler=_handle_get_papertable,
        )
    )
    registry.register(
        ToolSpec(
            name="add_papertable_columns",
            group="discovery_read",
            label="提取文献表分析列",
            description=(
                "为当前或指定 `.papertable` 文献表横向新增分析列并逐篇流式抽取内容。"
                "常用预设列 key：method（研究方法）、datasets（使用数据集）、metrics（评价指标）、"
                "contribution（核心贡献）、limitations（局限性）、code（代码开源）；也支持自定义任意列名与抽取要求。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "papertable_id": {"type": "string", "description": "可选目标文献表 ID；省略则自动操作当前打开或最新生成的表。"},
                    "columns": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "key": {"type": "string", "description": "列 key（如 method / datasets / metrics / code 等）。"},
                                "label": {"type": "string", "description": "展示列名（如 研究方法 (Method)）。"},
                                "description": {"type": "string", "description": "抽取说明或关注要点。"},
                            },
                            "required": ["label"],
                        },
                        "description": "要新增抽取的列清单。",
                    },
                    "overwrite": {"type": "boolean", "description": "若列已存在，是否重新抽取覆盖，默认 false。"},
                },
                "required": ["columns"],
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("library", "global"),
            handler=_handle_add_papertable_columns,
        )
    )
    registry.register(
        ToolSpec(
            name="filter_papertable",
            group="discovery_read",
            label="筛选或重排文献表",
            description=(
                "按用户多轮对话指令对当前 `.papertable` 文献表进行精准筛选、剔除或重排"
                "（例如按相关性最低分、标签、年份、PDF 可用性、来源、关键词或指定 rowId 保留/删除），右侧表格会实时同步更新。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "papertable_id": {"type": "string", "description": "可选目标文献表 ID；省略则自动操作当前打开或最新生成的表。"},
                    "min_score": {"type": "integer", "description": "最低相关性分数（0-100），如 85 或 90。"},
                    "max_score": {"type": "integer", "description": "最高相关性分数。"},
                    "relevance_tags": {"type": "array", "items": {"type": "string"}, "description": "保留指定相关性标签，如 [\"Highly Relevant\"]。"},
                    "sources": {"type": "array", "items": {"type": "string"}, "description": "保留指定来源，如 [\"arxiv\", \"openalex\"]。"},
                    "doc_types": {"type": "array", "items": {"type": "string"}, "description": "保留指定文献类型，如 [\"Conference\", \"Journal\"]。"},
                    "year_from": {"type": "integer", "description": "起始年份。"},
                    "year_to": {"type": "integer", "description": "结束年份。"},
                    "require_pdf": {"type": "boolean", "description": "true 仅保留有 PDF 链接的论文。"},
                    "require_open_access": {"type": "boolean", "description": "true 仅保留开放获取论文。"},
                    "require_in_library": {"type": "boolean", "description": "true 仅保留已在本地库中的论文，false 仅保留未入库论文。"},
                    "include_keywords": {"type": "array", "items": {"type": "string"}, "description": "标题/摘要/已抽取列必须命中至少一个关键词。"},
                    "exclude_keywords": {"type": "array", "items": {"type": "string"}, "description": "排除命中这些关键词的论文。"},
                    "keep_row_ids": {"type": "array", "items": {"type": "string"}, "description": "仅保留指定的 rowId 列表。"},
                    "remove_row_ids": {"type": "array", "items": {"type": "string"}, "description": "从表中剔除指定的 rowId 列表。"},
                    "sort_by": {"type": "string", "enum": ["score-desc", "year-desc", "citations-desc"], "description": "可选重排规则。"},
                    "limit": {"type": "integer", "description": "可选截断数量上限（如仅保留前 10 篇）。"},
                    "save_as_new_table": {"type": "boolean", "description": "是否另存为新文献表而不覆盖当前表，默认 false。"},
                    "new_table_name": {"type": "string", "description": "若 save_as_new_table=true，可选新文件名。"},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            default_for_scopes=("library", "global"),
            handler=_handle_filter_papertable,
        )
    )
