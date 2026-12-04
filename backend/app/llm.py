from __future__ import annotations

import json
import re
from typing import Any

import httpx


class LLMError(RuntimeError):
    pass


DEFAULT_LLM_SETTINGS = {
    "provider": "openai_compatible",
    "llmPreset": "openai",
    "baseUrl": "https://api.openai.com/v1",
    "apiKey": "",
    "model": "gpt-4.1-mini",
    "apiMode": "chat_completions",
    "apiPath": "",
    "authHeaderName": "Authorization",
    "authHeaderPrefix": "Bearer",
    "extraHeaders": "",
    "extraBody": "",
    "ollamaUrl": "http://127.0.0.1:11434",
    "ollamaModel": "llama3.1",
    "defaultLanguage": "中文",
}


def _safe_error_preview(text: str, limit: int = 300) -> str:
    preview = (text or "")[:limit]
    return re.sub(r"sk-[A-Za-z0-9_*-]{8,}", "sk-***", preview)


async def chat(settings: dict[str, Any], messages: list[dict[str, str]]) -> tuple[str, str, str]:
    merged = {**DEFAULT_LLM_SETTINGS, **(settings or {})}
    provider = merged.get("provider", "openai_compatible")
    if provider == "ollama":
        return await _chat_ollama(merged, messages)
    return await _chat_openai_compatible(merged, messages)


async def list_models(settings: dict[str, Any]) -> list[dict[str, Any]]:
    merged = {**DEFAULT_LLM_SETTINGS, **(settings or {})}
    provider = merged.get("provider", "openai_compatible")
    if provider == "ollama":
        return await _list_ollama_models(merged)
    return await _list_openai_compatible_models(merged)


async def chat_stream(settings: dict[str, Any], messages: list[dict[str, str]]):
    """Yield assistant text chunks from the configured provider.

    Lets the frontend render translations incrementally instead of waiting for
    the complete response.
    """
    merged = {**DEFAULT_LLM_SETTINGS, **(settings or {})}
    provider = merged.get("provider", "openai_compatible")
    if provider == "ollama":
        async for chunk in _chat_ollama_stream(merged, messages):
            yield chunk
        return
    async for chunk in _chat_openai_compatible_stream(merged, messages):
        yield chunk


async def _chat_openai_compatible_stream(settings: dict[str, Any], messages: list[dict[str, str]]):
    base_url = str(settings.get("baseUrl") or "").rstrip("/")
    api_key = str(settings.get("apiKey") or "")
    model = str(settings.get("model") or "")
    api_mode = str(settings.get("apiMode") or "chat_completions")
    if not base_url or not model:
        raise LLMError("请先配置 OpenAI-compatible base URL 和模型名称。")
    if "api.openai.com" in base_url and not api_key:
        raise LLMError("请先配置 API key。")

    headers = _openai_compatible_headers(settings, api_key)
    extra_body = _parse_json_object(settings.get("extraBody"), "额外请求体 JSON")
    endpoint = _openai_compatible_endpoint(base_url, settings, api_mode)
    if api_mode == "responses":
        payload = {"model": model, "input": _responses_input(messages), "temperature": 0.2, "stream": True, **extra_body}
    else:
        payload = {"model": model, "messages": messages, "temperature": 0.2, "stream": True, **extra_body}
    async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
        try:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise LLMError(f"模型请求失败：{response.status_code} {_safe_error_preview(body)}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if api_mode == "responses":
                        if event.get("type") == "error":
                            raise LLMError(f"模型流式请求失败：{_safe_error_preview(str(event))}")
                        if event.get("type") == "response.output_text.delta":
                            delta = str(event.get("delta") or "")
                            if delta:
                                yield delta
                        continue
                    choices = event.get("choices") or []
                    if choices:
                        piece = (choices[0].get("delta") or {}).get("content")
                        if piece:
                            yield piece
        except httpx.HTTPError as exc:
            raise LLMError(f"模型服务连接失败，请检查 Base URL、代理和网络：{exc}") from exc


async def _chat_ollama_stream(settings: dict[str, Any], messages: list[dict[str, str]]):
    base_url = str(settings.get("ollamaUrl") or "http://127.0.0.1:11434").rstrip("/")
    model = str(settings.get("ollamaModel") or "")
    if not model:
        raise LLMError("请先配置 Ollama 模型名称。")
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {"temperature": 0.2},
    }
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        try:
            async with client.stream("POST", f"{base_url}/api/chat", json=payload) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise LLMError(f"Ollama 请求失败：{response.status_code} {_safe_error_preview(body)}")
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    piece = (event.get("message") or {}).get("content")
                    if piece:
                        yield piece
                    if event.get("done"):
                        break
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama 服务连接失败，请确认 Ollama 已启动且地址正确：{exc}") from exc


