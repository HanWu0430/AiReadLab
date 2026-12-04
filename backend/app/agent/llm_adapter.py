from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

from ..llm import (
    DEFAULT_LLM_SETTINGS,
    LLMError,
    _openai_compatible_endpoint,
    _openai_compatible_headers,
    _parse_json_object,
    _safe_error_preview,
)


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""


@dataclass
class LLMDeltaEvent:
    text: str


@dataclass
class LLMTurnResult:
    content: str = ""
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    provider: str = ""
    model: str = ""
    used_fallback: bool = False


_TOOL_CALL_TAG_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", flags=re.DOTALL)


def _is_tools_unsupported_error(status_code: int, body: str) -> bool:
    if status_code not in {400, 404, 422, 501}:
        return False
    lowered = (body or "").lower()
    keywords = (
        "tools",
        "tool_choice",
        "function calling",
        "does not support tools",
        "not support tool",
        "unknown field",
        "unrecognized request argument",
    )
    return any(keyword in lowered for keyword in keywords)


def _safe_parse_arguments(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        # Try stripping markdown code fences if a fallback model wrapped JSON
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
        try:
            parsed = json.loads(cleaned)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"_raw": text}


def _build_prompt_fallback_messages(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> list[dict[str, str]]:
    tool_lines = []
    for tool in tools:
        fn = tool.get("function") if tool.get("type") == "function" else tool
        if not isinstance(fn, dict):
            continue
        name = fn.get("name") or ""
        desc = fn.get("description") or ""
        params = json.dumps(fn.get("parameters") or {}, ensure_ascii=False)
        tool_lines.append(f"- `{name}`: {desc}\n  参数 JSON Schema: {params}")

    tool_instruction = (
        "\n\n## 工具调用协议（兼容模式）\n"
        "当你需要调用工具获取信息或执行操作时，请严格输出如下格式的标签（可输出多个，不要在标签外编造工具结果）：\n"
        '<tool_call>{"name": "工具名", "arguments": {"参数名": "参数值"}}</tool_call>\n'
        "当你已经拥有足够信息直接回答用户时，不要输出 `<tool_call>` 标签，直接给出最终 Markdown 回答。\n\n"
        "### 可用工具\n"
        + ("\n".join(tool_lines) if tool_lines else "无可用工具。")
    )

    flattened: list[dict[str, str]] = []
    injected = False
    for msg in messages:
        role = str(msg.get("role") or "user")
        if role == "system":
            content = str(msg.get("content") or "")
            if not injected and tools:
                content = f"{content}{tool_instruction}"
                injected = True
            flattened.append({"role": "system", "content": content})
        elif role == "assistant":
            parts = []
            if msg.get("content"):
                parts.append(str(msg["content"]))
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                call_obj = {
                    "name": fn.get("name"),
                    "arguments": _safe_parse_arguments(fn.get("arguments")),
                }
                parts.append(f"<tool_call>{json.dumps(call_obj, ensure_ascii=False)}</tool_call>")
            flattened.append({"role": "assistant", "content": "\n".join(parts) or ""})
        elif role == "tool":
            tool_name = msg.get("name") or "tool"
            flattened.append(
                {
                    "role": "user",
                    "content": f"[工具 `{tool_name}` 返回结果]\n{msg.get('content') or ''}",
                }
            )
        else:
            flattened.append({"role": "user", "content": str(msg.get("content") or "")})

    if not injected and tools:
        flattened.insert(0, {"role": "system", "content": tool_instruction.strip()})
    return flattened


def _build_plain_synthesis_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Flatten tool_calls and tool outputs into plain text messages for guaranteed text-only synthesis."""
    flattened: list[dict[str, str]] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        if role == "system":
            flattened.append({"role": "system", "content": str(msg.get("content") or "")})
        elif role == "assistant":
            parts = []
            if msg.get("content"):
                parts.append(str(msg["content"]))
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                parts.append(f"[已执行工具调用：{fn.get('name')}({_safe_parse_arguments(fn.get('arguments'))})]")
            if parts:
                flattened.append({"role": "assistant", "content": "\n".join(parts)})
        elif role == "tool":
            tool_name = msg.get("name") or "tool"
            flattened.append(
                {
                    "role": "user",
                    "content": f"[工具 `{tool_name}` 返回证据]\n{msg.get('content') or ''}",
                }
            )
        else:
            flattened.append({"role": "user", "content": str(msg.get("content") or "")})
    return flattened


def _parse_fallback_tool_calls(text: str) -> tuple[str, list[ToolCallRequest]]:
    calls: list[ToolCallRequest] = []
    for match in _TOOL_CALL_TAG_RE.finditer(text or ""):
        raw = match.group(1)
        data = _safe_parse_arguments(raw)
        name = str(data.get("name") or "").strip()
        args = data.get("arguments")
        if name:
            parsed_args = args if isinstance(args, dict) else _safe_parse_arguments(args)
            calls.append(
                ToolCallRequest(
                    id=f"fallback_{uuid.uuid4().hex[:10]}",
                    name=name,
                    arguments=parsed_args,
                    raw_arguments=json.dumps(parsed_args, ensure_ascii=False),
                )
            )
    cleaned_text = _TOOL_CALL_TAG_RE.sub("", text or "").strip()
    return cleaned_text, calls


def _to_responses_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        if role == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": str(msg.get("tool_call_id") or ""),
                    "output": str(msg.get("content") or ""),
                }
            )
            continue
        if role == "assistant" and msg.get("tool_calls"):
            if msg.get("content"):
                items.append({"role": "assistant", "content": str(msg["content"])})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                items.append(
                    {
                        "type": "function_call",
                        "call_id": str(tc.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                        "name": str(fn.get("name") or ""),
                        "arguments": str(fn.get("arguments") or "{}"),
                    }
                )
            continue
        items.append({"role": role, "content": str(msg.get("content") or "")})
    return items


def _to_responses_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for tool in tools:
        fn = tool.get("function") if tool.get("type") == "function" else tool
        if not isinstance(fn, dict):
            continue
        converted.append(
            {
                "type": "function",
                "name": fn.get("name"),
                "description": fn.get("description") or "",
                "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
            }
        )
    return converted


def _to_ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        if role == "assistant" and msg.get("tool_calls"):
            ollama_calls = []
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                ollama_calls.append(
                    {
                        "function": {
                            "name": str(fn.get("name") or ""),
                            "arguments": _safe_parse_arguments(fn.get("arguments")),
                        }
                    }
                )
            converted.append(
                {
                    "role": "assistant",
                    "content": str(msg.get("content") or ""),
                    "tool_calls": ollama_calls,
                }
            )
            continue
        if role == "tool":
            converted.append(
                {
                    "role": "tool",
                    "content": str(msg.get("content") or ""),
                }
            )
            continue
        converted.append({"role": role, "content": str(msg.get("content") or "")})
    return converted


class _ToolsUnsupportedSignal(RuntimeError):
    pass


async def stream_llm_turn(
    settings: dict[str, Any],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    tool_mode: str = "auto",
    force_text: bool = False,
) -> AsyncIterator[LLMDeltaEvent | LLMTurnResult]:
    """Stream one model step, yielding text deltas and ending with LLMTurnResult."""
    merged = {**DEFAULT_LLM_SETTINGS, **(settings or {})}
    provider = str(merged.get("provider") or "openai_compatible")
    active_tools = list(tools or [])
    effective_mode = tool_mode if tool_mode in {"auto", "native", "prompt"} else "auto"

    if force_text:
        if provider == "ollama" or effective_mode == "prompt" or not active_tools:
            async for event in _stream_plain_synthesis(merged, provider, messages):
                yield event
            return
        emitted_any_delta = False
        got_non_empty_result = False
        try:
            async for event in _stream_openai_native(merged, messages, active_tools, force_text=True):
                if isinstance(event, LLMDeltaEvent) and event.text:
                    emitted_any_delta = True
                    yield event
                elif isinstance(event, LLMTurnResult):
                    if (event.content or "").strip() or emitted_any_delta:
                        got_non_empty_result = True
                        yield LLMTurnResult(
                            content=_TOOL_CALL_TAG_RE.sub("", event.content or "").strip(),
                            tool_calls=[],
                            provider=event.provider,
                            model=event.model,
                            used_fallback=event.used_fallback,
                        )
        except _ToolsUnsupportedSignal:
            got_non_empty_result = False
        if not got_non_empty_result and not emitted_any_delta:
            async for event in _stream_plain_synthesis(merged, provider, messages):
                yield event
        return

    if effective_mode == "prompt" and active_tools:
        async for event in _stream_prompt_fallback(merged, provider, messages, active_tools):
            yield event
        return

    try:
        if provider == "ollama":
            async for event in _stream_ollama_native(merged, messages, active_tools):
                yield event
        else:
            async for event in _stream_openai_native(merged, messages, active_tools):
                yield event
    except _ToolsUnsupportedSignal:
        if effective_mode == "native":
            raise LLMError("当前模型或服务不支持原生 Tool Calling，可在设置中将工具模式切换为 auto 或 prompt。")
        async for event in _stream_prompt_fallback(merged, provider, messages, active_tools):
            yield event


async def _stream_plain_synthesis(
    settings: dict[str, Any],
    provider: str,
    messages: list[dict[str, Any]],
) -> AsyncIterator[LLMDeltaEvent | LLMTurnResult]:
    plain_messages = _build_plain_synthesis_messages(messages)
    buffer = ""
    emitted_len = 0
    saw_tool_tag = False
    provider_label = provider
    model_name = str(settings.get("ollamaModel") if provider == "ollama" else settings.get("model") or "")

    stream = (
        _stream_ollama_native(settings, plain_messages, [])
        if provider == "ollama"
        else _stream_openai_native(settings, plain_messages, [])
    )
    async for event in stream:
        if isinstance(event, LLMDeltaEvent):
            buffer += event.text
            if "<tool_call>" in buffer or "<tool_" in buffer[-12:]:
                saw_tool_tag = True
            if not saw_tool_tag:
                safe_end = max(emitted_len, len(buffer) - 11)
                if safe_end > emitted_len:
                    chunk = buffer[emitted_len:safe_end]
                    emitted_len = safe_end
                    yield LLMDeltaEvent(text=chunk)
        elif isinstance(event, LLMTurnResult):
            provider_label = event.provider or provider_label
            model_name = event.model or model_name

    cleaned = _TOOL_CALL_TAG_RE.sub("", buffer).strip()
    if not saw_tool_tag and len(buffer) > emitted_len:
        yield LLMDeltaEvent(text=buffer[emitted_len:])
    elif saw_tool_tag and len(cleaned) > emitted_len:
        yield LLMDeltaEvent(text=cleaned[emitted_len:])
    yield LLMTurnResult(
        content=cleaned,
        tool_calls=[],
        provider=provider_label,
        model=model_name,
        used_fallback=True,
    )


async def _stream_prompt_fallback(
    settings: dict[str, Any],
    provider: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> AsyncIterator[LLMDeltaEvent | LLMTurnResult]:
    fallback_messages = _build_prompt_fallback_messages(messages, tools)
    buffer = ""
    emitted_len = 0
    saw_tool_tag = False
    provider_label = provider
    model_name = str(settings.get("ollamaModel") if provider == "ollama" else settings.get("model") or "")

    stream = (
        _stream_ollama_native(settings, fallback_messages, [])
        if provider == "ollama"
        else _stream_openai_native(settings, fallback_messages, [])
    )
    async for event in stream:
        if isinstance(event, LLMDeltaEvent):
            buffer += event.text
            if "<tool_call>" in buffer or "<tool_" in buffer[-12:]:
                saw_tool_tag = True
            if not saw_tool_tag:
                # Hold back up to 11 trailing chars in case a <tool_call> tag is starting
                safe_end = max(emitted_len, len(buffer) - 11)
                if safe_end > emitted_len:
                    chunk = buffer[emitted_len:safe_end]
                    emitted_len = safe_end
                    yield LLMDeltaEvent(text=chunk)
        elif isinstance(event, LLMTurnResult):
            provider_label = event.provider or provider_label
            model_name = event.model or model_name

    cleaned, calls = _parse_fallback_tool_calls(buffer)
    if not calls and len(buffer) > emitted_len:
        yield LLMDeltaEvent(text=buffer[emitted_len:])
    yield LLMTurnResult(
        content=cleaned if calls else buffer,
        tool_calls=calls,
        provider=provider_label,
        model=model_name,
        used_fallback=True,
    )


async def _stream_openai_native(
    settings: dict[str, Any],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    force_text: bool = False,
) -> AsyncIterator[LLMDeltaEvent | LLMTurnResult]:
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
        payload: dict[str, Any] = {
            "model": model,
            "input": _to_responses_input(messages),
            "temperature": 0.2,
            "stream": True,
            **extra_body,
        }
        if tools:
            payload["tools"] = _to_responses_tools(tools)
            payload["tool_choice"] = "none" if force_text else "auto"
    else:
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "stream": True,
            **extra_body,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "none" if force_text else "auto"

    content_parts: list[str] = []
    # For chat_completions: index -> {id, name, arguments}
    cc_tool_accum: dict[int, dict[str, str]] = {}
    # For responses API: item_id/output_index -> {id, name, arguments}
    resp_tool_accum: dict[str, dict[str, str]] = {}

    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        try:
            async with client.stream("POST", endpoint, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    if tools and (_is_tools_unsupported_error(response.status_code, body) or (force_text and response.status_code in {400, 422, 501})):
                        raise _ToolsUnsupportedSignal(body)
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
                        event_type = str(event.get("type") or "")
                        if event_type == "error":
                            raise LLMError(f"模型流式请求失败：{_safe_error_preview(str(event))}")
                        if event_type == "response.output_text.delta":
                            delta = str(event.get("delta") or "")
                            if delta:
                                content_parts.append(delta)
                                yield LLMDeltaEvent(text=delta)
                        elif event_type == "response.output_item.added":
                            item = event.get("item") or {}
                            if item.get("type") == "function_call":
                                item_key = str(item.get("id") or event.get("output_index") or len(resp_tool_accum))
                                resp_tool_accum[item_key] = {
                                    "id": str(item.get("call_id") or item.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                                    "name": str(item.get("name") or ""),
                                    "arguments": str(item.get("arguments") or ""),
                                }
                        elif event_type == "response.function_call_arguments.delta":
                            item_key = str(event.get("item_id") or event.get("output_index") or "0")
                            entry = resp_tool_accum.setdefault(
                                item_key,
                                {"id": f"call_{uuid.uuid4().hex[:10]}", "name": "", "arguments": ""},
                            )
                            entry["arguments"] += str(event.get("delta") or "")
                        elif event_type == "response.output_item.done":
                            item = event.get("item") or {}
                            if item.get("type") == "function_call":
                                item_key = str(item.get("id") or event.get("output_index") or len(resp_tool_accum))
                                resp_tool_accum[item_key] = {
                                    "id": str(item.get("call_id") or item.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                                    "name": str(item.get("name") or ""),
                                    "arguments": str(item.get("arguments") or ""),
                                }
                        continue

                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    delta_obj = choices[0].get("delta") or {}
                    piece = delta_obj.get("content")
                    if piece:
                        content_parts.append(piece)
                        yield LLMDeltaEvent(text=piece)
                    for tc_delta in delta_obj.get("tool_calls") or []:
                        idx = int(tc_delta.get("index", 0))
                        entry = cc_tool_accum.setdefault(
                            idx,
                            {"id": "", "name": "", "arguments": ""},
                        )
                        if tc_delta.get("id"):
                            entry["id"] = str(tc_delta["id"])
                        fn = tc_delta.get("function") or {}
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["arguments"] += str(fn["arguments"])
        except httpx.HTTPError as exc:
            raise LLMError(f"模型服务连接失败，请检查 Base URL、代理和网络：{exc}") from exc

    tool_calls: list[ToolCallRequest] = []
    if api_mode == "responses":
        for entry in resp_tool_accum.values():
            if entry.get("name"):
                tool_calls.append(
                    ToolCallRequest(
                        id=entry.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                        name=entry["name"],
                        arguments=_safe_parse_arguments(entry.get("arguments")),
                        raw_arguments=entry.get("arguments") or "{}",
                    )
                )
    else:
        for idx in sorted(cc_tool_accum.keys()):
            entry = cc_tool_accum[idx]
            if entry.get("name"):
                tool_calls.append(
                    ToolCallRequest(
                        id=entry.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                        name=entry["name"],
                        arguments=_safe_parse_arguments(entry.get("arguments")),
                        raw_arguments=entry.get("arguments") or "{}",
                    )
                )

    yield LLMTurnResult(
        content="".join(content_parts),
        tool_calls=tool_calls,
        provider="openai_compatible",
        model=model,
        used_fallback=False,
    )


async def _stream_ollama_native(
    settings: dict[str, Any],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> AsyncIterator[LLMDeltaEvent | LLMTurnResult]:
    base_url = str(settings.get("ollamaUrl") or "http://127.0.0.1:11434").rstrip("/")
    model = str(settings.get("ollamaModel") or "")
    if not model:
        raise LLMError("请先配置 Ollama 模型名称。")
    payload: dict[str, Any] = {
        "model": model,
        "messages": _to_ollama_messages(messages),
        "stream": True,
        "options": {"temperature": 0.2},
    }
    if tools:
        payload["tools"] = tools

    content_parts: list[str] = []
    tool_calls: list[ToolCallRequest] = []

    async with httpx.AsyncClient(timeout=150, trust_env=False) as client:
        try:
            async with client.stream("POST", f"{base_url}/api/chat", json=payload) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    if tools and _is_tools_unsupported_error(response.status_code, body):
                        raise _ToolsUnsupportedSignal(body)
                    raise LLMError(f"Ollama 请求失败：{response.status_code} {_safe_error_preview(body)}")

                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    msg = event.get("message") or {}
                    piece = msg.get("content")
                    if piece:
                        content_parts.append(piece)
                        yield LLMDeltaEvent(text=piece)
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        name = str(fn.get("name") or "").strip()
                        if name:
                            args = _safe_parse_arguments(fn.get("arguments"))
                            tool_calls.append(
                                ToolCallRequest(
                                    id=str(tc.get("id") or f"ollama_{uuid.uuid4().hex[:10]}"),
                                    name=name,
                                    arguments=args,
                                    raw_arguments=json.dumps(args, ensure_ascii=False),
                                )
                            )
                    if event.get("done"):
                        break
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama 服务连接失败，请确认 Ollama 已启动且地址正确：{exc}") from exc

    yield LLMTurnResult(
        content="".join(content_parts),
        tool_calls=tool_calls,
        provider="ollama",
        model=model,
        used_fallback=False,
    )
