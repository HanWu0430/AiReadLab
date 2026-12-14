from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import BackgroundTasks, HTTPException

from ..database import (
    connect,
    ensure_collections,
    ensure_tags,
    get_data_dir,
    json_dump,
    json_load,
    now_iso,
    row_to_dict,
)
from .sessions import get_agent_settings
from .skills.manager import get_skill
from .skills.script_runner import SkillScriptError, execute_skill_script_tool


def _proposal_row_to_api(row: sqlite3.Row) -> dict[str, Any]:
    data = row_to_dict(row)
    return {
        "id": data["id"],
        "sessionId": data["session_id"],
        "messageId": data["message_id"],
        "turnId": data["turn_id"],
        "actionType": data["action_type"],
        "title": data["title"],
        "summary": data["summary"],
        "payload": json_load(data["payload_json"], {}),
        "executionMode": data["execution_mode"],
        "status": data["status"],
        "result": json_load(data["result_json"], {}),
        "error": data["error"],
        "createdAt": data["created_at"],
        "resolvedAt": data["resolved_at"],
    }


def create_action_proposal(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    message_id: int | None,
    turn_id: str,
    action_type: str,
    title: str,
    summary: str,
    payload: dict[str, Any],
    execution_mode: str = "confirmed",
) -> dict[str, Any]:
    proposal_id = uuid.uuid4().hex
    now = now_iso()
    conn.execute(
        """
        INSERT INTO agent_action_proposals(
            id, session_id, message_id, turn_id, action_type,
            title, summary, payload_json, execution_mode, status,
            result_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '{}', ?)
        """,
        (
            proposal_id,
            session_id,
            message_id,
            turn_id,
            action_type,
            title,
            summary,
            json_dump(payload),
            execution_mode,
            now,
        ),
    )
    row = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
    return _proposal_row_to_api(row)


