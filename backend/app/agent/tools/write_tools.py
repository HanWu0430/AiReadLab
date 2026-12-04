from __future__ import annotations

import json
from typing import Any

from ...database import connect
from ..actions import create_action_proposal, execute_and_record_auto_action
from .paper_tools import _resolve_target_paper_id
from .registry import ToolContext, ToolRegistry, ToolResult, ToolSpec


async def _dispatch_write_action(
    ctx: ToolContext,
    *,
    action_type: str,
    title: str,
    summary: str,
    payload: dict[str, Any],
) -> ToolResult:
    if ctx.approval_mode in {"auto_write", "full_auto"}:
        executed = await execute_and_record_auto_action(
            session_id=ctx.session_id,
            message_id=ctx.assistant_message_id,
            turn_id=ctx.turn_id,
            action_type=action_type,
            title=title,
            summary=summary,
            payload=payload,
        )
        ok = executed["status"] == "applied"
        detail = executed.get("result", {}).get("summary") if ok else (executed.get("error") or "执行失败")
        return ToolResult(
            ok=ok,
            summary=f"[自动执行] {detail}",
            content=json.dumps({"executed": ok, "mode": "auto", "detail": detail, "result": executed.get("result")}, ensure_ascii=False),
            executed_action=executed,
        )

    with connect() as conn:
        proposal = create_action_proposal(
            conn,
            session_id=ctx.session_id,
            message_id=ctx.assistant_message_id,
            turn_id=ctx.turn_id,
            action_type=action_type,
            title=title,
            summary=summary,
            payload=payload,
            execution_mode="confirmed",
        )
    return ToolResult(
        ok=True,
        summary=f"已生成待确认提案：{title}",
        content=(
            f"已生成操作提案（ID: {proposal['id']}，标题：{title}）。"
            "当前审批模式为“每次确认”，操作尚未写入数据库；请在回答中清晰向用户说明建议内容，并提示用户点击下方确认卡片执行。"
        ),
        proposal=proposal,
    )


async def _handle_save_annotation(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    paper_id = _resolve_target_paper_id(ctx, args)
    text = str(args.get("text") or "").strip()
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="保存批注需要明确的 paper_id。")
    if not text:
        return ToolResult(ok=False, summary="缺少批注原文", content="请提供批注原文 text。")
    page_number = args.get("page_number") if args.get("page_number") is not None else ctx.ephemeral_context.get("pageNumber")
    file_id = args.get("file_id") if args.get("file_id") is not None else ctx.ephemeral_context.get("fileId")
    payload = {
        "paperId": paper_id,
        "fileId": int(file_id) if file_id else None,
        "text": text,
        "translation": str(args.get("translation") or "").strip() or None,
        "note": str(args.get("note") or "").strip() or None,
        "pageNumber": int(page_number) if page_number else None,
        "color": str(args.get("color") or "#facc15").strip() or "#facc15",
    }
    page_hint = f"第 {payload['pageNumber']} 页" if payload["pageNumber"] else "当前论文"
    return await _dispatch_write_action(
        ctx,
        action_type="save_annotation",
        title=f"保存批注（{page_hint}）",
        summary=f"{text[:80]}{'...' if len(text) > 80 else ''}",
        payload=payload,
    )


async def _handle_edit_report_draft(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    paper_id = _resolve_target_paper_id(ctx, args)
    kind = str(args.get("kind") or "reading_report").strip()
    if kind not in {"pre_read", "reading_report"}:
        kind = "reading_report"
    mode = str(args.get("mode") or "append").strip().lower()
    if mode not in {"append", "replace"}:
        mode = "append"
    content = str(args.get("content") or "").strip()
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="写入报告需要明确的 paper_id。")
    if not content:
        return ToolResult(ok=False, summary="缺少报告内容", content="请提供要写入报告的 Markdown content。")

    kind_label = "预读卡片" if kind == "pre_read" else "阅读报告"
    mode_label = "替换" if mode == "replace" else "追加"
    payload = {
        "paperId": paper_id,
        "kind": kind,
        "mode": mode,
        "content": content,
    }
    return await _dispatch_write_action(
        ctx,
        action_type="edit_report_draft",
        title=f"{mode_label}到{kind_label}草稿",
        summary=f"将 {len(content)} 字 Markdown 内容{mode_label}至论文 #{paper_id} 的{kind_label}（写入前自动保留旧版快照）。",
        payload=payload,
    )


