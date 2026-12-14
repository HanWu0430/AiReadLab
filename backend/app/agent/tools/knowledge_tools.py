from __future__ import annotations

import json
from typing import Any

from ...database import connect
from ...discovery import DiscoveryError, search_discovery
from ...rag import expand_chunk_neighbors, rrf_fuse_multi_query_results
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

    items = result.get("items") or []
    if not items:
        return ToolResult(ok=True, summary="外部学术检索无结果", content="未从外部学术数据源检索到候选论文。", data=[])

    compact_items = []
    lines = []
    for idx, item in enumerate(items[:limit], start=1):
        authors = ", ".join(a.get("name", "") for a in (item.get("authors") or [])[:3] if isinstance(a, dict) and a.get("name"))
        abstract = " ".join(str(item.get("abstract") or "").split())[:260]
        compact_items.append(
            {
                "title": item.get("title"),
                "authors": item.get("authors") or [],
                "year": item.get("year"),
                "doi": item.get("doi"),
                "arxivId": item.get("arxivId"),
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
            f"   DOI: {item.get('doi') or '-'} | arXiv: {item.get('arxivId') or '-'} | PDF: {'有' if item.get('pdfUrl') else '无'}\n"
            f"   摘要: {abstract or '无'}"
        )

    return ToolResult(
        ok=True,
        summary=f"外部学术检索（{source}）找到 {len(compact_items)} 篇候选论文",
        content="\n\n".join(lines),
        data=compact_items,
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
