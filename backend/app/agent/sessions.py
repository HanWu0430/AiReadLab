from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import HTTPException

from ..database import get_setting, json_dump, json_load, now_iso, row_to_dict, upsert_setting
from .models import (
    DEFAULT_AGENT_SETTINGS,
    VALID_APPROVAL_MODES,
    VALID_SCOPES,
    VALID_SESSION_APPROVAL_MODES,
    VALID_TOOL_MODES,
)


def get_agent_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    saved = get_setting(conn, "agent", {})
    saved_dict = saved if isinstance(saved, dict) else {}
    merged = {**DEFAULT_AGENT_SETTINGS, **saved_dict}
    approval = str(merged.get("approvalMode") or "confirm")
    if approval not in VALID_APPROVAL_MODES:
        approval = "confirm"
    tool_mode = str(merged.get("toolMode") or "auto")
    if tool_mode not in VALID_TOOL_MODES:
        tool_mode = "auto"
    raw_max_steps = saved_dict.get("maxSteps")
    if raw_max_steps == 6 and not saved_dict.get("maxStepsExplicit"):
        raw_max_steps = DEFAULT_AGENT_SETTINGS["maxSteps"]
    try:
        max_steps = max(2, min(int(raw_max_steps or DEFAULT_AGENT_SETTINGS["maxSteps"]), 16))
    except (TypeError, ValueError):
        max_steps = int(DEFAULT_AGENT_SETTINGS["maxSteps"])
    return {
        "approvalMode": approval,
        "toolMode": tool_mode,
        "maxSteps": max_steps,
        "skillPythonPath": str(merged.get("skillPythonPath") or "").strip(),
    }


def save_agent_settings(conn: sqlite3.Connection, patch: dict[str, Any]) -> dict[str, Any]:
    saved = get_setting(conn, "agent", {})
    saved_dict = saved if isinstance(saved, dict) else {}
    current = get_agent_settings(conn)
    updated = {**current}
    explicit_max_steps = bool(saved_dict.get("maxStepsExplicit"))
    if patch.get("approvalMode") in VALID_APPROVAL_MODES:
        updated["approvalMode"] = patch["approvalMode"]
    if patch.get("toolMode") in VALID_TOOL_MODES:
        updated["toolMode"] = patch["toolMode"]
    if patch.get("maxSteps") is not None:
        updated["maxSteps"] = max(2, min(int(patch["maxSteps"]), 16))
        explicit_max_steps = True
    if patch.get("skillPythonPath") is not None:
        updated["skillPythonPath"] = str(patch["skillPythonPath"]).strip()
    to_persist = {**updated, "maxStepsExplicit": explicit_max_steps}
    upsert_setting(conn, "agent", to_persist)
    return updated


def resolve_effective_approval_mode(
    conn: sqlite3.Connection,
    session_mode: str | None,
    override_mode: str | None = None,
) -> str:
    global_settings = get_agent_settings(conn)
    for candidate in (override_mode, session_mode, global_settings.get("approvalMode")):
        if candidate in VALID_APPROVAL_MODES:
            return str(candidate)
    return "confirm"


def _resolve_scope_info(
    conn: sqlite3.Connection,
    scope_type: str,
    scope_id: int | None,
) -> tuple[str, int | None, str, bool]:
    if scope_type not in VALID_SCOPES:
        raise HTTPException(status_code=400, detail=f"不支持的会话作用域：{scope_type}")
    if scope_type == "paper":
        if not scope_id:
            raise HTTPException(status_code=400, detail="paper 作用域必须指定 scopeId（论文 ID）。")
        row = conn.execute("SELECT id, title FROM papers WHERE id = ?", (scope_id,)).fetchone()
        if not row:
            return scope_type, scope_id, f"已移除论文 #{scope_id}", True
        return scope_type, int(row["id"]), str(row["title"] or f"论文 #{scope_id}"), False
    if scope_type == "topic":
        if not scope_id:
            raise HTTPException(status_code=400, detail="topic 作用域必须指定 scopeId（主题 ID）。")
        row = conn.execute("SELECT id, name FROM research_topics WHERE id = ?", (scope_id,)).fetchone()
        if not row:
            return scope_type, scope_id, f"已移除主题 #{scope_id}", True
        return scope_type, int(row["id"]), str(row["name"] or f"主题 #{scope_id}"), False
    if scope_type == "library":
        return "library", None, "本地文献库", False
    return "global", None, "全局研究助手", False


