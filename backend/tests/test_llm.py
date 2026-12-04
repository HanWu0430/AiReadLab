from __future__ import annotations


def test_safe_error_preview_masks_api_key_fragments():
    from backend.app.llm import _safe_error_preview

    text = "Incorrect API key provided: sk-demo1234567890****************tail."

    assert _safe_error_preview(text) == "Incorrect API key provided: sk-***."


def test_openai_compatible_endpoint_defaults_and_custom_path():
    from backend.app.llm import _openai_compatible_endpoint

    assert _openai_compatible_endpoint("https://api.example.com/v1", {}, "chat_completions") == "https://api.example.com/v1/chat/completions"
    assert _openai_compatible_endpoint("https://api.example.com/v1", {}, "responses") == "https://api.example.com/v1/responses"
    assert (
        _openai_compatible_endpoint("https://relay.example.com/openai", {"apiPath": "/v1/chat/completions"}, "chat_completions")
        == "https://relay.example.com/openai/v1/chat/completions"
    )
    assert (
        _openai_compatible_endpoint("https://relay.example.com/v1/chat/completions", {}, "chat_completions")
        == "https://relay.example.com/v1/chat/completions"
    )


def test_openai_compatible_headers_support_relay_options():
    from backend.app.llm import _openai_compatible_headers

    headers = _openai_compatible_headers(
        {
            "authHeaderName": "X-API-Key",
            "authHeaderPrefix": "",
            "extraHeaders": '{"HTTP-Referer":"http://127.0.0.1","X-Title":"Thesis Agent"}',
        },
        "secret-key",
    )

    assert headers["Content-Type"] == "application/json"
    assert headers["X-API-Key"] == "secret-key"
    assert headers["HTTP-Referer"] == "http://127.0.0.1"
    assert headers["X-Title"] == "Thesis Agent"


def test_responses_text_extraction():
    from backend.app.llm import _extract_responses_text

    assert _extract_responses_text({"output_text": "ok"}) == "ok"
    assert (
        _extract_responses_text(
            {
                "output": [
                    {"content": [{"type": "output_text", "text": "hello"}, {"type": "output_text", "text": "world"}]},
                ]
            }
        )
        == "hello\nworld"
    )


def test_normalize_openai_models_supports_common_shapes():
    from backend.app.llm import _normalize_openai_models

    assert _normalize_openai_models({"data": [{"id": "deepseek-chat", "owned_by": "deepseek"}, {"id": "qwen-plus"}]}) == [
        {"id": "deepseek-chat", "ownedBy": "deepseek", "created": None},
        {"id": "qwen-plus", "ownedBy": None, "created": None},
    ]
    assert _normalize_openai_models(["glm-4-flash", {"name": "moonshot-v1-8k"}]) == [
        {"id": "glm-4-flash", "ownedBy": None, "created": None},
        {"id": "moonshot-v1-8k", "ownedBy": None, "created": None},
    ]
