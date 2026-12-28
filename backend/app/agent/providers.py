from __future__ import annotations

import asyncio
import re
import sqlite3
import uuid
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from fastapi import HTTPException

from ..database import connect, get_setting, json_dump, json_load, now_iso, row_to_dict, upsert_setting
from ..llm import DEFAULT_LLM_SETTINGS, LLMError, chat, list_models
from ..secrets import delete_secret, get_secret_ok, load_settings_with_secrets, set_secret


VALID_TIERS = ("fast", "balanced", "reasoning")
VALID_PROTOCOLS = {"openai_compatible", "ollama"}

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "openai",
        "name": "OpenAI 官方",
        "protocol": "openai_compatible",
        "baseUrl": "https://api.openai.com/v1",
        "apiMode": "chat_completions",
        "suggestedModels": ["gpt-4.1-mini", "gpt-4.1", "o4-mini"],
    },
    {
        "id": "deepseek",
        "name": "DeepSeek 官方",
        "protocol": "openai_compatible",
        "baseUrl": "https://api.deepseek.com/v1",
        "apiMode": "chat_completions",
        "suggestedModels": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "qwen",
        "name": "通义千问 (DashScope)",
        "protocol": "openai_compatible",
        "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "apiMode": "chat_completions",
        "suggestedModels": ["qwen-turbo", "qwen-plus", "qwen-max", "qwq-plus"],
    },
    {
        "id": "zhipu",
        "name": "智谱 GLM",
        "protocol": "openai_compatible",
        "baseUrl": "https://open.bigmodel.cn/api/paas/v4",
        "apiMode": "chat_completions",
        "suggestedModels": ["glm-4-flash", "glm-4-plus", "glm-z1-plus"],
    },
    {
        "id": "moonshot",
        "name": "Moonshot / Kimi",
        "protocol": "openai_compatible",
        "baseUrl": "https://api.moonshot.cn/v1",
        "apiMode": "chat_completions",
        "suggestedModels": ["moonshot-v1-32k", "kimi-k2-0711-preview"],
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 (SiliconFlow)",
        "protocol": "openai_compatible",
        "baseUrl": "https://api.siliconflow.cn/v1",
        "apiMode": "chat_completions",
        "suggestedModels": ["Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3", "deepseek-ai/DeepSeek-R1"],
    },
    {
        "id": "relay",
        "name": "第三方中转 / 聚合网关",
        "protocol": "openai_compatible",
        "baseUrl": "https://your-relay.example/v1",
        "apiMode": "chat_completions",
        "suggestedModels": ["claude-sonnet-4-5", "gpt-4.1", "gemini-2.5-pro"],
    },
    {
        "id": "ollama",
        "name": "本地 Ollama",
        "protocol": "ollama",
        "baseUrl": "http://127.0.0.1:11434",
        "apiMode": "chat_completions",
        "suggestedModels": ["qwen2.5:14b", "llama3.1", "deepseek-r1:14b"],
    },
]

_REASONING_KEYWORDS = (
    "推导", "证明", "公式", "消融", "对比", "综述", "局限", "批判", "复现", "架构",
    "深入", "优缺点", "评估", "为什么", "差异", "权衡", "设计原理",
    "derive", "proof", "equation", "ablation", "compare", "comparison", "survey",
    "critique", "limitation", "reproduce", "trade-off", "methodology", "benchmark",
)
_FAST_KEYWORDS = (
    "翻译", "什么意思", "解释一下", "第几页", "哪一页", "作者", "年份", "标题", "doi", "arxiv",
    "translate", "what is", "which page", "define", "acronym", "缩写", "术语",
)


@dataclass(frozen=True)
class ResolvedModelCandidate:
    provider_id: str
    provider_name: str
    protocol: str
    model: str
    llm_settings: dict[str, Any]
    tier: str
    route_reason: str
    is_fallback: bool = False


def _provider_secret_key(provider_id: str) -> str:
    return f"llm_provider:{provider_id}:apiKey"