async def _chat_openai_compatible(settings: dict[str, Any], messages: list[dict[str, str]]) -> tuple[str, str, str]:
    base_url = str(settings.get("baseUrl") or "").rstrip("/")
    api_key = str(settings.get("apiKey") or "")
    model = str(settings.get("model") or "")
    api_mode = str(settings.get("apiMode") or "chat_completions")
    if not base_url or not model:
        raise LLMError("请先配置 OpenAI-compatible base URL 和模型名称。")
    if "api.openai.com" in base_url and not api_key:
        raise LLMError("请先配置 API key。")

    headers = _openai_compatible_headers(settings, api_key)
    extra_body = _parse_json_object(settings.get("extraBody"), "额外请求体 JSON")
    endpoint = _openai_compatible_endpoint(base_url, settings, api_mode)
    if api_mode == "responses":
        payload = {"model": model, "input": _responses_input(messages), "temperature": 0.2, **extra_body}
    else:
        payload = {"model": model, "messages": messages, "temperature": 0.2, **extra_body}
    async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
        try:
            response = await client.post(endpoint, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"模型服务连接失败，请检查 Base URL、代理和网络：{exc}") from exc
    if response.status_code >= 400:
        raise LLMError(f"模型请求失败：{response.status_code} {_safe_error_preview(response.text)}")
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        preview = _safe_error_preview(response.text, 200).strip() or "空响应"
        hint = "如果这是 OpenAI-compatible 服务，Base URL 通常需要以 /v1 结尾；不要填写本系统前端地址或模型服务网页地址。"
        raise LLMError(f"模型响应不是 JSON，可能是 Base URL、代理或模型服务配置不正确。{hint} 响应预览：{preview}") from exc
    try:
        if api_mode == "responses":
            return _extract_responses_text(data), "openai_compatible", model
        return data["choices"][0]["message"]["content"], "openai_compatible", model
    except Exception as exc:
        raise LLMError("模型响应格式无法解析。") from exc


async def _list_openai_compatible_models(settings: dict[str, Any]) -> list[dict[str, Any]]:
    base_url = str(settings.get("baseUrl") or "").rstrip("/")
    api_key = str(settings.get("apiKey") or "")
    if not base_url:
        raise LLMError("请先配置 OpenAI-compatible Base URL。")
    if "api.openai.com" in base_url and not api_key:
        raise LLMError("请先配置 API key。")
    headers = _openai_compatible_headers(settings, api_key)
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        try:
            response = await client.get(_join_url(base_url, "models"), headers=headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"模型列表拉取失败，请检查 Base URL、API key 和网络：{exc}") from exc
    if response.status_code >= 400:
        raise LLMError(f"模型列表请求失败：{response.status_code} {_safe_error_preview(response.text)}")
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        preview = _safe_error_preview(response.text, 200).strip() or "空响应"
        raise LLMError(f"模型列表响应不是 JSON。响应预览：{preview}") from exc
    return _normalize_openai_models(data)


