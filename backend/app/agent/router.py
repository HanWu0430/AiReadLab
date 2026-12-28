from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse

from ..database import connect, get_setting, get_skills_dir, init_db, json_dump, upsert_setting

logger = logging.getLogger(__name__)
_SSE_KEEPALIVE_INTERVAL_SEC = 15.0
from .actions import confirm_action_proposal, reject_action_proposal
from .models import (
    AgentSettingsPayload,
    AgentTurnPayload,
    CreateSessionPayload,
    DISCLAIMER_VERSION,
    PapertableAddColumnsPayload,
    PapertableBatchImportPayload,
    PapertableFilterPayload,
    PapertableImportRowPayload,
    PapertableUpdatePayload,
    ProviderImportPayload,
    ProviderSavePayload,
    ProviderTestPayload,
    RoutingSavePayload,
    SKILL_SECURITY_DISCLAIMER,
    SkillSavePayload,
    SkillTogglePayload,
    SkillTrustPayload,
    SkillValidatePayload,
    UpdateSessionPayload,
)
from .papertables import (
    PRESET_PAPERTABLE_COLUMNS,
    delete_papertable,
    delete_papertable_column,
    delete_papertable_row,
    filter_papertable_rows,
    get_papertable,
    list_session_papertables,
    papertable_row_to_discovery_candidate,
    stream_extract_papertable_columns,
    update_papertable_meta,
)
from .providers import (
    PROVIDER_PRESETS,
    build_selectable_models_catalog,
    create_provider,
    delete_provider,
    fetch_provider_models,
    get_routing_config,
    list_providers,
    save_routing_config,
    test_all_enabled_providers,
    test_provider_connection,
    update_provider,
)
from .runtime import (
    is_turn_active,
    request_cancel_session_turns,
    run_agent_turn_stream,
    wait_session_turns_finished,
)
from .sessions import (
    create_session,
    delete_session,
    get_agent_settings,
    get_session,
    get_session_messages,
    list_sessions,
    save_agent_settings,
    update_session,
)
from .skills.manager import (
    delete_skill,
    get_skill,
    import_skill_upload,
    list_skill_files,
    load_all_skills,
    reset_builtin_skill,
    revoke_skill_trust,
    save_skill,
    toggle_skill,
    trust_skill,
)
from .skills.schema import KNOWN_TOOL_GROUPS, render_skill_markdown, validate_skill_markdown


router = APIRouter(prefix="/agent", tags=["agent"])


@router.get("/settings")
def get_agent_settings_endpoint() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        settings = get_agent_settings(conn)
    return {
        **settings,
        "skillsDir": str(get_skills_dir()),
        "knownToolGroups": sorted(KNOWN_TOOL_GROUPS),
        "disclaimer": SKILL_SECURITY_DISCLAIMER,
        "disclaimerVersion": DISCLAIMER_VERSION,
    }


