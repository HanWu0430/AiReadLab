from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse

from ..database import connect, get_skills_dir, init_db, json_dump
from .actions import confirm_action_proposal, reject_action_proposal
from .models import (
    AgentSettingsPayload,
    AgentTurnPayload,
    CreateSessionPayload,
    DISCLAIMER_VERSION,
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
from .runtime import run_agent_turn_stream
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
        async for event_type, data in run_agent_turn_stream(
            session_id=session_id,
            user_input=payload.input,
            skill_id=payload.skillId,
            approval_mode_override=payload.approvalMode,
            model_selection_override=payload.modelSelection,
            ephemeral_context=payload.ephemeralContext,
            is_disconnected=request.is_disconnected,
        ):
            yield f"event: {event_type}\ndata: {json_dump(data)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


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
    from backend.app import main as main_app

    init_db()
    with connect() as conn:
        knowledge_mode_enabled = main_app._knowledge_mode_enabled(conn)
        skills = load_all_skills(conn)
    filtered = []
    for s in skills:
        if not includeDisabled and not s.enabled:
            continue
        if scope and scope not in s.scopes:
            continue
        api_item = s.to_api(include_body=True)
        api_item["eligibleInCurrentMode"] = not (s.requires_knowledge_mode and not knowledge_mode_enabled)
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


@router.post("/providers/export")
def export_llm_providers_endpoint() -> dict[str, Any]:
    """Export sanitized provider pool & routing config (API keys excluded)."""
    init_db()
    with connect() as conn:
        items = list_providers(conn)
        routing = get_routing_config(conn)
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
    return {"version": 1, "providers": sanitized, "routing": routing}


@router.post("/providers/import")
def import_llm_providers_endpoint(payload: ProviderImportPayload) -> dict[str, Any]:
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
    return {"imported": len(imported), "items": imported, "routing": routing}