def _openai_compatible_headers(settings: dict[str, Any], api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    extra_headers = _parse_json_object(settings.get("extraHeaders"), "额外 Headers JSON")
    headers.update({str(key): str(value) for key, value in extra_headers.items()})
    if api_key:
        header_name = str(settings.get("authHeaderName") or "Authorization").strip() or "Authorization"
        prefix_value = settings.get("authHeaderPrefix")
        header_prefix = "Bearer" if prefix_value is None else str(prefix_value).strip()
        headers[header_name] = f"{header_prefix} {api_key}".strip() if header_prefix else api_key
    return headers


def _openai_compatible_endpoint(base_url: str, settings: dict[str, Any], api_mode: str) -> str:
    custom_path = str(settings.get("apiPath") or "").strip()
    if custom_path:
        return _join_url(base_url, custom_path)
    if re.search(r"/(chat/completions|responses)$", base_url):
        return base_url
    return _join_url(base_url, "responses" if api_mode == "responses" else "chat/completions")


def _join_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _parse_json_object(value: Any, label: str) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        raise LLMError(f"{label} 必须是 JSON 对象。")
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise LLMError(f"{label} 格式不正确：{exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise LLMError(f"{label} 必须是 JSON 对象。")
    return parsed


def _responses_input(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    return [{"role": message["role"], "content": message["content"]} for message in messages]


def _extract_responses_text(data: dict[str, Any]) -> str:
    if isinstance(data.get("output_text"), str):
        return data["output_text"]
    output = data.get("output")
    if isinstance(output, list):
        parts: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    parts.append(block["text"])
        if parts:
            return "\n".join(parts)
    raise KeyError("output_text")


async def _chat_ollama(settings: dict[str, Any], messages: list[dict[str, str]]) -> tuple[str, str, str]:
    base_url = str(settings.get("ollamaUrl") or "http://127.0.0.1:11434").rstrip("/")
    model = str(settings.get("ollamaModel") or "")
    if not model:
        raise LLMError("请先配置 Ollama 模型名称。")
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.2},
    }
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        try:
            response = await client.post(f"{base_url}/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama 服务连接失败，请确认 Ollama 已启动且地址正确：{exc}") from exc
    if response.status_code >= 400:
        raise LLMError(f"Ollama 请求失败：{response.status_code} {_safe_error_preview(response.text)}")
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        preview = _safe_error_preview(response.text, 200).strip() or "空响应"
        raise LLMError(f"Ollama 响应不是 JSON，请确认 Ollama 服务地址和模型是否可用。响应预览：{preview}") from exc
    try:
        return data["message"]["content"], "ollama", model
    except Exception as exc:
        raise LLMError("Ollama 响应格式无法解析。") from exc


async def _list_ollama_models(settings: dict[str, Any]) -> list[dict[str, Any]]:
    base_url = str(settings.get("ollamaUrl") or "http://127.0.0.1:11434").rstrip("/")
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        try:
            response = await client.get(f"{base_url}/api/tags")
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama 模型列表拉取失败，请确认 Ollama 已启动且地址正确：{exc}") from exc
    if response.status_code >= 400:
        raise LLMError(f"Ollama 模型列表请求失败：{response.status_code} {_safe_error_preview(response.text)}")
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        preview = _safe_error_preview(response.text, 200).strip() or "空响应"
        raise LLMError(f"Ollama 模型列表响应不是 JSON。响应预览：{preview}") from exc
    models = data.get("models")
    if not isinstance(models, list):
        raise LLMError("Ollama 模型列表响应格式无法解析。")
    normalized: list[dict[str, Any]] = []
    for item in models:
        if not isinstance(item, dict):
            continue
        model_id = item.get("name") or item.get("model")
        if isinstance(model_id, str) and model_id:
            normalized.append({"id": model_id, "ownedBy": "ollama", "created": item.get("modified_at")})
    return sorted(normalized, key=lambda item: str(item["id"]).lower())


def _normalize_openai_models(data: Any) -> list[dict[str, Any]]:
    raw_models = data.get("data") if isinstance(data, dict) else data
    if not isinstance(raw_models, list):
        raise LLMError("模型列表响应格式无法解析。")
    models: list[dict[str, Any]] = []
    for item in raw_models:
        if isinstance(item, str):
            models.append({"id": item, "ownedBy": None, "created": None})
            continue
        if not isinstance(item, dict):
            continue
        model_id = item.get("id") or item.get("name") or item.get("model")
        if isinstance(model_id, str) and model_id:
            models.append({"id": model_id, "ownedBy": item.get("owned_by") or item.get("ownedBy"), "created": item.get("created")})
    return sorted(models, key=lambda item: str(item["id"]).lower())