async def _execute_action_payload(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    from backend.app import main as main_app

    now = now_iso()

    if action_type == "save_annotation":
        paper_id = int(payload["paperId"])
        text = str(payload.get("text") or "").strip()
        if not text:
            raise ValueError("批注原文不能为空。")
        translation = str(payload.get("translation") or "").strip() or None
        note = str(payload.get("note") or "").strip() or None
        page_number = int(payload["pageNumber"]) if payload.get("pageNumber") is not None else None
        color = str(payload.get("color") or "#facc15").strip() or "#facc15"
        file_id = int(payload["fileId"]) if payload.get("fileId") is not None else None

        with connect() as conn:
            paper_row = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
            if not paper_row:
                raise ValueError(f"论文 #{paper_id} 不存在。")
            if file_id is None:
                file_row = conn.execute(
                    "SELECT id FROM paper_files WHERE paper_id = ? ORDER BY id ASC LIMIT 1",
                    (paper_id,),
                ).fetchone()
                file_id = int(file_row["id"]) if file_row else None
            cursor = conn.execute(
                """
                INSERT INTO annotations(
                    paper_id, file_id, text, translation, note, page_number,
                    color, position_json, source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'agent', ?, ?)
                """,
                (paper_id, file_id, text, translation, note, page_number, color, now, now),
            )
            annotation_id = int(cursor.lastrowid)
            conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            main_app._refresh_paper_knowledge_chunks_if_enabled(conn, paper_id)
        await main_app._maybe_auto_embed_paper(paper_id)
        return {
            "summary": f"已为论文 #{paper_id} 保存批注 #{annotation_id}",
            "annotationId": annotation_id,
            "paperId": paper_id,
            "refreshHints": [f"paper:{paper_id}", "library"],
        }

    if action_type == "edit_report_draft":
        paper_id = int(payload["paperId"])
        kind = str(payload.get("kind") or "reading_report")
        if kind not in {"pre_read", "reading_report"}:
            kind = "reading_report"
        mode = str(payload.get("mode") or "append").lower()
        content = str(payload.get("content") or "").strip()
        if not content:
            raise ValueError("报告内容不能为空。")

        with connect() as conn:
            paper_row = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
            if not paper_row:
                raise ValueError(f"论文 #{paper_id} 不存在。")
            existing = conn.execute(
                "SELECT content FROM reading_reports WHERE paper_id = ? AND kind = ?",
                (paper_id, kind),
            ).fetchone()
            existing_content = str(existing["content"] or "") if existing else ""
            if mode == "replace" or not existing_content.strip():
                next_content = content
            else:
                next_content = f"{existing_content.rstrip()}\n\n{content}"
            main_app._snapshot_existing_report(
                conn,
                paper_id=paper_id,
                kind=kind,
                reason="before_agent_edit",
                next_content=next_content,
                next_provider="agent",
                next_model="agent-assistant",
                next_status="draft",
                next_finalized_at=None,
            )
            conn.execute(
                """
                INSERT INTO reading_reports(
                    paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at
                ) VALUES (?, ?, ?, 'agent', 'agent-assistant', 'draft', NULL, ?, ?)
                ON CONFLICT(paper_id, kind) DO UPDATE SET
                    content = excluded.content,
                    provider = 'agent',
                    model = 'agent-assistant',
                    status = 'draft',
                    finalized_at = NULL,
                    updated_at = excluded.updated_at
                """,
                (paper_id, kind, next_content, now, now),
            )
            conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            main_app._refresh_paper_knowledge_chunks_if_enabled(conn, paper_id)
        await main_app._maybe_auto_embed_paper(paper_id)
        kind_label = "预读卡片" if kind == "pre_read" else "阅读报告"
        mode_label = "替换" if mode == "replace" else "追加"
        return {
            "summary": f"已{mode_label}论文 #{paper_id} 的{kind_label}草稿（旧版已自动留存快照）",
            "paperId": paper_id,
            "kind": kind,
            "mode": mode,
            "content": content,
            "refreshHints": [f"paper:{paper_id}", f"report:{paper_id}:{kind}"],
        }

    if action_type == "update_paper_meta":
        paper_id = int(payload["paperId"])
        add_tags = [str(t).strip() for t in (payload.get("addTags") or []) if str(t).strip()]
        add_collections = [str(c).strip() for c in (payload.get("addCollections") or []) if str(c).strip()]
        read_status = str(payload.get("readStatus") or "").strip() or None
        if read_status and read_status not in main_app.READ_STATUSES:
            raise ValueError(f"无效的阅读状态：{read_status}")
        with connect() as conn:
            paper_row = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
            if not paper_row:
                raise ValueError(f"论文 #{paper_id} 不存在。")
            if add_tags:
                ensure_tags(conn, paper_id, add_tags, source="local")
            if add_collections:
                ensure_collections(conn, paper_id, add_collections, source="local")
            if read_status:
                conn.execute("UPDATE papers SET read_status = ?, updated_at = ? WHERE id = ?", (read_status, now, paper_id))
            else:
                conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            main_app._refresh_paper_knowledge_chunks_if_enabled(conn, paper_id)
        await main_app._maybe_auto_embed_paper(paper_id)
        parts = []
        if add_tags:
            parts.append(f"追加标签 {len(add_tags)} 个")
        if add_collections:
            parts.append(f"追加集合 {len(add_collections)} 个")
        if read_status:
            parts.append(f"阅读状态改为 {read_status}")
        return {
            "summary": f"已更新论文 #{paper_id}：" + ("，".join(parts) or "元数据已刷新"),
            "paperId": paper_id,
            "refreshHints": [f"paper:{paper_id}", "library"],
        }

    if action_type == "import_discovery_candidate":
        candidate = payload.get("candidate")
        if not isinstance(candidate, dict) or not candidate.get("title"):
            raise ValueError("候选论文数据缺少标题。")
        download_pdf = bool(payload.get("downloadPdf", False))
        import_payload = main_app.DiscoveryImportPayload(
            candidate=candidate,
            downloadPdf=download_pdf,
            buildKnowledge=False,
        )
        bg = BackgroundTasks()
        res = main_app.import_discovered_paper(import_payload, bg)
        paper_id = int((res.get("paper") or {}).get("id") or 0)
        created = bool(res.get("created"))
        return {
            "summary": f"{'已导入新论文' if created else '论文已存在并补全元数据'}：《{candidate.get('title')}》（#{paper_id}）",
            "paperId": paper_id,
            "created": created,
            "refreshHints": ["library", "discovery", f"paper:{paper_id}"],
        }

    if action_type in {"save_topic_synthesis", "add_papers_to_topic"}:
        raw_topic_id = payload.get("topicId")
        topic_id = int(raw_topic_id) if raw_topic_id else None
        topic_name = str(payload.get("topicName") or "").strip()
        description = str(payload.get("description") or "").strip()
        raw_paper_ids = [int(pid) for pid in (payload.get("paperIds") or []) if int(pid) > 0]
        note = str(payload.get("note") or "").strip() or None

        with connect() as conn:
            if topic_id is not None:
                topic_row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
                if not topic_row:
                    raise ValueError(f"研究主题 #{topic_id} 不存在。")
            else:
                if not topic_name:
                    raise ValueError("缺少研究主题 ID 或名称。")
                topic_row = conn.execute(
                    "SELECT * FROM research_topics WHERE LOWER(name) = LOWER(?) ORDER BY id ASC LIMIT 1",
                    (topic_name,),
                ).fetchone()
                if topic_row:
                    topic_id = int(topic_row["id"])
                else:
                    cursor = conn.execute(
                        """
                        INSERT INTO research_topics(name, description, query, color, created_at, updated_at)
                        VALUES(?, ?, '', '#287a68', ?, ?)
                        """,
                        (topic_name, description, now, now),
                    )
                    topic_id = int(cursor.lastrowid)
                    topic_row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()

            added_papers: list[int] = []
            for pid in raw_paper_ids:
                if conn.execute("SELECT id FROM papers WHERE id = ?", (pid,)).fetchone():
                    main_app._add_paper_to_research_topic(conn, topic_id, pid, note)
                    added_papers.append(pid)

            if action_type == "save_topic_synthesis":
                content = str(payload.get("content") or "").strip()
                if not content:
                    raise ValueError("综述内容不能为空。")
                mode = str(payload.get("mode") or "append").strip().lower()
                existing_summary = str(topic_row["summary"] or "") if topic_row else ""
                if mode == "replace" or not existing_summary.strip():
                    next_summary = content
                else:
                    next_summary = f"{existing_summary.rstrip()}\n\n{content}"
                conn.execute(
                    """
                    UPDATE research_topics
                    SET summary = ?, summary_provider = 'agent', summary_model = 'agent-assistant',
                        summary_updated_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (next_summary, now, now, topic_id),
                )
                t_name = str(topic_row["name"] or topic_name or f"主题 #{topic_id}")
                mode_label = "替换" if mode == "replace" else "追加"
                extra = f"，关联 {len(added_papers)} 篇论文" if added_papers else ""
                return {
                    "summary": f"已将综述{mode_label}保存至研究主题《{t_name}》（#{topic_id}）{extra}",
                    "topicId": topic_id,
                    "topicName": t_name,
                    "addedPaperIds": added_papers,
                    "refreshHints": [f"topic:{topic_id}", "topics"],
                }

            t_name = str(topic_row["name"] or topic_name or f"主题 #{topic_id}")
            return {
                "summary": f"已将 {len(added_papers)} 篇论文归入研究主题《{t_name}》（#{topic_id}）",
                "topicId": topic_id,
                "topicName": t_name,
                "addedPaperIds": added_papers,
                "refreshHints": [f"topic:{topic_id}", "topics"],
            }

    if action_type == "skill_script":
        skill_id = str(payload.get("skillId") or "")
        tool_name = str(payload.get("toolName") or "")
        arguments = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
        script_context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
        with connect() as conn:
            skill = get_skill(conn, skill_id)
            agent_settings = get_agent_settings(conn)
            trust_row = conn.execute(
                "SELECT content_sha256 FROM agent_skill_trust WHERE skill_id = ?",
                (skill_id,),
            ).fetchone()
            expected_sha = str(trust_row["content_sha256"]) if trust_row else None
        if not skill:
            raise ValueError(f"Skill `{skill_id}` 不存在。")
        target_tool = next((ct for ct in skill.custom_tools if ct.name == tool_name), None)
        if not target_tool:
            raise ValueError(f"Skill `{skill_id}` 中未找到自定义工具 `{tool_name}`。")
        script_context.setdefault("dataDir", str(get_data_dir()))
        output = await execute_skill_script_tool(
            skill=skill,
            tool=target_tool,
            arguments=arguments,
            context=script_context,
            expected_sha256=expected_sha,
            configured_python=str(agent_settings.get("skillPythonPath") or ""),
        )
        return {
            "summary": str(output.get("summary") or f"自定义工具 `{tool_name}` 执行成功"),
            "output": output,
            "refreshHints": [],
        }

    raise ValueError(f"未知的操作类型：{action_type}")


async def execute_and_record_auto_action(
    *,
    session_id: str,
    message_id: int | None,
    turn_id: str,
    action_type: str,
    title: str,
    summary: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    with connect() as conn:
        proposal = create_action_proposal(
            conn,
            session_id=session_id,
            message_id=message_id,
            turn_id=turn_id,
            action_type=action_type,
            title=title,
            summary=summary,
            payload=payload,
            execution_mode="auto",
        )
    proposal_id = proposal["id"]
    now = now_iso()
    try:
        result = await _execute_action_payload(action_type, payload)
        with connect() as conn:
            conn.execute(
                """
                UPDATE agent_action_proposals
                SET status = 'applied', result_json = ?, error = NULL, resolved_at = ?
                WHERE id = ?
                """,
                (json_dump(result), now, proposal_id),
            )
            row = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
            return _proposal_row_to_api(row)
    except (ValueError, SkillScriptError, Exception) as exc:
        with connect() as conn:
            conn.execute(
                """
                UPDATE agent_action_proposals
                SET status = 'failed', error = ?, resolved_at = ?
                WHERE id = ?
                """,
                (str(exc), now, proposal_id),
            )
            row = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
            return _proposal_row_to_api(row)


async def confirm_action_proposal(proposal_id: str) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="操作提案不存在。")
        proposal = _proposal_row_to_api(row)
        if proposal["status"] == "applied":
            return proposal
        if proposal["status"] == "rejected":
            raise HTTPException(status_code=409, detail="该操作提案已被忽略，无法再次执行。")

    now = now_iso()
    try:
        result = await _execute_action_payload(proposal["actionType"], proposal["payload"])
        with connect() as conn:
            conn.execute(
                """
                UPDATE agent_action_proposals
                SET status = 'applied', result_json = ?, error = NULL, resolved_at = ?
                WHERE id = ?
                """,
                (json_dump(result), now, proposal_id),
            )
            updated = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
            return _proposal_row_to_api(updated)
    except Exception as exc:
        with connect() as conn:
            conn.execute(
                """
                UPDATE agent_action_proposals
                SET status = 'failed', error = ?, resolved_at = ?
                WHERE id = ?
                """,
                (str(exc), now, proposal_id),
            )
            updated = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
            return _proposal_row_to_api(updated)


def reject_action_proposal(proposal_id: str) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="操作提案不存在。")
        proposal = _proposal_row_to_api(row)
        if proposal["status"] == "applied":
            raise HTTPException(status_code=409, detail="该操作已执行，无法忽略。")
        now = now_iso()
        conn.execute(
            "UPDATE agent_action_proposals SET status = 'rejected', resolved_at = ? WHERE id = ?",
            (now, proposal_id),
        )
        updated = conn.execute("SELECT * FROM agent_action_proposals WHERE id = ?", (proposal_id,)).fetchone()
        return _proposal_row_to_api(updated)
