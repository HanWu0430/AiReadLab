from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from typing import Any, AsyncIterator, Awaitable, Callable

from ..database import connect, get_data_dir, json_dump, now_iso
from ..llm import DEFAULT_LLM_SETTINGS, LLMError
from ..secrets import load_settings_with_secrets
from .actions import create_action_proposal, execute_and_record_auto_action
from .llm_adapter import LLMDeltaEvent, LLMReasoningDeltaEvent, LLMTurnResult, ToolCallRequest, stream_llm_turn
from .models import EphemeralContextPayload
from .providers import ResolvedModelCandidate, resolve_model_candidates
from .sessions import (
    compact_session_memory_if_needed,
    get_agent_settings,
    get_session,
    load_conversation_history_for_llm,
    maybe_auto_title_session,
    resolve_effective_approval_mode,
)
from .skills.manager import get_skill, list_eligible_skills
from .skills.schema import CustomToolSpec, SkillDefinition
from .tools.registry import ToolContext, ToolRegistry, ToolResult, ToolSpec, build_default_registry


SSEEvent = tuple[str, dict[str, Any]]

logger = logging.getLogger(__name__)

_ACTIVE_TURNS: dict[str, dict[str, Any]] = {}
_ACTIVE_SESSION_TURNS: dict[str, set[str]] = {}


class _TurnCancelledSignal(BaseException):
    """Internal signal raised immediately when a turn is cancelled or the client disconnects."""


def is_turn_active(turn_id: str) -> bool:
    entry = _ACTIVE_TURNS.get(turn_id)
    return bool(entry and not entry["cancel_event"].is_set())


def request_cancel_session_turns(session_id: str) -> int:
    turn_ids = list(_ACTIVE_SESSION_TURNS.get(session_id) or ())
    cancelled_count = 0
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None
    for tid in turn_ids:
        entry = _ACTIVE_TURNS.get(tid)
        if not entry:
            continue
        ev: asyncio.Event = entry["cancel_event"]
        if not ev.is_set():
            target_loop = entry.get("loop")
            if target_loop is not None and target_loop is not current_loop and target_loop.is_running():
                target_loop.call_soon_threadsafe(ev.set)
            else:
                ev.set()
            cancelled_count += 1
    return cancelled_count