@router.put("/settings")
def save_agent_settings_endpoint(payload: AgentSettingsPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        settings = save_agent_settings(conn, payload.model_dump(exclude_none=True))
    return {
        **settings,
        "skillsDir": str(get_skills_dir()),
        "knownToolGroups": sorted(KNOWN_TOOL_GROUPS),
    }


@router.get("/sessions")
def list_agent_sessions_endpoint(
    scopeType: str | None = None,
    scopeId: int | None = None,
    includeArchived: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        items = list_sessions(
            conn,
            scope_type=scopeType,
            scope_id=scopeId,
            include_archived=includeArchived,
            limit=limit,
        )
    return {"items": items, "total": len(items)}


@router.post("/sessions")
def create_agent_session_endpoint(payload: CreateSessionPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return create_session(
            conn,
            scope_type=payload.scopeType,
            scope_id=payload.scopeId,
            title=payload.title,
            pinned_skill_id=payload.pinnedSkillId,
            approval_mode=payload.approvalMode,
            model_override=payload.modelOverride,
        )


@router.get("/sessions/{session_id}")
def get_agent_session_endpoint(session_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return get_session(conn, session_id)


@router.patch("/sessions/{session_id}")
def update_agent_session_endpoint(session_id: str, payload: UpdateSessionPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return update_session(conn, session_id, payload.model_dump(exclude_none=True))


@router.delete("/sessions/{session_id}")
def delete_agent_session_endpoint(session_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return delete_session(conn, session_id)


@router.get("/sessions/{session_id}/messages")
def get_agent_session_messages_endpoint(session_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return get_session_messages(conn, session_id)


@router.post("/sessions/{session_id}/turns/stream")
async def stream_agent_turn_endpoint(
    session_id: str,
    payload: AgentTurnPayload,
    request: Request,
) -> StreamingResponse:
    init_db()
    # Validate session existence upfront so 404 returns a normal HTTP status before SSE begins
    with connect() as conn:
        get_session(conn, session_id)

    async def event_generator():
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        done_sentinel = ("_done", None)

        async def _produce() -> None:
            try:
                async for event_type, data in run_agent_turn_stream(
                    session_id=session_id,
                    user_input=payload.input,
                    skill_id=payload.skillId,
                    approval_mode_override=payload.approvalMode,
                    model_selection_override=payload.modelSelection,
                    thinking_mode=payload.thinkingMode or "off",
                    ephemeral_context=payload.ephemeralContext,
                    is_disconnected=request.is_disconnected,
                ):
                    await queue.put(("event", (event_type, data)))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Unhandled error inside SSE agent turn stream (session_id=%s)", session_id)
                await queue.put(("event", ("error", {"message": f"流式响应异常：{exc}", "recoverable": True})))
            finally:
                await queue.put(done_sentinel)

        producer_task = asyncio.create_task(_produce())
        try:
            while True:
                try:
                    kind, item = await asyncio.wait_for(queue.get(), timeout=_SSE_KEEPALIVE_INTERVAL_SEC)
                except asyncio.TimeoutError:
                    try:
                        if await request.is_disconnected():
                            break
                    except Exception:
                        pass
                    yield ": keepalive\n\n"
                    continue
                if kind == "_done":
                    break
                event_type, data = item
                yield f"event: {event_type}\ndata: {json_dump(data)}\n\n"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("SSE turn dispatch/serialization failed (session_id=%s)", session_id)
            yield f"event: error\ndata: {json_dump({'message': f'流式响应异常：{exc}', 'recoverable': True})}\n\n"
        finally:
            if not producer_task.done():
                producer_task.cancel()
            await asyncio.gather(producer_task, return_exceptions=True)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/sessions/{session_id}/cancel")
async def cancel_agent_session_turns_endpoint(session_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        get_session(conn, session_id)
    cancelled_turns = request_cancel_session_turns(session_id)
    await wait_session_turns_finished(session_id, timeout=0.6)
    healed = 0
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
                    "UPDATE agent_messages SET status = 'cancelled' WHERE id = ? AND status = 'streaming'",
                    (int(row["id"]),),
                )
                conn.execute(
                    """
                    UPDATE agent_tool_calls
                    SET status = 'cancelled', result_summary = COALESCE(NULLIF(result_summary, ''), '已手动停止')
                    WHERE turn_id = ? AND status = 'running'
                    """,
                    (tid,),
                )
                healed += 1
    return {
        "cancelled": True,
        "sessionId": session_id,
        "cancelledTurns": cancelled_turns + healed,
    }


@router.post("/actions/{proposal_id}/confirm")
async def confirm_agent_action_endpoint(proposal_id: str) -> dict[str, Any]:
    init_db()
    return await confirm_action_proposal(proposal_id)


@router.post("/actions/{proposal_id}/reject")
def reject_agent_action_endpoint(proposal_id: str) -> dict[str, Any]:
    init_db()
    return reject_action_proposal(proposal_id)


@router.get("/skills")
def list_agent_skills_endpoint(
    scope: str | None = None,
    includeDisabled: bool = True,
) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        skills = load_all_skills(conn)
    filtered = []
    for s in skills:
        if not includeDisabled and not s.enabled:
            continue
        if scope and scope not in s.scopes:
            continue
        api_item = s.to_api(include_body=True)
        api_item["eligibleInCurrentMode"] = True
        filtered.append(api_item)
    return {
        "items": filtered,
        "total": len(filtered),
        "skillsDir": str(get_skills_dir()),
        "knownToolGroups": sorted(KNOWN_TOOL_GROUPS),
        "disclaimer": SKILL_SECURITY_DISCLAIMER,
        "disclaimerVersion": DISCLAIMER_VERSION,
    }


@router.post("/skills")
def create_agent_skill_endpoint(payload: SkillSavePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        saved = save_skill(conn, payload.model_dump(exclude_none=True))
    return saved.to_api(include_body=True)


@router.put("/skills/{skill_id}")
def update_agent_skill_endpoint(skill_id: str, payload: SkillSavePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        saved = save_skill(conn, payload.model_dump(exclude_none=True), target_skill_id=skill_id)
    return saved.to_api(include_body=True)


@router.patch("/skills/{skill_id}/toggle")
def toggle_agent_skill_endpoint(skill_id: str, payload: SkillTogglePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        updated = toggle_skill(conn, skill_id, payload.enabled)
    return updated.to_api(include_body=True)


@router.delete("/skills/{skill_id}")
def delete_agent_skill_endpoint(skill_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return delete_skill(conn, skill_id)


@router.post("/skills/{skill_id}/reset")
def reset_agent_skill_endpoint(skill_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        restored = reset_builtin_skill(conn, skill_id)
    return restored.to_api(include_body=True)


@router.post("/skills/validate")
def validate_agent_skill_endpoint(payload: SkillValidatePayload) -> dict[str, Any]:
    init_db()
    raw = payload.rawMarkdown or ""
    if not raw and payload.skillId:
        with connect() as conn:
            skill = get_skill(conn, payload.skillId)
        if not skill:
            raise HTTPException(status_code=404, detail=f"Skill 不存在：{payload.skillId}")
        raw = skill.raw_markdown or render_skill_markdown(skill)
    return validate_skill_markdown(raw)


@router.post("/skills/import")
async def import_agent_skill_endpoint(file: UploadFile = File(...)) -> dict[str, Any]:
    init_db()
    raw_bytes = await file.read()
    with connect() as conn:
        imported = import_skill_upload(conn, file.filename or "skill.md", raw_bytes)
    return imported.to_api(include_body=True)


@router.get("/skills/{skill_id}/files")
def list_agent_skill_files_endpoint(skill_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return list_skill_files(conn, skill_id)


@router.post("/skills/{skill_id}/trust")
def trust_agent_skill_endpoint(skill_id: str, payload: SkillTrustPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        updated = trust_skill(conn, skill_id, payload.acceptedDisclaimer, payload.disclaimerVersion)
    return updated.to_api(include_body=True)


@router.delete("/skills/{skill_id}/trust")
def revoke_agent_skill_trust_endpoint(skill_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        updated = revoke_skill_trust(conn, skill_id)
    return updated.to_api(include_body=True)


@router.get("/skills/{skill_id}/export.md")
def export_agent_skill_markdown_endpoint(skill_id: str) -> PlainTextResponse:
    init_db()
    with connect() as conn:
        skill = get_skill(conn, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill 不存在：{skill_id}")
    content = skill.raw_markdown or render_skill_markdown(skill)
    return PlainTextResponse(
        content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{skill.id}.md"'},
    )


@router.post("/skills/reload")
def reload_agent_skills_endpoint() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        skills = load_all_skills(conn)
    return {
        "reloaded": True,
        "total": len(skills),
        "skillsDir": str(get_skills_dir()),
        "items": [s.to_api(include_body=False) for s in skills],
    }


# ===== Multi-Provider Pool & Model Routing (CC-Switch / Cockpit Style) =====


@router.get("/providers")
def list_llm_providers_endpoint() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        items = list_providers(conn)
        routing = get_routing_config(conn)
    return {
        "items": items,
        "total": len(items),
        "routing": routing,
        "presets": PROVIDER_PRESETS,
    }


@router.post("/providers")
def create_llm_provider_endpoint(payload: ProviderSavePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return create_provider(conn, payload.model_dump(exclude_none=True))


@router.put("/providers/{provider_id}")
def update_llm_provider_endpoint(provider_id: str, payload: ProviderSavePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return update_provider(conn, provider_id, payload.model_dump(exclude_none=True))


@router.delete("/providers/{provider_id}")
def delete_llm_provider_endpoint(provider_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return delete_provider(conn, provider_id)


@router.post("/providers/test-all")
async def test_all_llm_providers_endpoint() -> dict[str, Any]:
    init_db()
    results = await test_all_enabled_providers()
    return {"items": results, "total": len(results)}


@router.post("/providers/{provider_id}/test")
async def test_llm_provider_endpoint(
    provider_id: str,
    payload: ProviderTestPayload | None = None,
) -> dict[str, Any]:
    init_db()
    return await test_provider_connection(provider_id, model_override=payload.model if payload else None)


@router.post("/providers/{provider_id}/models")
async def fetch_llm_provider_models_endpoint(provider_id: str) -> dict[str, Any]:
    init_db()
    return await fetch_provider_models(provider_id)


@router.get("/routing")
def get_llm_routing_endpoint() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return get_routing_config(conn)


@router.put("/routing")
def save_llm_routing_endpoint(payload: RoutingSavePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return save_routing_config(conn, payload.model_dump(exclude_none=True))


@router.get("/models")
def list_selectable_models_endpoint() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return build_selectable_models_catalog(conn)


def _split_public_embedding_and_reranker(raw_embedding: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Separate normalized, secret-free retrieval settings into embedding and reranker blocks."""
    embedding_block = {
        key: value
        for key, value in raw_embedding.items()
        if key.startswith("embedding") and "ApiKey" not in key
    }
    reranker_block = {
        key: value
        for key, value in raw_embedding.items()
        if key.startswith("reranker") and "ApiKey" not in key
    }
    return embedding_block, reranker_block


@router.post("/providers/export")
def export_llm_providers_endpoint() -> dict[str, Any]:
    """Export sanitized provider pool, routing, embedding, and reranker config (API keys excluded)."""
    from .. import main as main_app
    from ..llm import DEFAULT_LLM_SETTINGS
    from ..secrets import split_secret_fields

    init_db()
    with connect() as conn:
        items = list_providers(conn)
        routing = get_routing_config(conn)
        normalized_emb = main_app._normalize_embedding_settings(
            get_setting(conn, "embedding", main_app.DEFAULT_EMBEDDING_SETTINGS)
        )
        public_emb, _ = split_secret_fields("embedding", normalized_emb)
        llm_settings = get_setting(conn, "llm", DEFAULT_LLM_SETTINGS)
    embedding_block, reranker_block = _split_public_embedding_and_reranker(public_emb)
    default_language = str(
        (llm_settings.get("defaultLanguage") if isinstance(llm_settings, dict) else None)
        or DEFAULT_LLM_SETTINGS["defaultLanguage"]
    )
    sanitized = [
        {
            "id": item["id"],
            "name": item["name"],
            "preset": item["preset"],
            "protocol": item["protocol"],
            "baseUrl": item["baseUrl"],
            "apiMode": item["apiMode"],
            "apiPath": item["apiPath"],
            "authHeaderName": item["authHeaderName"],
            "authHeaderPrefix": item["authHeaderPrefix"],
            "extraHeaders": item["extraHeaders"],
            "extraBody": item["extraBody"],
            "defaultModel": item["defaultModel"],
            "models": item["models"],
            "enabled": item["enabled"],
        }
        for item in items
    ]
    return {
        "version": 2,
        "providers": sanitized,
        "routing": routing,
        "embedding": embedding_block,
        "reranker": reranker_block,
        "defaultLanguage": default_language,
    }


@router.post("/providers/import")
def import_llm_providers_endpoint(payload: ProviderImportPayload) -> dict[str, Any]:
    from .. import main as main_app
    from ..llm import DEFAULT_LLM_SETTINGS
    from ..secrets import persist_secret_fields

    init_db()
    imported: list[dict[str, Any]] = []
    with connect() as conn:
        existing_ids = {p["id"] for p in list_providers(conn)}
        for item in payload.providers:
            data = item.model_dump(exclude_none=True)
            pid = str(data.get("id") or "").strip()
            if pid and pid in existing_ids:
                imported.append(update_provider(conn, pid, data))
            else:
                created = create_provider(conn, data)
                existing_ids.add(created["id"])
                imported.append(created)
        routing = save_routing_config(conn, payload.routing.model_dump(exclude_none=True)) if payload.routing else get_routing_config(conn)

        retrieval_imported = False
        if payload.embedding is not None or payload.reranker is not None:
            previous_emb = get_setting(conn, "embedding", main_app.DEFAULT_EMBEDDING_SETTINGS)
            merged_emb = dict(previous_emb) if isinstance(previous_emb, dict) else {}
            for block in (payload.embedding, payload.reranker):
                if not isinstance(block, dict):
                    continue
                for key, value in block.items():
                    if "ApiKey" in key:
                        continue
                    merged_emb[key] = value
            normalized_emb = main_app._normalize_embedding_settings(merged_emb)
            persist_secret_fields(conn, "embedding", normalized_emb)
            retrieval_imported = True
        else:
            normalized_emb = main_app._normalize_embedding_settings(
                get_setting(conn, "embedding", main_app.DEFAULT_EMBEDDING_SETTINGS)
            )

        if payload.defaultLanguage and payload.defaultLanguage.strip():
            current_llm = get_setting(conn, "llm", DEFAULT_LLM_SETTINGS)
            updated_llm = {
                **DEFAULT_LLM_SETTINGS,
                **(current_llm if isinstance(current_llm, dict) else {}),
                "defaultLanguage": payload.defaultLanguage.strip(),
            }
            upsert_setting(conn, "llm", updated_llm)

    embedding_block, reranker_block = _split_public_embedding_and_reranker(normalized_emb)
    return {
        "imported": len(imported),
        "items": imported,
        "routing": routing,
        "retrievalImported": retrieval_imported,
        "embedding": embedding_block,
        "reranker": reranker_block,
    }


# ===== Literature Search Papertables (.papertable Artifacts) =====


@router.get("/sessions/{session_id}/papertables")
def list_session_papertables_endpoint(session_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        get_session(conn, session_id)
        items = list_session_papertables(conn, session_id)
    return {"items": items, "total": len(items)}


@router.get("/papertables/{table_id}")
def get_papertable_endpoint(table_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return get_papertable(conn, table_id)


@router.patch("/papertables/{table_id}")
def update_papertable_endpoint(table_id: str, payload: PapertableUpdatePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return update_papertable_meta(conn, table_id, name=payload.name, title=payload.title)


@router.delete("/papertables/{table_id}")
def delete_papertable_endpoint(table_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return delete_papertable(conn, table_id)


@router.delete("/papertables/{table_id}/rows/{row_id}")
def delete_papertable_row_endpoint(table_id: str, row_id: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return delete_papertable_row(conn, table_id, row_id)


@router.post("/papertables/{table_id}/rows/{row_id}/import")
def import_papertable_row_endpoint(
    table_id: str,
    row_id: str,
    payload: PapertableImportRowPayload,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    from backend.app import main as main_app

    init_db()
    with connect() as conn:
        table = get_papertable(conn, table_id)
    target = next((r for r in table.get("rows") or [] if str(r.get("rowId") or "") == row_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="文献行不存在。")

    candidate = papertable_row_to_discovery_candidate(target)
    import_res = main_app.import_discovered_paper(
        main_app.DiscoveryImportPayload(
            candidate=candidate,
            downloadPdf=payload.downloadPdf,
            buildKnowledge=payload.buildKnowledge,
        ),
        background_tasks=background_tasks,
    )
    with connect() as conn:
        refreshed_table = get_papertable(conn, table_id)
    return {"importResult": import_res, "papertable": refreshed_table}


@router.post("/papertables/{table_id}/import-batch")
def import_papertable_batch_endpoint(
    table_id: str,
    payload: PapertableBatchImportPayload,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    from backend.app import main as main_app

    init_db()
    with connect() as conn:
        table = get_papertable(conn, table_id)
    rows = table.get("rows") or []
    wanted = set(payload.rowIds or [])
    selected_rows = [r for r in rows if (not wanted or str(r.get("rowId") or "") in wanted)]
    if not selected_rows:
        raise HTTPException(status_code=400, detail="请选择要导入的文献行。")

    candidates = [papertable_row_to_discovery_candidate(r) for r in selected_rows[:25]]
    batch_res = main_app.import_discovered_papers_batch(
        main_app.DiscoveryBatchImportPayload(
            candidates=candidates,
            downloadPdf=payload.downloadPdf,
            buildKnowledge=payload.buildKnowledge,
        ),
        background_tasks=background_tasks,
    )
    with connect() as conn:
        refreshed_table = get_papertable(conn, table_id)
    return {"batchResult": batch_res, "papertable": refreshed_table}


@router.get("/papertables/columns/presets")
def list_papertable_column_presets_endpoint() -> dict[str, Any]:
    return {"items": list(PRESET_PAPERTABLE_COLUMNS.values())}


@router.post("/papertables/{table_id}/columns/stream")
async def stream_add_papertable_columns_endpoint(
    table_id: str,
    payload: PapertableAddColumnsPayload,
) -> StreamingResponse:
    init_db()
    with connect() as conn:
        get_papertable(conn, table_id)
    if not payload.columns:
        raise HTTPException(status_code=400, detail="请至少选择一个要提取的分析列。")

    cols_input = [c.model_dump(exclude_none=True) for c in payload.columns]

    async def event_generator():
        try:
            async for event_type, data in stream_extract_papertable_columns(
                conn_factory=connect,
                table_id=table_id,
                columns_input=cols_input,
                overwrite=payload.overwrite,
            ):
                yield f"event: {event_type}\ndata: {json_dump(data)}\n\n"
            yield f"event: done\ndata: {json_dump({'tableId': table_id})}\n\n"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Unhandled error inside papertable column SSE stream (table_id=%s)", table_id)
            yield f"event: error\ndata: {json_dump({'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete("/papertables/{table_id}/columns/{column_key}")
def delete_papertable_column_endpoint(table_id: str, column_key: str) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return delete_papertable_column(conn, table_id, column_key)


@router.post("/papertables/{table_id}/filter")
def filter_papertable_endpoint(table_id: str, payload: PapertableFilterPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return filter_papertable_rows(
            conn,
            table_id=table_id,
            min_score=payload.minScore,
            max_score=payload.maxScore,
            relevance_tags=payload.relevanceTags,
            sources=payload.sources,
            doc_types=payload.docTypes,
            year_from=payload.yearFrom,
            year_to=payload.yearTo,
            require_pdf=payload.requirePdf,
            require_open_access=payload.requireOpenAccess,
            require_in_library=payload.requireInLibrary,
            include_keywords=payload.includeKeywords,
            exclude_keywords=payload.excludeKeywords,
            keep_row_ids=payload.keepRowIds,
            remove_row_ids=payload.removeRowIds,
            sort_by=payload.sortBy,
            limit=payload.limit,
            save_as_new_table=payload.saveAsNewTable,
            new_table_name=payload.newTableName,
        )