def _normalize_models_list(raw_models: Any, default_model: str = "") -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    items = raw_models if isinstance(raw_models, list) else []
    for item in items:
        if isinstance(item, str):
            mid = item.strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            normalized.append({"id": mid, "label": mid, "tiers": [], "enabled": True})
            continue
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        tiers = [str(t) for t in (item.get("tiers") or []) if str(t) in VALID_TIERS]
        normalized.append(
            {
                "id": mid,
                "label": str(item.get("label") or mid).strip() or mid,
                "tiers": tiers,
                "enabled": bool(item.get("enabled", True)),
            }
        )
    if default_model and default_model.strip() and default_model.strip() not in seen:
        dm = default_model.strip()
        normalized.insert(0, {"id": dm, "label": dm, "tiers": [], "enabled": True})
    return normalized


def ensure_default_provider_seeded(conn: sqlite3.Connection) -> None:
    """Lazily migrate legacy single `llm` setting into the multi-provider pool when empty."""
    count = int(conn.execute("SELECT COUNT(*) AS cnt FROM llm_providers").fetchone()["cnt"] or 0)
    if count > 0:
        return
    legacy = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
    protocol = str(legacy.get("provider") or "openai_compatible")
    if protocol not in VALID_PROTOCOLS:
        protocol = "openai_compatible"
    is_ollama = protocol == "ollama"
    base_url = str(legacy.get("ollamaUrl") if is_ollama else legacy.get("baseUrl") or "").strip()
    default_model = str(legacy.get("ollamaModel") if is_ollama else legacy.get("model") or "").strip()
    preset = "ollama" if is_ollama else str(legacy.get("llmPreset") or "openai")
    name = "默认渠道（Ollama）" if is_ollama else f"默认渠道（{preset}）"
    now = now_iso()
    models = _normalize_models_list([], default_model=default_model)

    conn.execute(
        """
        INSERT OR IGNORE INTO llm_providers(
            id, name, preset, protocol, base_url, api_mode, api_path,
            auth_header_name, auth_header_prefix, extra_headers, extra_body,
            default_model, models_json, enabled, sort_order, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
        """,
        (
            "default",
            name,
            preset,
            protocol,
            base_url,
            str(legacy.get("apiMode") or "chat_completions"),
            str(legacy.get("apiPath") or ""),
            str(legacy.get("authHeaderName") or "Authorization"),
            str(legacy.get("authHeaderPrefix") if legacy.get("authHeaderPrefix") is not None else "Bearer"),
            str(legacy.get("extraHeaders") or ""),
            str(legacy.get("extraBody") or ""),
            default_model,
            json_dump(models),
            now,
            now,
        ),
    )
    legacy_key = str(legacy.get("apiKey") or "").strip()
    if legacy_key:
        set_secret(_provider_secret_key("default"), legacy_key, conn=conn)


def sync_legacy_llm_to_default_provider(conn: sqlite3.Connection, llm_settings: dict[str, Any]) -> None:
    """Keep the 'default' provider mirrored when legacy POST /settings/llm is called."""
    ensure_default_provider_seeded(conn)
    row = conn.execute("SELECT id, models_json FROM llm_providers WHERE id = 'default'").fetchone()
    if not row:
        return
    protocol = str(llm_settings.get("provider") or "openai_compatible")
    if protocol not in VALID_PROTOCOLS:
        protocol = "openai_compatible"
    is_ollama = protocol == "ollama"
    base_url = str(llm_settings.get("ollamaUrl") if is_ollama else llm_settings.get("baseUrl") or "").strip()
    default_model = str(llm_settings.get("ollamaModel") if is_ollama else llm_settings.get("model") or "").strip()
    existing_models = json_load(row["models_json"], [])
    models = _normalize_models_list(existing_models, default_model=default_model)
    conn.execute(
        """
        UPDATE llm_providers
        SET protocol = ?, base_url = ?, api_mode = ?, api_path = ?,
            auth_header_name = ?, auth_header_prefix = ?, extra_headers = ?, extra_body = ?,
            default_model = ?, models_json = ?, updated_at = ?
        WHERE id = 'default'
        """,
        (
            protocol,
            base_url,
            str(llm_settings.get("apiMode") or "chat_completions"),
            str(llm_settings.get("apiPath") or ""),
            str(llm_settings.get("authHeaderName") or "Authorization"),
            str(llm_settings.get("authHeaderPrefix") if llm_settings.get("authHeaderPrefix") is not None else "Bearer"),
            str(llm_settings.get("extraHeaders") or ""),
            str(llm_settings.get("extraBody") or ""),
            default_model,
            json_dump(models),
            now_iso(),
        ),
    )
    api_key = str(llm_settings.get("apiKey") or "").strip()
    if api_key:
        set_secret(_provider_secret_key("default"), api_key, conn=conn)