async def _handle_update_paper_meta(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    paper_id = _resolve_target_paper_id(ctx, args)
    if not paper_id:
        return ToolResult(ok=False, summary="缺少 paper_id", content="更新元数据需要明确的 paper_id。")
    add_tags = [str(t).strip() for t in (args.get("add_tags") or []) if str(t).strip()]
    add_collections = [str(c).strip() for c in (args.get("add_collections") or []) if str(c).strip()]
    read_status = str(args.get("read_status") or "").strip() or None
    if not add_tags and not add_collections and not read_status:
        return ToolResult(ok=False, summary="没有待更新字段", content="请至少指定 add_tags、add_collections 或 read_status 之一。")

    desc_parts = []
    if add_tags:
        desc_parts.append(f"追加标签：{', '.join(add_tags)}")
    if add_collections:
        desc_parts.append(f"追加集合：{', '.join(add_collections)}")
    if read_status:
        desc_parts.append(f"状态设为：{read_status}")
    payload = {
        "paperId": paper_id,
        "addTags": add_tags,
        "addCollections": add_collections,
        "readStatus": read_status,
    }
    return await _dispatch_write_action(
        ctx,
        action_type="update_paper_meta",
        title=f"更新论文 #{paper_id} 归类信息",
        summary="；".join(desc_parts),
        payload=payload,
    )


async def _handle_import_discovery_candidate(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    title = str(args.get("title") or "").strip()
    if not title:
        return ToolResult(ok=False, summary="缺少候选标题", content="导入外部候选论文必须提供 title。")
    candidate = {
        "title": title,
        "authors": [{"name": a} if isinstance(a, str) else a for a in (args.get("authors") or [])],
        "year": str(args.get("year") or "") or None,
        "doi": str(args.get("doi") or "") or None,
        "arxivId": str(args.get("arxiv_id") or args.get("arxivId") or "") or None,
        "venue": str(args.get("venue") or "") or None,
        "abstract": str(args.get("abstract") or "") or None,
        "source": str(args.get("source") or "arxiv"),
        "url": str(args.get("url") or "") or None,
        "pdfUrl": str(args.get("pdf_url") or args.get("pdfUrl") or "") or None,
    }
    download_pdf = bool(args.get("download_pdf", False))
    payload = {"candidate": candidate, "downloadPdf": download_pdf}
    return await _dispatch_write_action(
        ctx,
        action_type="import_discovery_candidate",
        title=f"导入论文《{title[:36]}》",
        summary=f"来源：{candidate['source']} | {'同时下载 PDF' if download_pdf else '仅导入元数据'}",
        payload=payload,
    )


def register_write_tools(registry: ToolRegistry) -> None:
    registry.register(
        ToolSpec(
            name="save_annotation",
            group="annotation_propose",
            label="保存论文批注",
            description="为论文保存一条批注（包含原文、页码、可选译文和笔记）。默认生成待确认提案，若开启自动写入则直接落库。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer"},
                    "text": {"type": "string", "description": "批注引用的原文片段。"},
                    "note": {"type": "string", "description": "精读笔记或点评。"},
                    "translation": {"type": "string", "description": "可选译文。"},
                    "page_number": {"type": "integer", "description": "所在页码。"},
                    "color": {"type": "string", "description": "高亮颜色 hex，默认 #facc15。"},
                },
                "required": ["text"],
            },
            scopes=("paper", "topic", "library", "global"),
            risk_level="write",
            handler=_handle_save_annotation,
        )
    )
    registry.register(
        ToolSpec(
            name="edit_report_draft",
            group="report_propose",
            label="写入报告草稿",
            description="将 Markdown 内容追加（append）或替换（replace）到论文的预读卡片或阅读报告草稿（自动备份旧版本）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer"},
                    "kind": {"type": "string", "enum": ["pre_read", "reading_report"], "description": "报告类型，默认 reading_report。"},
                    "mode": {"type": "string", "enum": ["append", "replace"], "description": "优先用 append 追加，仅明确要求重写时用 replace。"},
                    "content": {"type": "string", "description": "待写入的 Markdown 正文。"},
                },
                "required": ["content"],
            },
            scopes=("paper", "topic", "library", "global"),
            risk_level="write",
            handler=_handle_edit_report_draft,
        )
    )
    registry.register(
        ToolSpec(
            name="update_paper_meta",
            group="library_propose",
            label="更新标签与阅读状态",
            description="为论文追加标签、集合或更新阅读状态（不会覆盖原有标签/集合）。",
            parameters={
                "type": "object",
                "properties": {
                    "paper_id": {"type": "integer"},
                    "add_tags": {"type": "array", "items": {"type": "string"}},
                    "add_collections": {"type": "array", "items": {"type": "string"}},
                    "read_status": {"type": "string", "enum": ["unread", "skimming", "reading", "read", "reported"]},
                },
            },
            scopes=("paper", "topic", "library", "global"),
            risk_level="write",
            handler=_handle_update_paper_meta,
        )
    )
    registry.register(
        ToolSpec(
            name="import_discovery_candidate",
            group="discovery_propose",
            label="导入外部候选论文",
            description="将外部检索到的候选论文导入到本地文献库（自动去重，可选下载 PDF）。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "authors": {"type": "array", "items": {"type": "string"}},
                    "year": {"type": "string"},
                    "doi": {"type": "string"},
                    "arxiv_id": {"type": "string"},
                    "venue": {"type": "string"},
                    "abstract": {"type": "string"},
                    "source": {"type": "string"},
                    "url": {"type": "string"},
                    "pdf_url": {"type": "string"},
                    "download_pdf": {"type": "boolean"},
                },
                "required": ["title"],
            },
            scopes=("paper", "topic", "library", "global"),
            risk_level="write",
            handler=_handle_import_discovery_candidate,
        )
    )