async def wait_session_turns_finished(session_id: str, timeout: float = 0.6) -> None:
    turn_ids = list(_ACTIVE_SESSION_TURNS.get(session_id) or ())
    entries = [_ACTIVE_TURNS[tid] for tid in turn_ids if tid in _ACTIVE_TURNS]
    if not entries:
        return
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    same_loop_events = [
        e["done_event"] for e in entries if e.get("loop") is current_loop
    ]
    cross_loop_events = [
        e["done_thread_event"] for e in entries if e.get("loop") is not current_loop
    ]
    if same_loop_events:
        try:
            await asyncio.wait_for(
                asyncio.gather(*(ev.wait() for ev in same_loop_events), return_exceptions=True),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            pass
    if cross_loop_events:
        deadline = time.monotonic() + timeout
        while any(not ev.is_set() for ev in cross_loop_events) and time.monotonic() < deadline:
            await asyncio.sleep(0.01)


def _register_active_turn(
    session_id: str,
    turn_id: str,
    cancel_event: asyncio.Event,
    done_event: asyncio.Event,
    done_thread_event: threading.Event,
) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    _ACTIVE_TURNS[turn_id] = {
        "session_id": session_id,
        "loop": loop,
        "cancel_event": cancel_event,
        "done_event": done_event,
        "done_thread_event": done_thread_event,
    }
    _ACTIVE_SESSION_TURNS.setdefault(session_id, set()).add(turn_id)


def _unregister_active_turn(
    session_id: str,
    turn_id: str,
    done_event: asyncio.Event,
    done_thread_event: threading.Event,
) -> None:
    _ACTIVE_TURNS.pop(turn_id, None)
    turns = _ACTIVE_SESSION_TURNS.get(session_id)
    if turns is not None:
        turns.discard(turn_id)
        if not turns:
            _ACTIVE_SESSION_TURNS.pop(session_id, None)
    done_event.set()
    done_thread_event.set()


def _mark_tool_call_cancelled(tool_row_id: int, started_mono: float) -> int:
    duration_ms = int((time.monotonic() - started_mono) * 1000)
    with connect() as conn:
        conn.execute(
            """
            UPDATE agent_tool_calls
            SET status = 'cancelled', result_summary = COALESCE(NULLIF(result_summary, ''), '已手动停止'), duration_ms = ?
            WHERE id = ? AND status = 'running'
            """,
            (duration_ms, tool_row_id),
        )
    return duration_ms


def _persist_turn_final_state(
    *,
    session_id: str,
    turn_id: str,
    assistant_msg_id: int,
    accumulated_answer_parts: list[str],
    accumulated_reasoning_parts: list[str],
    active_skill_id: str | None,
    all_citations: list[dict[str, Any]],
    all_suggestions: list[str],
    final_provider: str,
    final_model: str,
    final_status: str,
    error_message: str | None,
) -> None:
    final_content = "".join(accumulated_answer_parts).strip()
    final_reasoning = "\n\n".join(p for p in accumulated_reasoning_parts if p.strip()).strip()
    finish_now = now_iso()

    with connect() as conn:
        conn.execute(
            """
            UPDATE agent_messages
            SET content = ?, reasoning = ?, active_skill_id = ?, citations_json = ?, suggestions_json = ?,
                provider = ?, model = ?, status = ?, error = ?
            WHERE id = ?
            """,
            (
                final_content,
                final_reasoning,
                active_skill_id,
                json_dump(all_citations),
                json_dump(all_suggestions),
                final_provider,
                final_model,
                final_status,
                error_message,
                assistant_msg_id,
            ),
        )
        if final_status in {"cancelled", "error"}:
            fallback_summary = "已手动停止" if final_status == "cancelled" else "执行中断"
            conn.execute(
                """
                UPDATE agent_tool_calls
                SET status = ?, result_summary = COALESCE(NULLIF(result_summary, ''), ?)
                WHERE turn_id = ? AND status = 'running'
                """,
                ("cancelled" if final_status == "cancelled" else "error", fallback_summary, turn_id),
            )
        conn.execute("UPDATE agent_sessions SET updated_at = ? WHERE id = ?", (finish_now, session_id))
        if final_status == "completed":
            compact_session_memory_if_needed(conn, session_id)


async def _check_cancelled(
    cancel_event: asyncio.Event,
    is_disconnected: Callable[[], Awaitable[bool]] | None,
) -> bool:
    if cancel_event.is_set():
        return True
    if is_disconnected is not None:
        try:
            if await is_disconnected():
                cancel_event.set()
                return True
        except Exception:
            pass
    return False


async def _iter_stream_cancellable(
    stream: AsyncIterator[Any],
    *,
    cancel_event: asyncio.Event,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
    poll_interval: float = 0.25,
) -> AsyncIterator[Any]:
    """Yield items from an async stream, cancelling promptly on cancel_event or client disconnect."""
    it = stream.__aiter__()
    cancel_task = asyncio.create_task(cancel_event.wait())
    next_task: asyncio.Task[Any] | None = None
    closed_by_gen_exit = False
    try:
        while True:
            if await _check_cancelled(cancel_event, is_disconnected):
                raise _TurnCancelledSignal()
            next_task = asyncio.create_task(it.__anext__())
            while not next_task.done():
                await asyncio.wait(
                    {next_task, cancel_task},
                    timeout=poll_interval if is_disconnected is not None else None,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if cancel_event.is_set() or (
                    not next_task.done() and await _check_cancelled(cancel_event, is_disconnected)
                ):
                    next_task.cancel()
                    try:
                        await next_task
                    except (asyncio.CancelledError, StopAsyncIteration, Exception):
                        pass
                    raise _TurnCancelledSignal()
                if next_task.done():
                    break
            try:
                item = next_task.result()
            except StopAsyncIteration:
                break
            finally:
                next_task = None
            yield item
    except GeneratorExit:
        closed_by_gen_exit = True
        raise
    finally:
        cancel_task.cancel()
        if next_task is not None and not next_task.done():
            next_task.cancel()
        if not closed_by_gen_exit:
            aclose = getattr(it, "aclose", None)
            if callable(aclose):
                try:
                    await aclose()
                except Exception:
                    pass


def _resolve_pdf_path_for_context(paper_id: int | None, file_id: int | None) -> str | None:
    if not paper_id:
        return None
    with connect() as conn:
        if file_id:
            row = conn.execute(
                "SELECT path FROM paper_files WHERE id = ? AND paper_id = ?",
                (file_id, paper_id),
            ).fetchone()
            if row and row["path"]:
                return str(row["path"])
        row = conn.execute(
            "SELECT path FROM paper_files WHERE paper_id = ? ORDER BY id ASC LIMIT 1",
            (paper_id,),
        ).fetchone()
        return str(row["path"]) if row and row["path"] else None


def _build_custom_script_tool_specs(skill: SkillDefinition) -> list[ToolSpec]:
    if not skill.custom_tools or skill.trust_status != "trusted":
        return []
    specs: list[ToolSpec] = []
    for ct in skill.custom_tools:
        def _make_handler(custom_tool: CustomToolSpec, parent_skill: SkillDefinition):
            async def _handler(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
                paper_id = args.get("paper_id") or (ctx.scope_id if ctx.scope_type == "paper" else ctx.ephemeral_context.get("paperId"))
                file_id = args.get("file_id") or ctx.ephemeral_context.get("fileId")
                script_ctx = {
                    "dataDir": str(get_data_dir()),
                    "scopeType": ctx.scope_type,
                    "scopeId": ctx.scope_id,
                    "paperId": int(paper_id) if paper_id else None,
                    "fileId": int(file_id) if file_id else None,
                    "pageNumber": ctx.ephemeral_context.get("pageNumber"),
                    "pdfPath": _resolve_pdf_path_for_context(int(paper_id) if paper_id else None, int(file_id) if file_id else None),
                    "topicId": ctx.scope_id if ctx.scope_type == "topic" else ctx.ephemeral_context.get("topicId"),
                }
                payload = {
                    "skillId": parent_skill.id,
                    "toolName": custom_tool.name,
                    "entry": custom_tool.entry,
                    "runtime": custom_tool.runtime,
                    "arguments": args,
                    "context": script_ctx,
                }
                if ctx.approval_mode == "full_auto":
                    executed = await execute_and_record_auto_action(
                        session_id=ctx.session_id,
                        message_id=ctx.assistant_message_id,
                        turn_id=ctx.turn_id,
                        action_type="skill_script",
                        title=f"运行脚本工具 `{custom_tool.name}`",
                        summary=f"Skill `{parent_skill.name}` ({custom_tool.runtime}: {custom_tool.entry})",
                        payload=payload,
                    )
                    ok = executed["status"] == "applied"
                    output = (executed.get("result") or {}).get("output") or {}
                    citations = output.get("citations") if isinstance(output, dict) and isinstance(output.get("citations"), list) else []
                    content_str = json.dumps(output if ok else {"error": executed.get("error")}, ensure_ascii=False)[:8_000]
                    return ToolResult(
                        ok=ok,
                        summary=f"[自动执行脚本] {executed.get('result', {}).get('summary') if ok else executed.get('error')}",
                        content=content_str,
                        citations=citations,
                        executed_action=executed,
                    )

                with connect() as conn:
                    proposal = create_action_proposal(
                        conn,
                        session_id=ctx.session_id,
                        message_id=ctx.assistant_message_id,
                        turn_id=ctx.turn_id,
                        action_type="skill_script",
                        title=f"运行自定义脚本 `{custom_tool.name}`",
                        summary=f"来自 Skill `{parent_skill.name}` · {custom_tool.runtime} {custom_tool.entry}",
                        payload=payload,
                        execution_mode="confirmed",
                    )
                return ToolResult(
                    ok=True,
                    summary=f"已生成自定义脚本待确认提案：{custom_tool.name}",
                    content=(
                        f"自定义脚本工具 `{custom_tool.name}` 已生成操作提案（ID: {proposal['id']}）。"
                        "当前审批模式不是“完全自动”，脚本尚未执行；请提示用户核对参数后点击确认卡片执行。"
                    ),
                    proposal=proposal,
                )

            return _handler

        specs.append(
            ToolSpec(
                name=ct.name,
                group=f"skill:{skill.id}",
                label=f"脚本：{ct.name}",
                description=f"[自定义 Skill `{skill.name}` 脚本工具] {ct.description}",
                parameters=ct.parameters,
                scopes=tuple(skill.scopes),
                requires_knowledge_mode=skill.requires_knowledge_mode,
                risk_level="custom_script",
                handler=_make_handler(ct, skill),
            )
        )
    return specs


def _load_library_taxonomy_hint(conn: Any) -> str:
    col_rows = conn.execute(
        """
        SELECT c.name AS name, COUNT(DISTINCT pc.paper_id) AS cnt
        FROM collections c
        JOIN paper_collections pc ON pc.collection_id = c.id
        GROUP BY c.name
        ORDER BY cnt DESC, c.name ASC
        LIMIT 20
        """
    ).fetchall()
    tag_rows = conn.execute(
        """
        SELECT t.name AS name, COUNT(DISTINCT pt.paper_id) AS cnt
        FROM tags t
        JOIN paper_tags pt ON pt.tag_id = t.id
        GROUP BY t.name
        ORDER BY cnt DESC, t.name ASC
        LIMIT 20
        """
    ).fetchall()
    parts: list[str] = []
    if col_rows:
        parts.append("可用集合(collection)：" + "、".join(f"{r['name']}({r['cnt']}篇)" for r in col_rows))
    if tag_rows:
        parts.append("可用标签(tag)：" + "、".join(f"{r['name']}({r['cnt']}篇)" for r in tag_rows))
    return "；".join(parts)


def _load_knowledge_coverage_hint(
    conn: Any,
    *,
    scope_type: str,
    scope_id: int | None,
) -> str:
    from backend.app import main as main_app

    total_papers = int(conn.execute("SELECT COUNT(*) AS c FROM papers").fetchone()["c"] or 0)
    chunk_row = conn.execute(
        "SELECT COUNT(*) AS chunks, COUNT(DISTINCT paper_id) AS papers FROM knowledge_chunks"
    ).fetchone()
    chunks = int(chunk_row["chunks"] or 0) if chunk_row else 0
    covered_papers = int(chunk_row["papers"] or 0) if chunk_row else 0

    emb_settings = main_app._normalize_embedding_settings(
        load_settings_with_secrets(conn, "embedding", main_app.DEFAULT_EMBEDDING_SETTINGS)
    )
    provider = emb_settings["embeddingProvider"]
    model = emb_settings["embeddingModel"]
    emb_err = main_app._embedding_configuration_error(emb_settings)
    if emb_err is None:
        vec_row = conn.execute(
            """
            SELECT COUNT(DISTINCT kc.id) AS cnt
            FROM knowledge_chunks kc
            JOIN knowledge_embeddings ke
              ON ke.chunk_id = kc.id
             AND ke.provider = ?
             AND ke.model = ?
             AND ke.status = 'ready'
             AND ke.content_hash = kc.content_hash
            """,
            (provider, model),
        ).fetchone()
        ready_vecs = int(vec_row["cnt"] or 0) if vec_row else 0
        vec_desc = f"语义模型 `{model}` 已向量化 {ready_vecs}/{chunks} 块"
    else:
        vec_desc = "语义向量未配置（当前仅使用 FTS5 BM25 关键词检索）"

    parts = [f"库内 {total_papers} 篇论文中 {covered_papers} 篇已建块（共 {chunks} 块）；{vec_desc}"]
    if main_app._reranker_configuration_error(emb_settings) is None:
        parts.append(f"两阶段 Reranker 精排已启用（`{emb_settings.get('rerankerModel')}`）")
    topic_rows = conn.execute("SELECT id, name FROM research_topics ORDER BY updated_at DESC, id DESC LIMIT 5").fetchall()
    if topic_rows:
        topic_list = "、".join(f"#{r['id']}《{r['name']}》" for r in topic_rows)
        parts.append(f"已有研究主题：{topic_list}（可用 `get_topic_overview` / `save_topic_synthesis` 读写综述）")
    if scope_type == "paper" and scope_id:
        p_chunks = int(
            conn.execute("SELECT COUNT(*) AS c FROM knowledge_chunks WHERE paper_id = ?", (int(scope_id),)).fetchone()["c"] or 0
        )
        parts.append(f"当前论文已建 {p_chunks} 个知识块（可用 `search_paper_context` 进行中英混合检索）")
    return "；".join(parts)


def _build_system_prompt(
    *,
    session: dict[str, Any],
    approval_mode: str,
    memory_summary: str,
    ephemeral_context: dict[str, Any],
    eligible_skills: list[SkillDefinition],
    active_skill: SkillDefinition | None,
    library_taxonomy_hint: str = "",
    knowledge_coverage_hint: str = "",
) -> str:
    scope_type = session["scopeType"]
    scope_id = session["scopeId"]
    scope_label = session["scopeLabel"]

    approval_desc_map = {
        "confirm": "每次确认（写操作与自定义脚本生成待确认提案）",
        "auto_write": "自动执行内置写入（批注/报告/标签/导入可直接生效；自定义脚本仍需确认）",
        "full_auto": "完全自动执行（内置写入与已信任自定义脚本可直接生效）",
    }
    approval_desc = approval_desc_map.get(approval_mode, approval_desc_map["confirm"])

    scope_line = {
        "paper": f"当前会话作用域：单篇论文（paper_id={scope_id}，标题《{scope_label}》）。默认围绕这篇论文展开，除非用户明确询问其他论文。",
        "topic": f"当前会话作用域：研究主题（topic_id={scope_id}，主题《{scope_label}》）。检索证据时默认限定在该主题论文范围内。",
        "library": "当前会话作用域：本地文献库。可检索、对比和筛选用户的个人文献库。",
        "global": "当前会话作用域：全局研究助手。可根据用户问题结合文献库、当前打开论文或外部学术检索作答。",
    }.get(scope_type, "当前会话作用域：全局研究助手。")

    lines = [
        "你是艾瑞德（AiReadLab）学术研究与论文精读 Agent 助手。",
        "",
        "## 核心原则",
        "1. **证据优先，严禁编造**：回答论文内容、实验指标或跨论文对比前，先调用工具读取大纲、页码正文、批注或知识库证据；材料不足时必须明确指出“材料不足”，绝不编造不存在的结论或页码。",
        "2. **先检索定位、再邻域/按页精读**：跨库或长论文定位问题时，优先在 `search_knowledge_base` 或 `search_paper_context` 中同时传入中英双语检索词；若检索返回的知识块被公式或实验表截断，可调用 `expand_chunk_context(chunk_id=...)` 展开前后文或用 `read_paper_pages` 精读对应页码。若 `get_paper_outline` 返回 `hasParsedText=false`，请勿继续调用 `read_paper_pages` / `read_paper_section`，直接基于摘要、批注与知识库已有信息作答。",
        "3. **标注可追溯来源**：关键结论后尽量标明出处，例如 `[第 X 页]` 或 `[论文标题, 第 X 页]`。",
        "4. **外部文献检索与结构化筛选**：当用户希望从外部学术库查找、发现或筛选一批相关论文（尤其涉及主题调研、年份限定或指定篇数）时，优先调用 `search_and_rank_papers` 生成可交互的 `.papertable` 文献表，并在正文中简洁汇报扩展检索词、各源召回与去重漏斗统计、相关性分布及数据源限制说明，无需重复粘贴每篇长摘要。追问已有表内论文对比时可调用 `get_papertable`；当用户要求按研究方法、数据集、指标或自定义维度整理已有文献表时，调用 `add_papertable_columns` 动态抽列；当用户要求在已有表中剔除低分、仅保留有 PDF 或按条件筛选重排时，调用 `filter_papertable` 同步更新表格。",
        "5. **用清晰的中文 Markdown 组织回答**，结构紧凑、学术准确。",
        "",
        "## 当前运行环境",
        f"- {scope_line}",
        "- 检索范围：支持跨论文混合检索与按集合/标签分组检索",
        f"- 执行审批模式：{approval_desc}",
    ]

    if session.get("scopeOrphaned"):
        lines.append("- 注意：该会话原本绑定的论文或主题已从本地库移除，请提醒用户并仅基于历史上下文或其他可用资料作答。")

    # Ephemeral reading context
    ep_parts = []
    if ephemeral_context.get("paperId"):
        ep_parts.append(f"当前打开论文 ID: {ephemeral_context['paperId']}")
    if ephemeral_context.get("pageNumber"):
        ep_parts.append(f"当前阅读页码: 第 {ephemeral_context['pageNumber']} 页")
    if ephemeral_context.get("activeReportKind"):
        ep_parts.append(f"当前报告页签: {ephemeral_context['activeReportKind']}")
    if ephemeral_context.get("collectionFilter"):
        ep_parts.append(f"当前文献库集合筛选: {ephemeral_context['collectionFilter']}")
    if ephemeral_context.get("tagFilter"):
        ep_parts.append(f"当前文献库标签筛选: {ephemeral_context['tagFilter']}")
    if ephemeral_context.get("libraryQuery"):
        ep_parts.append(f"当前文献库搜索词: {ephemeral_context['libraryQuery']}")
    if ephemeral_context.get("activeTab") == "discovery":
        ep_parts.append("当前位于外部文献发现（AI 文献检索）工作台")
    if ephemeral_context.get("activePapertableId"):
        ep_parts.append(f"当前正在查看文献表 ID: {ephemeral_context['activePapertableId']}")
    if ep_parts:
        lines.append(f"- 实时界面上下文：{'；'.join(ep_parts)}")
    if library_taxonomy_hint:
        lines.append(f"- 文献库归类概览：{library_taxonomy_hint}（用户询问某个集合或标签下的论文时，直接将其传给 `search_knowledge_base` 或 `search_library_papers` 的 `collection` / `tag` 参数）")
    if knowledge_coverage_hint:
        lines.append(f"- 知识库索引概览：{knowledge_coverage_hint}")

    if ephemeral_context.get("selectedText"):
        selected = str(ephemeral_context["selectedText"]).strip()[:2000]
        lines.append(f"\n### 用户当前在 PDF 中划选的文本\n> {selected}")

    if memory_summary.strip():
        lines.append(f"\n## 历史对话摘要（已压缩）\n{memory_summary.strip()}")

    if eligible_skills:
        lines.append("\n## 可按需激活的 Skill 目录")
        lines.append("当用户意图高度匹配以下某个 Skill 时，可调用 `activate_skill(skill_id=...)` 加载其专业步骤和专属工具：")
        for s in eligible_skills:
            slash_hint = f"（快捷命令 `{s.slash}`）" if s.slash else ""
            lines.append(f"- `{s.id}`：{s.name}{slash_hint} — {s.description}")

    if active_skill is not None:
        lines.append(f"\n## 当前已激活 Skill：{active_skill.name} (`{active_skill.id}`)")
        lines.append(active_skill.body)

    return "\n".join(lines)


def _match_slash_skill(
    raw_input: str,
    eligible_skills: list[SkillDefinition],
    all_skills: list[SkillDefinition],
) -> tuple[SkillDefinition | None, str, str | None]:
    """Check if user input starts with `/command`. Returns (skill, remaining_input, blocked_reason)."""
    stripped = (raw_input or "").strip()
    if not stripped.startswith("/"):
        return None, stripped, None
    parts = stripped.split(None, 1)
    cmd = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""

    for skill in eligible_skills:
        if (skill.slash and skill.slash.lower() == cmd) or f"/{skill.id.lower()}" == cmd:
            return skill, rest or f"请执行 Skill「{skill.name}」。", None

    # Check if user invoked a known but currently ineligible skill (e.g. untrusted or out of scope)
    for skill in all_skills:
        if (skill.slash and skill.slash.lower() == cmd) or f"/{skill.id.lower()}" == cmd:
            if not skill.enabled:
                return None, stripped, f"Skill「{skill.name}」当前处于禁用状态，请先在 Skill 管理中启用。"
            if skill.has_code and skill.trust_status != "trusted":
                return None, stripped, f"Skill「{skill.name}」包含可执行脚本且尚未信任（或脚本已变更），请先在 Skill 管理中审核源码并信任。"
            return None, stripped, f"Skill「{skill.name}」不适用于当前会话作用域。"
    return None, stripped, None


def _dedupe_citations(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {
        (c.get("paperId"), c.get("sourceType"), c.get("pageNumber"), c.get("chunkId"), c.get("sectionId"), c.get("annotationId"), c.get("title"))
        for c in existing
    }
    added: list[dict[str, Any]] = []
    for item in incoming:
        if not isinstance(item, dict):
            continue
        key = (
            item.get("paperId"),
            item.get("sourceType"),
            item.get("pageNumber"),
            item.get("chunkId"),
            item.get("sectionId"),
            item.get("annotationId"),
            item.get("title"),
        )
        if key in seen:
            continue
        seen.add(key)
        indexed = {**item, "index": len(existing) + len(added) + 1}
        added.append(indexed)
    return added


def _heal_orphaned_streaming_messages_best_effort(session_id: str, *, error_message: str) -> None:
    """Mark abandoned streaming assistant rows as errored if a turn fails before completion."""
    try:
        with connect() as conn:
            stale_rows = conn.execute(
                """
                SELECT id, turn_id FROM agent_messages
                WHERE session_id = ? AND role = 'assistant' AND status = 'streaming'
                """,
                (session_id,),
            ).fetchall()
            for row in stale_rows:
                tid = str(row["turn_id"])
                if not is_turn_active(tid):
                    conn.execute(
                        """
                        UPDATE agent_messages
                        SET status = 'error', error = COALESCE(NULLIF(error, ''), ?)
                        WHERE id = ? AND status = 'streaming'
                        """,
                        (error_message, int(row["id"])),
                    )
                    conn.execute(
                        """
                        UPDATE agent_tool_calls
                        SET status = 'error', result_summary = COALESCE(NULLIF(result_summary, ''), '执行中断')
                        WHERE turn_id = ? AND status = 'running'
                        """,
                        (tid,),
                    )
    except Exception:
        logger.exception("Failed best-effort healing for orphaned streaming message (session_id=%s)", session_id)


async def run_agent_turn_stream(
    *,
    session_id: str,
    user_input: str,
    skill_id: str | None = None,
    approval_mode_override: str | None = None,
    model_selection_override: str | None = None,
    thinking_mode: str = "off",
    ephemeral_context: EphemeralContextPayload | dict[str, Any] | None = None,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
    registry: ToolRegistry | None = None,
) -> AsyncIterator[SSEEvent]:
    """Run one agent turn stream, guaranteeing uncaught setup/teardown errors emit an SSE error event."""
    try:
        async for event_type, data in _run_agent_turn_stream_impl(
            session_id=session_id,
            user_input=user_input,
            skill_id=skill_id,
            approval_mode_override=approval_mode_override,
            model_selection_override=model_selection_override,
            thinking_mode=thinking_mode,
            ephemeral_context=ephemeral_context,
            is_disconnected=is_disconnected,
            registry=registry,
        ):
            yield (event_type, data)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.exception("Unhandled exception in run_agent_turn_stream (session_id=%s)", session_id)
        _heal_orphaned_streaming_messages_best_effort(session_id, error_message=str(exc))
        yield ("error", {"message": f"助手执行异常：{exc}", "recoverable": True})


async def _run_agent_turn_stream_impl(
    *,
    session_id: str,
    user_input: str,
    skill_id: str | None = None,
    approval_mode_override: str | None = None,
    model_selection_override: str | None = None,
    thinking_mode: str = "off",
    ephemeral_context: EphemeralContextPayload | dict[str, Any] | None = None,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
    registry: ToolRegistry | None = None,
) -> AsyncIterator[SSEEvent]:
    effective_thinking_mode = thinking_mode if thinking_mode in {"auto", "on", "off"} else "off"
    clean_input = (user_input or "").strip()
    if not clean_input:
        yield ("error", {"message": "请输入要发送给助手的消息。", "recoverable": True})
        return

    ep_dict = (
        ephemeral_context.model_dump(exclude_none=True)
        if isinstance(ephemeral_context, EphemeralContextPayload)
        else (dict(ephemeral_context) if isinstance(ephemeral_context, dict) else {})
    )
    tool_registry = registry or build_default_registry()

    with connect() as conn:
        session = get_session(conn, session_id)
        agent_settings = get_agent_settings(conn)
        effective_approval = resolve_effective_approval_mode(conn, session.get("approvalMode"), approval_mode_override)
        eligible_skills = list_eligible_skills(
            conn,
            scope_type=session["scopeType"],
            knowledge_mode_enabled=True,
        )
        from .skills.manager import load_all_skills

        full_skills = load_all_skills(conn)
        memory_summary, history_messages = load_conversation_history_for_llm(conn, session_id)
        library_taxonomy_hint = _load_library_taxonomy_hint(conn)
        knowledge_coverage_hint = _load_knowledge_coverage_hint(
            conn,
            scope_type=session["scopeType"],
            scope_id=session["scopeId"],
        )

    # Resolve explicit skill (skillId -> slash command -> session pinnedSkillId)
    active_skill: SkillDefinition | None = None
    effective_user_input = clean_input

    if skill_id:
        with connect() as conn:
            candidate = get_skill(conn, skill_id.strip().lower())
        if not candidate:
            yield ("error", {"message": f"指定的 Skill 不存在：{skill_id}", "recoverable": True})
            return
        if not candidate.enabled:
            yield ("error", {"message": f"Skill「{candidate.name}」已禁用。", "recoverable": True})
            return
        if candidate.has_code and candidate.trust_status != "trusted":
            yield ("error", {"message": f"Skill「{candidate.name}」包含脚本且尚未通过信任审核，请先在 Skill 管理中审核源码并信任。", "recoverable": True})
            return
        active_skill = candidate
    else:
        matched_skill, rest_input, blocked_reason = _match_slash_skill(clean_input, eligible_skills, full_skills)
        if blocked_reason:
            yield ("error", {"message": blocked_reason, "recoverable": True})
            return
        if matched_skill is not None:
            active_skill = matched_skill
            effective_user_input = rest_input
        elif session.get("pinnedSkillId"):
            pinned = next((s for s in eligible_skills if s.id == session["pinnedSkillId"]), None)
            if pinned:
                active_skill = pinned

    turn_id = uuid.uuid4().hex
    now = now_iso()

    # Persist user message + placeholder assistant message
    with connect() as conn:
        user_cur = conn.execute(
            """
            INSERT INTO agent_messages(
                session_id, turn_id, role, content, active_skill_id,
                context_json, citations_json, status, created_at
            ) VALUES (?, ?, 'user', ?, ?, ?, '[]', 'completed', ?)
            """,
            (session_id, turn_id, clean_input, active_skill.id if active_skill else None, json_dump(ep_dict), now),
        )
        user_msg_id = int(user_cur.lastrowid)
        asst_cur = conn.execute(
            """
            INSERT INTO agent_messages(
                session_id, turn_id, role, content, active_skill_id,
                context_json, citations_json, status, created_at
            ) VALUES (?, ?, 'assistant', '', ?, '{}', '[]', 'streaming', ?)
            """,
            (session_id, turn_id, active_skill.id if active_skill else None, now),
        )
        assistant_msg_id = int(asst_cur.lastrowid)
        maybe_auto_title_session(conn, session_id, clean_input)
        conn.execute("UPDATE agent_sessions SET updated_at = ? WHERE id = ?", (now, session_id))

    effective_model_selection = (model_selection_override or session.get("modelOverride") or "auto").strip() or "auto"
    selected_text_len = len(str(ep_dict.get("selectedText") or ""))
    with connect() as conn:
        model_candidates: list[ResolvedModelCandidate] = resolve_model_candidates(
            conn,
            selection=effective_model_selection,
            user_input=effective_user_input,
            scope_type=session["scopeType"],
            skill_model_tier=active_skill.model_tier if active_skill else None,
            selected_text_len=selected_text_len,
        )
    active_candidate_idx = 0
    active_candidate = model_candidates[0]

    yield (
        "turn_start",
        {
            "sessionId": session_id,
            "turnId": turn_id,
            "userMessageId": user_msg_id,
            "assistantMessageId": assistant_msg_id,
            "approvalMode": effective_approval,
        },
    )

    yield (
        "model_selected",
        {
            "providerId": active_candidate.provider_id,
            "providerName": active_candidate.provider_name,
            "model": active_candidate.model,
            "tier": active_candidate.tier,
            "reason": active_candidate.route_reason,
            "isFallback": active_candidate.is_fallback,
        },
    )

    if active_skill is not None:
        yield (
            "skill_activated",
            {
                "skillId": active_skill.id,
                "name": active_skill.name,
                "slash": active_skill.slash,
            },
        )

    max_steps = active_skill.max_steps if active_skill else int(agent_settings.get("maxSteps") or 10)
    max_steps = max(2, min(max_steps, 16))
    tool_mode = str(agent_settings.get("toolMode") or "auto")

    all_citations: list[dict[str, Any]] = []
    all_papertables: list[dict[str, Any]] = []
    all_suggestions: list[str] = []
    accumulated_answer_parts: list[str] = []
    accumulated_reasoning_parts: list[str] = []
    seen_tool_signatures: set[str] = set()
    turn_auto_parsed_paper_ids: set[int] = set()
    final_provider = active_candidate.provider_name
    final_model = active_candidate.model
    used_fallback = False

    def _on_activate_skill(new_skill: SkillDefinition) -> None:
        nonlocal active_skill, max_steps
        active_skill = new_skill
        max_steps = max(max_steps, min(new_skill.max_steps + 1, 16))

    system_prompt = _build_system_prompt(
        session=session,
        approval_mode=effective_approval,
        memory_summary=memory_summary,
        ephemeral_context=ep_dict,
        eligible_skills=eligible_skills,
        active_skill=active_skill,
        library_taxonomy_hint=library_taxonomy_hint,
        knowledge_coverage_hint=knowledge_coverage_hint,
    )
    llm_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    llm_messages.extend(history_messages)
    llm_messages.append({"role": "user", "content": effective_user_input})

    step_count = 0
    cancelled = False
    error_message: str | None = None
    needs_final_synthesis = False
    last_openai_tools: list[dict[str, Any]] = []
    finalized = False
    active_step_deltas: list[str] = []
    active_step_reasoning_deltas: list[str] = []

    cancel_event = asyncio.Event()
    done_event = asyncio.Event()
    done_thread_event = threading.Event()
    _register_active_turn(session_id, turn_id, cancel_event, done_event, done_thread_event)

    try:
        try:
            step = 0
            while step < max_steps:
                step += 1
                step_count = step
                if await _check_cancelled(cancel_event, is_disconnected):
                    cancelled = True
                    break

                extra_custom_specs = _build_custom_script_tool_specs(active_skill) if active_skill else []
                resolved_specs = tool_registry.resolve(
                    scope_type=session["scopeType"],
                    knowledge_mode_enabled=True,
                    active_skill=active_skill,
                    extra_specs=extra_custom_specs,
                    max_tools=16,
                )
                spec_by_name = {spec.name: spec for spec in resolved_specs}
                openai_tools = [spec.to_openai_schema() for spec in resolved_specs]
                last_openai_tools = openai_tools

                if step == 1:
                    yield ("status", {"phase": "thinking", "text": "正在分析问题并规划步骤...", "step": step})

                turn_result: LLMTurnResult | None = None
                active_step_deltas = []
                active_step_reasoning_deltas = []
                emitted_reasoning_sep = False
                # Failover loop across resolved primary + fallback candidates
                last_llm_error: LLMError | None = None
                while active_candidate_idx < len(model_candidates):
                    candidate = model_candidates[active_candidate_idx]
                    candidate_settings = {**candidate.llm_settings, "thinkingMode": effective_thinking_mode}
                    active_step_deltas = []
                    active_step_reasoning_deltas = []
                    emitted_reasoning_sep = False
                    turn_result = None
                    try:
                        async for event in _iter_stream_cancellable(
                            stream_llm_turn(
                                candidate_settings,
                                llm_messages,
                                tools=openai_tools,
                                tool_mode=tool_mode,
                            ),
                            cancel_event=cancel_event,
                            is_disconnected=is_disconnected,
                        ):
                            if isinstance(event, LLMReasoningDeltaEvent):
                                if event.text:
                                    if not emitted_reasoning_sep and accumulated_reasoning_parts:
                                        emitted_reasoning_sep = True
                                        yield ("reasoning_delta", {"text": "\n\n", "step": step})
                                    active_step_reasoning_deltas.append(event.text)
                                    yield ("reasoning_delta", {"text": event.text, "step": step})
                            elif isinstance(event, LLMDeltaEvent):
                                if event.text:
                                    active_step_deltas.append(event.text)
                                    yield ("delta", {"text": event.text})
                            elif isinstance(event, LLMTurnResult):
                                turn_result = event
                        final_provider = candidate.provider_name
                        final_model = (turn_result.model if turn_result and turn_result.model else candidate.model)
                        last_llm_error = None
                        break
                    except _TurnCancelledSignal:
                        cancelled = True
                        last_llm_error = None
                        break
                    except LLMError as exc:
                        last_llm_error = exc
                        # Only failover cleanly if no partial text/reasoning delta was emitted yet
                        if active_step_deltas or active_step_reasoning_deltas or active_candidate_idx + 1 >= len(model_candidates):
                            raise
                        active_candidate_idx += 1
                        next_cand = model_candidates[active_candidate_idx]
                        used_fallback = True
                        yield (
                            "status",
                            {
                                "phase": "failover",
                                "text": f"线路「{candidate.provider_name} / {candidate.model}」调用失败，已自动切换至备用线路「{next_cand.provider_name} / {next_cand.model}」",
                                "step": step,
                            },
                        )
                        yield (
                            "model_selected",
                            {
                                "providerId": next_cand.provider_id,
                                "providerName": next_cand.provider_name,
                                "model": next_cand.model,
                                "tier": next_cand.tier,
                                "reason": f"主线路失败（{str(exc)[:80]}），已自动回退",
                                "isFallback": True,
                            },
                        )
                if last_llm_error is not None:
                    raise last_llm_error

                if cancelled:
                    if active_step_reasoning_deltas:
                        accumulated_reasoning_parts.append("".join(active_step_reasoning_deltas))
                        active_step_reasoning_deltas = []
                    if active_step_deltas:
                        accumulated_answer_parts.append("".join(active_step_deltas))
                        active_step_deltas = []
                    break

                if turn_result is None:
                    break

                final_model = turn_result.model or final_model
                used_fallback = used_fallback or turn_result.used_fallback

                step_reasoning = (getattr(turn_result, "reasoning", "") or "".join(active_step_reasoning_deltas)).strip()
                active_step_reasoning_deltas = []
                if step_reasoning:
                    accumulated_reasoning_parts.append(step_reasoning)

                step_text = turn_result.content or "".join(active_step_deltas)
                if not turn_result.tool_calls:
                    active_step_deltas = []
                    if step_text.strip():
                        accumulated_answer_parts.append(step_text)
                    elif step > 1:
                        needs_final_synthesis = True
                    break

                if active_step_deltas:
                    accumulated_answer_parts.append("".join(active_step_deltas) + "\n\n")
                    active_step_deltas = []
                    yield ("delta", {"text": "\n\n"})
                else:
                    active_step_deltas = []

                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": step_text,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": tc.raw_arguments or json.dumps(tc.arguments, ensure_ascii=False),
                                },
                            }
                            for tc in turn_result.tool_calls
                        ],
                    }
                )

                # Execute each requested tool sequentially to preserve DB consistency and clear streaming timeline
                for tc in turn_result.tool_calls:
                    if await _check_cancelled(cancel_event, is_disconnected):
                        cancelled = True
                        break
                    spec = spec_by_name.get(tc.name)
                    label = (spec.label if spec and spec.label else tc.name)
                    yield (
                        "tool_call_start",
                        {
                            "callId": tc.id,
                            "toolName": tc.name,
                            "label": label,
                            "arguments": tc.arguments,
                        },
                    )

                    started_mono = time.monotonic()
                    with connect() as conn:
                        tc_cur = conn.execute(
                            """
                            INSERT INTO agent_tool_calls(
                                session_id, message_id, turn_id, call_id, tool_name,
                                arguments_json, status, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, 'running', ?)
                            """,
                            (session_id, assistant_msg_id, turn_id, tc.id, tc.name, json_dump(tc.arguments), now_iso()),
                        )
                        tool_row_id = int(tc_cur.lastrowid)

                    sig = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True, ensure_ascii=False)}"
                    if sig in seen_tool_signatures:
                        result = ToolResult(
                            ok=True,
                            summary="跳过重复调用（已有相同结果）",
                            content="本轮已使用完全相同的参数调用过该工具，请勿重复查询；请基于之前返回的结果直接作答或调整查询参数。",
                        )
                    elif spec is None:
                        result = ToolResult(
                            ok=False,
                            summary=f"工具 `{tc.name}` 当前不可用",
                            content=f"工具 `{tc.name}` 在当前作用域或模式下不可用，请仅使用当前提供的工具列表。",
                        )
                    else:
                        seen_tool_signatures.add(sig)
                        progress_queue: asyncio.Queue[SSEEvent | None] = asyncio.Queue()

                        async def _on_progress(phase: str, text: str) -> None:
                            await progress_queue.put(("status", {"phase": phase, "text": text, "step": step}))

                        async def _on_sse_event(event_name: str, data: dict[str, Any]) -> None:
                            await progress_queue.put((event_name, data))

                        tool_ctx = ToolContext(
                            session_id=session_id,
                            turn_id=turn_id,
                            assistant_message_id=assistant_msg_id,
                            scope_type=session["scopeType"],
                            scope_id=session["scopeId"],
                            knowledge_mode_enabled=True,
                            approval_mode=effective_approval,
                            ephemeral_context=ep_dict,
                            active_skill=active_skill,
                            skill_python_path=str(agent_settings.get("skillPythonPath") or ""),
                            on_activate_skill=_on_activate_skill,
                            on_progress=_on_progress,
                            on_sse_event=_on_sse_event,
                            auto_parsed_paper_ids=turn_auto_parsed_paper_ids,
                        )

                        async def _run_tool_task() -> ToolResult:
                            try:
                                return await spec.handler(tool_ctx, tc.arguments)
                            except asyncio.CancelledError:
                                raise
                            except Exception as exc:
                                return ToolResult(
                                    ok=False,
                                    summary=f"工具执行出错：{exc}",
                                    content=f"工具 `{tc.name}` 执行异常：{exc}",
                                )
                            finally:
                                await progress_queue.put(None)

                        tool_task = asyncio.create_task(_run_tool_task())
                        cancel_wait_task = asyncio.create_task(cancel_event.wait())
                        get_task: asyncio.Task[SSEEvent | None] | None = None
                        try:
                            while True:
                                if await _check_cancelled(cancel_event, is_disconnected):
                                    raise _TurnCancelledSignal()
                                get_task = asyncio.create_task(progress_queue.get())
                                while not get_task.done():
                                    await asyncio.wait(
                                        {get_task, cancel_wait_task},
                                        timeout=0.25 if is_disconnected is not None else None,
                                        return_when=asyncio.FIRST_COMPLETED,
                                    )
                                    if cancel_event.is_set() or (
                                        not get_task.done() and await _check_cancelled(cancel_event, is_disconnected)
                                    ):
                                        get_task.cancel()
                                        try:
                                            await get_task
                                        except (asyncio.CancelledError, Exception):
                                            pass
                                        raise _TurnCancelledSignal()
                                    if get_task.done():
                                        break
                                progress_evt = get_task.result()
                                get_task = None
                                if progress_evt is None:
                                    break
                                yield progress_evt
                            result = await tool_task
                        except GeneratorExit:
                            tool_task.cancel()
                            cancel_wait_task.cancel()
                            if get_task is not None and not get_task.done():
                                get_task.cancel()
                            _mark_tool_call_cancelled(tool_row_id, started_mono)
                            raise
                        except (_TurnCancelledSignal, asyncio.CancelledError) as exc:
                            tool_task.cancel()
                            cancel_wait_task.cancel()
                            if get_task is not None and not get_task.done():
                                get_task.cancel()
                            duration_ms = _mark_tool_call_cancelled(tool_row_id, started_mono)
                            if isinstance(exc, asyncio.CancelledError):
                                cancelled = True
                                raise
                            cancelled = True
                            yield (
                                "tool_call_end",
                                {
                                    "callId": tc.id,
                                    "toolName": tc.name,
                                    "label": label,
                                    "status": "cancelled",
                                    "summary": "已手动停止",
                                    "durationMs": duration_ms,
                                },
                            )
                            break
                        finally:
                            cancel_wait_task.cancel()
                            if get_task is not None and not get_task.done():
                                get_task.cancel()

                    duration_ms = int((time.monotonic() - started_mono) * 1000)
                    status_str = "success" if result.ok else "error"
                    with connect() as conn:
                        conn.execute(
                            """
                            UPDATE agent_tool_calls
                            SET status = ?, result_summary = ?, result_json = ?, duration_ms = ?
                            WHERE id = ?
                            """,
                            (
                                status_str,
                                result.summary[:500],
                                json_dump(result.data if result.data is not None else {"summary": result.summary})[:16_000],
                                duration_ms,
                                tool_row_id,
                            ),
                        )

                    yield (
                        "tool_call_end",
                        {
                            "callId": tc.id,
                            "toolName": tc.name,
                            "label": label,
                            "status": status_str,
                            "summary": result.summary,
                            "durationMs": duration_ms,
                        },
                    )

                    if result.activated_skill:
                        yield ("skill_activated", {"skillId": result.activated_skill["id"], "name": result.activated_skill["name"], "slash": result.activated_skill.get("slash")})

                    if result.citations:
                        new_citations = _dedupe_citations(all_citations, result.citations)
                        all_citations.extend(new_citations)
                        for cit in new_citations:
                            yield ("citation", cit)

                    if result.proposal:
                        yield ("action_proposal", result.proposal)

                    if result.executed_action:
                        yield ("action_executed", result.executed_action)

                    if result.papertables:
                        for pt in result.papertables:
                            all_papertables.append(pt)
                            yield ("papertable_created", pt)

                    if result.updated_papertables:
                        for pt in result.updated_papertables:
                            yield ("papertable_updated", pt)

                    if result.suggestions:
                        for sugg in result.suggestions:
                            clean_sugg = str(sugg or "").strip()
                            if clean_sugg and clean_sugg not in all_suggestions:
                                all_suggestions.append(clean_sugg)

                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": (result.content or result.summary)[:15_000],
                        }
                    )

                if cancelled:
                    break
                if step >= max_steps:
                    needs_final_synthesis = True
                    break

            # Dedicated final synthesis turn when tool step budget was reached (prevents cutoff & fake "tool unavailable" errors)
            if needs_final_synthesis and not cancelled:
                step_count += 1
                yield (
                    "status",
                    {
                        "phase": "synthesizing",
                        "text": "已收集足够证据，正在整合生成最终回答...",
                        "step": step_count,
                    },
                )
                synthesis_messages = [
                    *llm_messages,
                    {
                        "role": "user",
                        "content": (
                            "[系统收敛提示] 工具调用步数已达上限，请勿再调用任何工具。"
                            "请立即严格基于以上已获取的论文大纲、原文片段与检索证据，用清晰完整的中文 Markdown 直接回答用户的原始问题；"
                            "若个别细节证据不足请如实注明，严禁编造。"
                        ),
                    },
                ]
                synth_result: LLMTurnResult | None = None
                active_step_deltas = []
                active_step_reasoning_deltas = []
                emitted_synth_reasoning_sep = False
                last_llm_error = None
                while active_candidate_idx < len(model_candidates):
                    candidate = model_candidates[active_candidate_idx]
                    candidate_settings = {**candidate.llm_settings, "thinkingMode": effective_thinking_mode}
                    active_step_deltas = []
                    active_step_reasoning_deltas = []
                    emitted_synth_reasoning_sep = False
                    synth_result = None
                    try:
                        async for event in _iter_stream_cancellable(
                            stream_llm_turn(
                                candidate_settings,
                                synthesis_messages,
                                tools=last_openai_tools,
                                tool_mode=tool_mode,
                                force_text=True,
                            ),
                            cancel_event=cancel_event,
                            is_disconnected=is_disconnected,
                        ):
                            if isinstance(event, LLMReasoningDeltaEvent):
                                if event.text:
                                    if not emitted_synth_reasoning_sep and accumulated_reasoning_parts:
                                        emitted_synth_reasoning_sep = True
                                        yield ("reasoning_delta", {"text": "\n\n", "step": step_count})
                                    active_step_reasoning_deltas.append(event.text)
                                    yield ("reasoning_delta", {"text": event.text, "step": step_count})
                            elif isinstance(event, LLMDeltaEvent):
                                if event.text:
                                    active_step_deltas.append(event.text)
                                    yield ("delta", {"text": event.text})
                            elif isinstance(event, LLMTurnResult):
                                synth_result = event
                        final_provider = candidate.provider_name
                        final_model = (synth_result.model if synth_result and synth_result.model else candidate.model)
                        last_llm_error = None
                        break
                    except _TurnCancelledSignal:
                        cancelled = True
                        last_llm_error = None
                        break
                    except LLMError as exc:
                        last_llm_error = exc
                        if active_step_deltas or active_step_reasoning_deltas or active_candidate_idx + 1 >= len(model_candidates):
                            raise
                        active_candidate_idx += 1
                        next_cand = model_candidates[active_candidate_idx]
                        used_fallback = True
                        yield (
                            "status",
                            {
                                "phase": "failover",
                                "text": f"线路「{candidate.provider_name} / {candidate.model}」调用失败，已自动切换至备用线路「{next_cand.provider_name} / {next_cand.model}」",
                                "step": step_count,
                            },
                        )
                if last_llm_error is not None:
                    raise last_llm_error
                if synth_result is not None and not cancelled:
                    used_fallback = used_fallback or synth_result.used_fallback
                    synth_reasoning = (getattr(synth_result, "reasoning", "") or "".join(active_step_reasoning_deltas)).strip()
                    active_step_reasoning_deltas = []
                    if synth_reasoning:
                        accumulated_reasoning_parts.append(synth_reasoning)
                    synth_text = synth_result.content or "".join(active_step_deltas)
                    active_step_deltas = []
                    if synth_text.strip():
                        accumulated_answer_parts.append(synth_text)
                elif cancelled:
                    if active_step_reasoning_deltas:
                        accumulated_reasoning_parts.append("".join(active_step_reasoning_deltas))
                        active_step_reasoning_deltas = []
                    if active_step_deltas:
                        accumulated_answer_parts.append("".join(active_step_deltas))
                        active_step_deltas = []
        except (asyncio.CancelledError, GeneratorExit):
            cancelled = True
            raise
        except LLMError as exc:
            error_message = str(exc)
        except Exception as exc:
            error_message = f"Agent 执行出错：{exc}"

        final_status = "cancelled" if cancelled else ("error" if error_message else "completed")
        _persist_turn_final_state(
            session_id=session_id,
            turn_id=turn_id,
            assistant_msg_id=assistant_msg_id,
            accumulated_answer_parts=accumulated_answer_parts,
            accumulated_reasoning_parts=accumulated_reasoning_parts,
            active_skill_id=active_skill.id if active_skill else None,
            all_citations=all_citations,
            all_suggestions=all_suggestions,
            final_provider=final_provider,
            final_model=final_model,
            final_status=final_status,
            error_message=error_message,
        )
        finalized = True

        if error_message:
            yield ("error", {"message": error_message, "recoverable": True})
        else:
            if all_suggestions and not cancelled:
                yield ("suggestions", {"items": all_suggestions})
            yield (
                "turn_done",
                {
                    "sessionId": session_id,
                    "turnId": turn_id,
                    "assistantMessageId": assistant_msg_id,
                    "status": final_status,
                    "provider": final_provider,
                    "model": final_model,
                    "steps": step_count,
                    "usedFallback": used_fallback,
                    "citationCount": len(all_citations),
                    "papertableCount": len(all_papertables),
                },
            )
    finally:
        try:
            if not finalized:
                if active_step_reasoning_deltas:
                    accumulated_reasoning_parts.append("".join(active_step_reasoning_deltas))
                    active_step_reasoning_deltas = []
                if active_step_deltas:
                    accumulated_answer_parts.append("".join(active_step_deltas))
                    active_step_deltas = []
                if not error_message:
                    cancelled = True
                _persist_turn_final_state(
                    session_id=session_id,
                    turn_id=turn_id,
                    assistant_msg_id=assistant_msg_id,
                    accumulated_answer_parts=accumulated_answer_parts,
                    accumulated_reasoning_parts=accumulated_reasoning_parts,
                    active_skill_id=active_skill.id if active_skill else None,
                    all_citations=all_citations,
                    all_suggestions=all_suggestions,
                    final_provider=final_provider,
                    final_model=final_model,
                    final_status="cancelled" if cancelled else ("error" if error_message else "completed"),
                    error_message=error_message,
                )
        finally:
            _unregister_active_turn(session_id, turn_id, done_event, done_thread_event)