def _provider_row_to_api(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    data = row_to_dict(row)
    pid = str(data["id"])
    secret = get_secret_ok(_provider_secret_key(pid), conn=conn)
    models = _normalize_models_list(json_load(data.get("models_json"), []), default_model=str(data.get("default_model") or ""))
    return {
        "id": pid,
        "name": data["name"],
        "preset": data["preset"],
        "protocol": data["protocol"],
        "baseUrl": data["base_url"],
        "apiMode": data["api_mode"],
        "apiPath": data["api_path"],
        "authHeaderName": data["auth_header_name"],
        "authHeaderPrefix": data["auth_header_prefix"],
        "extraHeaders": data["extra_headers"],
        "extraBody": data["extra_body"],
        "defaultModel": data["default_model"],
        "models": models,
        "enabled": bool(data["enabled"]),
        "sortOrder": int(data["sort_order"] or 0),
        "apiKeySet": bool(secret),
        "lastStatus": data.get("last_status"),
        "lastLatencyMs": data.get("last_latency_ms"),
        "lastCheckedAt": data.get("last_checked_at"),
        "lastError": data.get("last_error"),
        "createdAt": data["created_at"],
        "updatedAt": data["updated_at"],
    }


def _provider_row_to_llm_settings(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    model_override: str | None = None,
) -> dict[str, Any]:
    data = row_to_dict(row)
    pid = str(data["id"])
    protocol = str(data["protocol"] or "openai_compatible")
    secret = get_secret_ok(_provider_secret_key(pid), conn=conn) or ""
    chosen_model = (model_override or "").strip() or str(data.get("default_model") or "").strip()
    legacy_lang = str((get_setting(conn, "llm", {}) or {}).get("defaultLanguage") or "中文")
    if protocol == "ollama":
        return {
            **DEFAULT_LLM_SETTINGS,
            "provider": "ollama",
            "ollamaUrl": str(data.get("base_url") or "http://127.0.0.1:11434"),
            "ollamaModel": chosen_model,
            "defaultLanguage": legacy_lang,
        }
    return {
        **DEFAULT_LLM_SETTINGS,
        "provider": "openai_compatible",
        "llmPreset": data.get("preset") or "custom",
        "baseUrl": str(data.get("base_url") or ""),
        "apiKey": secret,
        "model": chosen_model,
        "apiMode": str(data.get("api_mode") or "chat_completions"),
        "apiPath": str(data.get("api_path") or ""),
        "authHeaderName": str(data.get("auth_header_name") or "Authorization"),
        "authHeaderPrefix": str(data.get("auth_header_prefix") if data.get("auth_header_prefix") is not None else "Bearer"),
        "extraHeaders": str(data.get("extra_headers") or ""),
        "extraBody": str(data.get("extra_body") or ""),
        "defaultLanguage": legacy_lang,
    }


def list_providers(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    ensure_default_provider_seeded(conn)
    rows = conn.execute("SELECT * FROM llm_providers ORDER BY sort_order ASC, created_at ASC").fetchall()
    return [_provider_row_to_api(conn, row) for row in rows]


def get_provider(conn: sqlite3.Connection, provider_id: str) -> dict[str, Any]:
    ensure_default_provider_seeded(conn)
    row = conn.execute("SELECT * FROM llm_providers WHERE id = ?", (provider_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"AI 供应商配置不存在：{provider_id}")
    return _provider_row_to_api(conn, row)


def _slugify_provider_id(raw_id: str | None, name: str) -> str:
    candidate = re.sub(r"[^a-z0-9-]+", "-", (raw_id or name or "").strip().lower()).strip("-")
    if len(candidate) < 2:
        candidate = f"provider-{uuid.uuid4().hex[:8]}"
    return candidate[:48]


def create_provider(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_default_provider_seeded(conn)
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写供应商名称。")
    protocol = str(payload.get("protocol") or "openai_compatible").strip()
    if protocol not in VALID_PROTOCOLS:
        raise HTTPException(status_code=400, detail=f"不支持的协议类型：{protocol}")

    base_id = _slugify_provider_id(payload.get("id"), name)
    pid = base_id
    suffix = 2
    while conn.execute("SELECT 1 FROM llm_providers WHERE id = ?", (pid,)).fetchone():
        pid = f"{base_id}-{suffix}"
        suffix += 1

    default_model = str(payload.get("defaultModel") or "").strip()
    models = _normalize_models_list(payload.get("models"), default_model=default_model)
    max_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) AS m FROM llm_providers").fetchone()["m"]
    now = now_iso()

    conn.execute(
        """
        INSERT INTO llm_providers(
            id, name, preset, protocol, base_url, api_mode, api_path,
            auth_header_name, auth_header_prefix, extra_headers, extra_body,
            default_model, models_json, enabled, sort_order, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            pid,
            name,
            str(payload.get("preset") or "custom").strip() or "custom",
            protocol,
            str(payload.get("baseUrl") or "").strip(),
            str(payload.get("apiMode") or "chat_completions"),
            str(payload.get("apiPath") or "").strip(),
            str(payload.get("authHeaderName") or "Authorization").strip() or "Authorization",
            str(payload.get("authHeaderPrefix") if payload.get("authHeaderPrefix") is not None else "Bearer"),
            str(payload.get("extraHeaders") or ""),
            str(payload.get("extraBody") or ""),
            default_model,
            json_dump(models),
            1 if payload.get("enabled", True) else 0,
            int(max_order or 0) + 1,
            now,
            now,
        ),
    )
    api_key = str(payload.get("apiKey") or "").strip()
    if api_key:
        set_secret(_provider_secret_key(pid), api_key, conn=conn)
    row = conn.execute("SELECT * FROM llm_providers WHERE id = ?", (pid,)).fetchone()
    return _provider_row_to_api(conn, row)


def update_provider(conn: sqlite3.Connection, provider_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_default_provider_seeded(conn)
    row = conn.execute("SELECT * FROM llm_providers WHERE id = ?", (provider_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"AI 供应商配置不存在：{provider_id}")
    current = row_to_dict(row)

    protocol = str(payload.get("protocol") or current["protocol"]).strip()
    if protocol not in VALID_PROTOCOLS:
        raise HTTPException(status_code=400, detail=f"不支持的协议类型：{protocol}")

    default_model = (
        str(payload["defaultModel"]).strip()
        if payload.get("defaultModel") is not None
        else str(current["default_model"] or "")
    )
    raw_models = payload["models"] if payload.get("models") is not None else json_load(current["models_json"], [])
    models = _normalize_models_list(raw_models, default_model=default_model)

    conn.execute(
        """
        UPDATE llm_providers
        SET name = ?, preset = ?, protocol = ?, base_url = ?, api_mode = ?, api_path = ?,
            auth_header_name = ?, auth_header_prefix = ?, extra_headers = ?, extra_body = ?,
            default_model = ?, models_json = ?, enabled = ?, sort_order = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            str(payload.get("name") or current["name"]).strip() or current["name"],
            str(payload.get("preset") if payload.get("preset") is not None else current["preset"]),
            protocol,
            str(payload.get("baseUrl") if payload.get("baseUrl") is not None else current["base_url"]).strip(),
            str(payload.get("apiMode") if payload.get("apiMode") is not None else current["api_mode"]),
            str(payload.get("apiPath") if payload.get("apiPath") is not None else current["api_path"]).strip(),
            str(payload.get("authHeaderName") if payload.get("authHeaderName") is not None else current["auth_header_name"]).strip() or "Authorization",
            str(payload.get("authHeaderPrefix") if payload.get("authHeaderPrefix") is not None else current["auth_header_prefix"]),
            str(payload.get("extraHeaders") if payload.get("extraHeaders") is not None else current["extra_headers"]),
            str(payload.get("extraBody") if payload.get("extraBody") is not None else current["extra_body"]),
            default_model,
            json_dump(models),
            1 if (payload["enabled"] if payload.get("enabled") is not None else bool(current["enabled"])) else 0,
            int(payload["sortOrder"]) if payload.get("sortOrder") is not None else int(current["sort_order"] or 0),
            now_iso(),
            provider_id,
        ),
    )

    if payload.get("clearApiKey"):
        delete_secret(_provider_secret_key(provider_id), conn=conn)
    elif payload.get("apiKey"):
        set_secret(_provider_secret_key(provider_id), str(payload["apiKey"]).strip(), conn=conn)

    updated = conn.execute("SELECT * FROM llm_providers WHERE id = ?", (provider_id,)).fetchone()
    return _provider_row_to_api(conn, updated)


def delete_provider(conn: sqlite3.Connection, provider_id: str) -> dict[str, Any]:
    ensure_default_provider_seeded(conn)
    row = conn.execute("SELECT id FROM llm_providers WHERE id = ?", (provider_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"AI 供应商配置不存在：{provider_id}")
    total = int(conn.execute("SELECT COUNT(*) AS cnt FROM llm_providers").fetchone()["cnt"] or 0)
    if total <= 1:
        raise HTTPException(status_code=400, detail="至少需要保留一个 AI 供应商配置。")
    conn.execute("DELETE FROM llm_providers WHERE id = ?", (provider_id,))
    delete_secret(_provider_secret_key(provider_id), conn=conn)

    # Clean dangling routing references
    routing = get_routing_config(conn)
    changed = False
    for tier in VALID_TIERS:
        slot = routing["slots"].get(tier) or {}
        if slot.get("providerId") == provider_id:
            routing["slots"][tier] = {"providerId": "", "model": ""}
            changed = True
    tr_slot = routing.get("translation") or {}
    if tr_slot.get("providerId") == provider_id:
        routing["translation"] = {"providerId": "", "model": ""}
        changed = True
    next_fallbacks = [fb for fb in routing["fallbacks"] if fb.get("providerId") != provider_id]
    if len(next_fallbacks) != len(routing["fallbacks"]):
        routing["fallbacks"] = next_fallbacks
        changed = True
    if changed:
        upsert_setting(conn, "llm_routing", routing)
    return {"deleted": True, "id": provider_id}


def get_routing_config(conn: sqlite3.Connection) -> dict[str, Any]:
    ensure_default_provider_seeded(conn)
    providers = list_providers(conn)
    first_enabled = next((p for p in providers if p["enabled"]), providers[0] if providers else None)
    fallback_pid = first_enabled["id"] if first_enabled else "default"
    fallback_model = (first_enabled["defaultModel"] if first_enabled else "") or ""

    saved = get_setting(conn, "llm_routing", {})
    saved_dict = saved if isinstance(saved, dict) else {}
    raw_slots = saved_dict.get("slots") if isinstance(saved_dict.get("slots"), dict) else {}

    slots: dict[str, dict[str, str]] = {}
    for tier in VALID_TIERS:
        entry = raw_slots.get(tier) if isinstance(raw_slots.get(tier), dict) else {}
        pid = str(entry.get("providerId") or "").strip() or fallback_pid
        model = str(entry.get("model") or "").strip() or fallback_model
        slots[tier] = {"providerId": pid, "model": model}

    raw_translation = saved_dict.get("translation") if isinstance(saved_dict.get("translation"), dict) else {}
    tr_pid = str(raw_translation.get("providerId") or "").strip()
    tr_model = str(raw_translation.get("model") or "").strip() if tr_pid else ""
    translation = {"providerId": tr_pid, "model": tr_model}

    raw_fallbacks = saved_dict.get("fallbacks") if isinstance(saved_dict.get("fallbacks"), list) else []
    fallbacks: list[dict[str, str]] = []
    for item in raw_fallbacks:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("providerId") or "").strip()
        model = str(item.get("model") or "").strip()
        if pid:
            fallbacks.append({"providerId": pid, "model": model})

    default_tier = str(saved_dict.get("defaultTier") or "balanced")
    if default_tier not in VALID_TIERS:
        default_tier = "balanced"

    return {
        "defaultTier": default_tier,
        "autoRoutingEnabled": bool(saved_dict.get("autoRoutingEnabled", True)),
        "slots": slots,
        "translation": translation,
        "fallbacks": fallbacks,
    }


def save_routing_config(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    current = get_routing_config(conn)
    next_cfg = {
        "defaultTier": current["defaultTier"],
        "autoRoutingEnabled": current["autoRoutingEnabled"],
        "slots": dict(current["slots"]),
        "translation": dict(current.get("translation") or {"providerId": "", "model": ""}),
        "fallbacks": list(current["fallbacks"]),
    }
    if payload.get("defaultTier") in VALID_TIERS:
        next_cfg["defaultTier"] = payload["defaultTier"]
    if payload.get("autoRoutingEnabled") is not None:
        next_cfg["autoRoutingEnabled"] = bool(payload["autoRoutingEnabled"])
    if isinstance(payload.get("slots"), dict):
        for tier in VALID_TIERS:
            if isinstance(payload["slots"].get(tier), dict):
                entry = payload["slots"][tier]
                next_cfg["slots"][tier] = {
                    "providerId": str(entry.get("providerId") or "").strip(),
                    "model": str(entry.get("model") or "").strip(),
                }
    if isinstance(payload.get("translation"), dict):
        tr_entry = payload["translation"]
        tr_pid = str(tr_entry.get("providerId") or "").strip()
        tr_model = str(tr_entry.get("model") or "").strip() if tr_pid else ""
        next_cfg["translation"] = {"providerId": tr_pid, "model": tr_model}
    if isinstance(payload.get("fallbacks"), list):
        cleaned = []
        for item in payload["fallbacks"]:
            if isinstance(item, dict) and str(item.get("providerId") or "").strip():
                cleaned.append(
                    {
                        "providerId": str(item["providerId"]).strip(),
                        "model": str(item.get("model") or "").strip(),
                    }
                )
        next_cfg["fallbacks"] = cleaned
    upsert_setting(conn, "llm_routing", next_cfg)
    return get_routing_config(conn)


def choose_auto_tier(
    *,
    user_input: str,
    scope_type: str,
    skill_model_tier: str | None = None,
    selected_text_len: int = 0,
    default_tier: str = "balanced",
) -> tuple[str, str]:
    """Deterministic, zero-latency heuristic router for `auto` model selection."""
    if skill_model_tier in VALID_TIERS:
        return skill_model_tier, f"按当前 Skill 推荐档位（{skill_model_tier}）"

    text = (user_input or "").strip()
    lowered = text.lower()

    if scope_type == "topic" or any(kw in lowered for kw in _REASONING_KEYWORDS) or (len(text) + selected_text_len > 650):
        return "reasoning", "问题涉及深度推演/跨文对比或较长上下文，自动选用强推理档"

    if len(text) <= 90 and selected_text_len <= 400 and any(kw in lowered for kw in _FAST_KEYWORDS):
        return "fast", "轻量查询/翻译类问题，自动选用极速档"

    tier = default_tier if default_tier in VALID_TIERS else "balanced"
    return tier, f"常规精读与工具调用，自动选用主力档（{tier}）"


def resolve_model_candidates(
    conn: sqlite3.Connection,
    *,
    selection: str | None = None,
    user_input: str = "",
    scope_type: str = "global",
    skill_model_tier: str | None = None,
    selected_text_len: int = 0,
) -> list[ResolvedModelCandidate]:
    """Resolve ordered primary + fallback model candidates for an Agent turn."""
    ensure_default_provider_seeded(conn)
    routing = get_routing_config(conn)
    rows = conn.execute("SELECT * FROM llm_providers ORDER BY sort_order ASC, created_at ASC").fetchall()
    rows_by_id = {str(r["id"]): r for r in rows}
    enabled_rows = [r for r in rows if bool(r["enabled"])]

    def _make_candidate(
        provider_id: str,
        model: str,
        *,
        tier: str,
        reason: str,
        is_fallback: bool,
    ) -> ResolvedModelCandidate | None:
        row = rows_by_id.get(provider_id)
        if not row or (is_fallback and not bool(row["enabled"])):
            return None
        chosen_model = (model or "").strip() or str(row["default_model"] or "").strip()
        if not chosen_model:
            return None
        return ResolvedModelCandidate(
            provider_id=str(row["id"]),
            provider_name=str(row["name"]),
            protocol=str(row["protocol"]),
            model=chosen_model,
            llm_settings=_provider_row_to_llm_settings(conn, row, model_override=chosen_model),
            tier=tier,
            route_reason=reason,
            is_fallback=is_fallback,
        )

    sel = (selection or "auto").strip()
    primary: ResolvedModelCandidate | None = None

    if sel.startswith("provider:"):
        # Format: provider:<provider_id>:<model_id>
        parts = sel.split(":", 2)
        if len(parts) == 3:
            pid, mid = parts[1].strip(), parts[2].strip()
            primary = _make_candidate(pid, mid, tier="manual", reason="用户手动指定模型", is_fallback=False)
    elif sel.startswith("tier:"):
        tier = sel.split(":", 1)[1].strip()
        if tier in VALID_TIERS:
            slot = routing["slots"].get(tier) or {}
            primary = _make_candidate(
                slot.get("providerId") or "",
                slot.get("model") or "",
                tier=tier,
                reason=f"手动选用 {tier} 档位",
                is_fallback=False,
            )
    else:
        # "auto" mode
        if routing.get("autoRoutingEnabled", True):
            tier, reason = choose_auto_tier(
                user_input=user_input,
                scope_type=scope_type,
                skill_model_tier=skill_model_tier,
                selected_text_len=selected_text_len,
                default_tier=routing.get("defaultTier") or "balanced",
            )
        else:
            tier = routing.get("defaultTier") or "balanced"
            reason = f"使用默认档位（{tier}）"
        slot = routing["slots"].get(tier) or {}
        primary = _make_candidate(
            slot.get("providerId") or "",
            slot.get("model") or "",
            tier=tier,
            reason=reason,
            is_fallback=False,
        )

    candidates: list[ResolvedModelCandidate] = []
    seen_pairs: set[tuple[str, str]] = set()

    if primary is not None:
        candidates.append(primary)
        seen_pairs.add((primary.provider_id, primary.model))

    # Append configured fallback chain
    for fb in routing.get("fallbacks") or []:
        cand = _make_candidate(
            fb.get("providerId") or "",
            fb.get("model") or "",
            tier="fallback",
            reason="主线路不可用，自动切换至备用线路",
            is_fallback=True,
        )
        if cand and (cand.provider_id, cand.model) not in seen_pairs:
            candidates.append(cand)
            seen_pairs.add((cand.provider_id, cand.model))

    # Ultimate safety net: first enabled provider or legacy settings
    if not candidates:
        if enabled_rows:
            r = enabled_rows[0]
            dm = str(r["default_model"] or "").strip() or "gpt-4.1-mini"
            candidates.append(
                ResolvedModelCandidate(
                    provider_id=str(r["id"]),
                    provider_name=str(r["name"]),
                    protocol=str(r["protocol"]),
                    model=dm,
                    llm_settings=_provider_row_to_llm_settings(conn, r, model_override=dm),
                    tier="balanced",
                    route_reason="回退至默认启用渠道",
                    is_fallback=False,
                )
            )
        else:
            legacy = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
            proto = str(legacy.get("provider") or "openai_compatible")
            dm = str(legacy.get("ollamaModel") if proto == "ollama" else legacy.get("model") or "")
            candidates.append(
                ResolvedModelCandidate(
                    provider_id="default",
                    provider_name="默认渠道",
                    protocol=proto,
                    model=dm,
                    llm_settings=legacy,
                    tier="balanced",
                    route_reason="使用基础 AI 设置",
                    is_fallback=False,
                )
            )

    return candidates


def resolve_translate_llm_candidates(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Resolve ordered LLM settings candidates for selection translation: explicit translation slot -> `fast` slot -> fallbacks."""
    count = int(conn.execute("SELECT COUNT(*) AS cnt FROM llm_providers").fetchone()["cnt"] or 0)
    if count == 0:
        return [load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)]

    routing = get_routing_config(conn)
    tr_slot = routing.get("translation") if isinstance(routing.get("translation"), dict) else {}
    tr_pid = str(tr_slot.get("providerId") or "").strip()
    tr_model = str(tr_slot.get("model") or "").strip()

    if tr_pid:
        row = conn.execute("SELECT enabled FROM llm_providers WHERE id = ?", (tr_pid,)).fetchone()
        if row and bool(row["enabled"]):
            candidates = resolve_model_candidates(conn, selection=f"provider:{tr_pid}:{tr_model}")
            if candidates:
                return [c.llm_settings for c in candidates]

    candidates = resolve_model_candidates(conn, selection="tier:fast")
    if candidates:
        return [c.llm_settings for c in candidates]
    return [load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)]


def resolve_translate_llm_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    """Use the explicit translation slot when configured, otherwise fall back to `fast` slot."""
    return resolve_translate_llm_candidates(conn)[0]


def build_selectable_models_catalog(conn: sqlite3.Connection) -> dict[str, Any]:
    providers = list_providers(conn)
    routing = get_routing_config(conn)
    groups: list[dict[str, Any]] = []
    for p in providers:
        if not p["enabled"]:
            continue
        enabled_models = [m for m in p["models"] if m.get("enabled", True)]
        if not enabled_models and p["defaultModel"]:
            enabled_models = [{"id": p["defaultModel"], "label": p["defaultModel"], "tiers": [], "enabled": True}]
        if not enabled_models:
            continue
        groups.append(
            {
                "providerId": p["id"],
                "providerName": p["name"],
                "protocol": p["protocol"],
                "lastStatus": p["lastStatus"],
                "lastLatencyMs": p["lastLatencyMs"],
                "models": enabled_models,
            }
        )
    return {
        "routing": routing,
        "providers": groups,
    }


async def test_provider_connection(provider_id: str, model_override: str | None = None) -> dict[str, Any]:
    with connect() as conn:
        ensure_default_provider_seeded(conn)
        row = conn.execute("SELECT * FROM llm_providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"AI 供应商配置不存在：{provider_id}")
        llm_settings = _provider_row_to_llm_settings(conn, row, model_override=model_override)
        provider_name = str(row["name"])

    started = perf_counter()
    now = now_iso()
    try:
        content, proto, model = await chat(
            llm_settings,
            [
                {"role": "system", "content": "Reply briefly in Chinese."},
                {"role": "user", "content": "请回复：连接正常"},
            ],
        )
        elapsed_ms = int((perf_counter() - started) * 1000)
        with connect() as conn:
            conn.execute(
                """
                UPDATE llm_providers
                SET last_status = 'ok', last_latency_ms = ?, last_checked_at = ?, last_error = NULL
                WHERE id = ?
                """,
                (elapsed_ms, now, provider_id),
            )
        return {
            "providerId": provider_id,
            "providerName": provider_name,
            "ok": True,
            "protocol": proto,
            "model": model,
            "elapsedMs": elapsed_ms,
            "sample": content.strip()[:120],
            "message": f"连接正常（{elapsed_ms} ms）",
        }
    except LLMError as exc:
        elapsed_ms = int((perf_counter() - started) * 1000)
        with connect() as conn:
            conn.execute(
                """
                UPDATE llm_providers
                SET last_status = 'error', last_latency_ms = ?, last_checked_at = ?, last_error = ?
                WHERE id = ?
                """,
                (elapsed_ms, now, str(exc)[:400], provider_id),
            )
        return {
            "providerId": provider_id,
            "providerName": provider_name,
            "ok": False,
            "elapsedMs": elapsed_ms,
            "message": str(exc),
        }


async def test_all_enabled_providers() -> list[dict[str, Any]]:
    with connect() as conn:
        providers = [p for p in list_providers(conn) if p["enabled"]]
    if not providers:
        return []
    return list(await asyncio.gather(*(test_provider_connection(p["id"]) for p in providers)))


async def fetch_provider_models(provider_id: str) -> dict[str, Any]:
    with connect() as conn:
        ensure_default_provider_seeded(conn)
        row = conn.execute("SELECT * FROM llm_providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"AI 供应商配置不存在：{provider_id}")
        llm_settings = _provider_row_to_llm_settings(conn, row)
    started = perf_counter()
    try:
        models = await list_models(llm_settings)
        elapsed_ms = int((perf_counter() - started) * 1000)
        return {
            "providerId": provider_id,
            "ok": True,
            "elapsedMs": elapsed_ms,
            "models": models,
            "message": f"拉取成功，共 {len(models)} 个模型。",
        }
    except LLMError as exc:
        elapsed_ms = int((perf_counter() - started) * 1000)
        return {
            "providerId": provider_id,
            "ok": False,
            "elapsedMs": elapsed_ms,
            "models": [],
            "message": str(exc),
        }