def _session_to_api(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    data = row_to_dict(row)
    scope_type = data["scope_type"]
    scope_id = data["scope_id"]
    scope_orphaned = False
    live_label = data.get("scope_label") or ""
    if scope_type == "paper" and scope_id is not None:
        paper_row = conn.execute("SELECT title FROM papers WHERE id = ?", (scope_id,)).fetchone()
        if paper_row:
            live_label = str(paper_row["title"] or live_label)
        else:
            scope_orphaned = True
    elif scope_type == "topic" and scope_id is not None:
        topic_row = conn.execute("SELECT name FROM research_topics WHERE id = ?", (scope_id,)).fetchone()
        if topic_row:
            live_label = str(topic_row["name"] or live_label)
        else:
            scope_orphaned = True
    elif not live_label:
        live_label = "本地文献库" if scope_type == "library" else "全局研究助手"

    counts = conn.execute(
        """
        SELECT
            COUNT(*) AS message_count,
            MAX(created_at) AS last_message_at
        FROM agent_messages
        WHERE session_id = ?
        """,
        (data["id"],),
    ).fetchone()
    pending_actions = conn.execute(
        "SELECT COUNT(*) AS cnt FROM agent_action_proposals WHERE session_id = ? AND status = 'pending'",
        (data["id"],),
    ).fetchone()["cnt"]
    return {
        "id": data["id"],
        "title": data["title"],
        "scopeType": scope_type,
        "scopeId": scope_id,
        "scopeLabel": live_label,
        "scopeOrphaned": scope_orphaned,
        "pinnedSkillId": data.get("pinned_skill_id"),
        "approvalMode": data.get("approval_mode") or "inherit",
        "effectiveApprovalMode": resolve_effective_approval_mode(conn, data.get("approval_mode")),
        "modelOverride": data.get("model_override") or "auto",
        "memorySummary": data.get("memory_summary") or "",
        "pinned": bool(data.get("pinned")),
        "archived": bool(data.get("archived")),
        "messageCount": int(counts["message_count"] or 0),
        "pendingActionCount": int(pending_actions or 0),
        "lastMessageAt": counts["last_message_at"],
        "createdAt": data["created_at"],
        "updatedAt": data["updated_at"],
    }


def list_sessions(
    conn: sqlite3.Connection,
    scope_type: str | None = None,
    scope_id: int | None = None,
    include_archived: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: list[Any] = []
    if scope_type and scope_type in VALID_SCOPES:
        conditions.append("scope_type = ?")
        params.append(scope_type)
    if scope_id is not None:
        conditions.append("scope_id = ?")
        params.append(scope_id)
    if not include_archived:
        conditions.append("archived = 0")
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    safe_limit = max(1, min(int(limit or 50), 200))
    rows = conn.execute(
        f"""
        SELECT * FROM agent_sessions
        {where_sql}
        ORDER BY pinned DESC, updated_at DESC
        LIMIT ?
        """,
        [*params, safe_limit],
    ).fetchall()
    return [_session_to_api(conn, row) for row in rows]


def create_session(
    conn: sqlite3.Connection,
    scope_type: str = "global",
    scope_id: int | None = None,
    title: str | None = None,
    pinned_skill_id: str | None = None,
    approval_mode: str = "inherit",
    model_override: str = "auto",
) -> dict[str, Any]:
    s_type, s_id, s_label, orphaned = _resolve_scope_info(conn, scope_type, scope_id)
    if orphaned:
        raise HTTPException(status_code=404, detail=f"目标作用域不存在：{s_type} #{s_id}")
    if approval_mode not in VALID_SESSION_APPROVAL_MODES:
        raise HTTPException(status_code=400, detail=f"无效的审批模式：{approval_mode}")

    session_id = uuid.uuid4().hex
    now = now_iso()
    default_title = (title or "").strip() or (
        f"精读：{s_label[:28]}" if s_type == "paper" else (f"主题：{s_label[:28]}" if s_type == "topic" else "新对话")
    )
    clean_model_override = (model_override or "auto").strip() or "auto"
    conn.execute(
        """
        INSERT INTO agent_sessions(
            id, title, scope_type, scope_id, scope_label,
            pinned_skill_id, approval_mode, model_override, memory_summary,
            pinned, archived, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', 0, 0, ?, ?)
        """,
        (session_id, default_title, s_type, s_id, s_label, pinned_skill_id or None, approval_mode, clean_model_override, now, now),
    )
    row = conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    return _session_to_api(conn, row)


def get_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="对话会话不存在。")
    return _session_to_api(conn, row)


def update_session(conn: sqlite3.Connection, session_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="对话会话不存在。")
    updates: list[str] = []
    params: list[Any] = []

    if patch.get("title") is not None:
        clean_title = str(patch["title"]).strip() or "新对话"
        updates.append("title = ?")
        params.append(clean_title[:120])
    if patch.get("clearPinnedSkill"):
        updates.append("pinned_skill_id = NULL")
    elif patch.get("pinnedSkillId") is not None:
        updates.append("pinned_skill_id = ?")
        params.append(str(patch["pinnedSkillId"]).strip() or None)
    if patch.get("approvalMode") is not None:
        mode = str(patch["approvalMode"])
        if mode not in VALID_SESSION_APPROVAL_MODES:
            raise HTTPException(status_code=400, detail=f"无效的审批模式：{mode}")
        updates.append("approval_mode = ?")
        params.append(mode)
    if patch.get("modelOverride") is not None:
        updates.append("model_override = ?")
        params.append(str(patch["modelOverride"]).strip() or "auto")
    if patch.get("pinned") is not None:
        updates.append("pinned = ?")
        params.append(1 if patch["pinned"] else 0)
    if patch.get("archived") is not None:
        updates.append("archived = ?")
        params.append(1 if patch["archived"] else 0)
    if patch.get("scopeType") is not None:
        s_type, s_id, s_label, orphaned = _resolve_scope_info(conn, str(patch["scopeType"]), patch.get("scopeId"))
        if orphaned:
            raise HTTPException(status_code=404, detail=f"目标作用域不存在：{s_type} #{s_id}")
        updates.extend(["scope_type = ?", "scope_id = ?", "scope_label = ?"])
        params.extend([s_type, s_id, s_label])

    if updates:
        updates.append("updated_at = ?")
        params.append(now_iso())
        params.append(session_id)
        conn.execute(f"UPDATE agent_sessions SET {', '.join(updates)} WHERE id = ?", params)

    updated = conn.execute("SELECT * FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    return _session_to_api(conn, updated)


def delete_session(conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="对话会话不存在。")
    conn.execute("DELETE FROM agent_sessions WHERE id = ?", (session_id,))
    return {"deleted": True, "id": session_id}


def get_session_messages(conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
    session = get_session(conn, session_id)
    msg_rows = conn.execute(
        "SELECT * FROM agent_messages WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    stale_streaming: list[tuple[int, str]] = []
    for mr in msg_rows:
        if mr["role"] == "assistant" and mr["status"] == "streaming":
            from .runtime import is_turn_active

            if not is_turn_active(str(mr["turn_id"])):
                stale_streaming.append((int(mr["id"]), str(mr["turn_id"])))
    if stale_streaming:
        for msg_id, tid in stale_streaming:
            conn.execute(
                "UPDATE agent_messages SET status = 'cancelled' WHERE id = ? AND status = 'streaming'",
                (msg_id,),
            )
            conn.execute(
                """
                UPDATE agent_tool_calls
                SET status = 'cancelled', result_summary = COALESCE(NULLIF(result_summary, ''), '已手动停止')
                WHERE turn_id = ? AND status = 'running'
                """,
                (tid,),
            )
        msg_rows = conn.execute(
            "SELECT * FROM agent_messages WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
    tool_rows = conn.execute(
        "SELECT * FROM agent_tool_calls WHERE session_id = ? ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    action_rows = conn.execute(
        "SELECT * FROM agent_action_proposals WHERE session_id = ? ORDER BY created_at ASC",
        (session_id,),
    ).fetchall()
    papertable_rows = conn.execute(
        """
        SELECT id, session_id, message_id, turn_id, name, title, query_meta_json, rows_json, created_at, updated_at
        FROM agent_papertables
        WHERE session_id = ?
        ORDER BY created_at ASC
        """,
        (session_id,),
    ).fetchall()

    tools_by_turn: dict[str, list[dict[str, Any]]] = {}
    for tr in tool_rows:
        td = row_to_dict(tr)
        tools_by_turn.setdefault(td["turn_id"], []).append(
            {
                "id": td["id"],
                "callId": td["call_id"],
                "toolName": td["tool_name"],
                "arguments": json_load(td["arguments_json"], {}),
                "resultSummary": td["result_summary"],
                "status": td["status"],
                "durationMs": td["duration_ms"],
                "createdAt": td["created_at"],
            }
        )

    actions_by_turn: dict[str, list[dict[str, Any]]] = {}
    for ar in action_rows:
        ad = row_to_dict(ar)
        actions_by_turn.setdefault(ad["turn_id"], []).append(
            {
                "id": ad["id"],
                "sessionId": ad["session_id"],
                "turnId": ad["turn_id"],
                "actionType": ad["action_type"],
                "title": ad["title"],
                "summary": ad["summary"],
                "payload": json_load(ad["payload_json"], {}),
                "executionMode": ad["execution_mode"],
                "status": ad["status"],
                "result": json_load(ad["result_json"], {}),
                "error": ad["error"],
                "createdAt": ad["created_at"],
                "resolvedAt": ad["resolved_at"],
            }
        )

    papertables_by_turn: dict[str, list[dict[str, Any]]] = {}
    for pr in papertable_rows:
        pd = row_to_dict(pr)
        turn_key = str(pd.get("turn_id") or "")
        rows_data = json_load(pd.get("rows_json"), [])
        papertables_by_turn.setdefault(turn_key, []).append(
            {
                "id": pd["id"],
                "sessionId": pd["session_id"],
                "messageId": pd["message_id"],
                "turnId": pd["turn_id"],
                "name": pd["name"],
                "title": pd["title"],
                "rowCount": len(rows_data) if isinstance(rows_data, list) else 0,
                "queryMeta": json_load(pd.get("query_meta_json"), {}),
                "createdAt": pd["created_at"],
                "updatedAt": pd["updated_at"],
            }
        )

    messages: list[dict[str, Any]] = []
    for mr in msg_rows:
        md = row_to_dict(mr)
        turn_id = md["turn_id"]
        role = md["role"]
        messages.append(
            {
                "id": md["id"],
                "sessionId": md["session_id"],
                "turnId": turn_id,
                "role": role,
                "content": md["content"],
                "reasoning": (md.get("reasoning") or "") if role == "assistant" else "",
                "activeSkillId": md["active_skill_id"],
                "context": json_load(md["context_json"], {}),
                "citations": json_load(md["citations_json"], []),
                "suggestions": json_load(md.get("suggestions_json"), []) if role == "assistant" else [],
                "papertables": papertables_by_turn.get(turn_id, []) if role == "assistant" else [],
                "provider": md["provider"],
                "model": md["model"],
                "status": md["status"],
                "error": md["error"],
                "toolCalls": tools_by_turn.get(turn_id, []) if role == "assistant" else [],
                "actions": actions_by_turn.get(turn_id, []) if role == "assistant" else [],
                "createdAt": md["created_at"],
            }
        )
    return {"session": session, "messages": messages}


def load_conversation_history_for_llm(
    conn: sqlite3.Connection,
    session_id: str,
    exclude_turn_id: str | None = None,
    max_messages: int = 12,
    max_chars: int = 20_000,
) -> tuple[str, list[dict[str, Any]]]:
    session_row = conn.execute(
        "SELECT memory_summary FROM agent_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    memory_summary = str(session_row["memory_summary"] or "") if session_row else ""

    rows = conn.execute(
        """
        SELECT id, turn_id, role, content, status
        FROM agent_messages
        WHERE session_id = ? AND role IN ('user', 'assistant') AND status IN ('completed', 'cancelled')
        ORDER BY id DESC
        LIMIT ?
        """,
        (session_id, max_messages * 2),
    ).fetchall()

    selected: list[dict[str, Any]] = []
    total_chars = 0
    for row in rows:
        if exclude_turn_id and row["turn_id"] == exclude_turn_id:
            continue
        text = str(row["content"] or "").strip()
        if not text:
            continue
        clipped = text[:4_000]
        if total_chars + len(clipped) > max_chars and selected:
            break
        selected.append({"role": row["role"], "content": clipped})
        total_chars += len(clipped)
        if len(selected) >= max_messages:
            break
    selected.reverse()
    return memory_summary, selected


def compact_session_memory_if_needed(conn: sqlite3.Connection, session_id: str, threshold: int = 16) -> None:
    """Fold older conversation turns into a compact deterministic digest so long sessions stay bounded."""
    row = conn.execute(
        "SELECT memory_summary, summary_upto_message_id FROM agent_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not row:
        return
    last_summarized_id = int(row["summary_upto_message_id"] or 0)
    msg_rows = conn.execute(
        """
        SELECT id, role, content
        FROM agent_messages
        WHERE session_id = ? AND id > ? AND role IN ('user', 'assistant') AND status = 'completed'
        ORDER BY id ASC
        """,
        (session_id, last_summarized_id),
    ).fetchall()
    if len(msg_rows) <= threshold:
        return
    to_fold = msg_rows[:-10]
    if not to_fold:
        return
    lines = [str(row["memory_summary"] or "").strip()] if row["memory_summary"] else []
    for item in to_fold:
        role_label = "用户" if item["role"] == "user" else "助手"
        compact = " ".join(str(item["content"] or "").split())[:180]
        if compact:
            lines.append(f"- {role_label}：{compact}")
    merged_summary = "\n".join(lines)[-3_500:]
    conn.execute(
        """
        UPDATE agent_sessions
        SET memory_summary = ?, summary_upto_message_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (merged_summary, int(to_fold[-1]["id"]), now_iso(), session_id),
    )


def maybe_auto_title_session(conn: sqlite3.Connection, session_id: str, first_user_input: str) -> None:
    row = conn.execute("SELECT title, scope_type FROM agent_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        return
    title = str(row["title"] or "")
    if title == "新对话" or title.startswith("精读：") or title.startswith("主题："):
        msg_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM agent_messages WHERE session_id = ? AND role = 'user'",
            (session_id,),
        ).fetchone()["cnt"]
        if int(msg_count or 0) <= 1:
            clean = " ".join((first_user_input or "").split())[:36]
            if clean:
                conn.execute(
                    "UPDATE agent_sessions SET title = ?, updated_at = ? WHERE id = ?",
                    (clean, now_iso(), session_id),
                )
