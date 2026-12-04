from __future__ import annotations

from fastapi.testclient import TestClient


def test_translate_selection_stream_emits_deltas_and_done(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    async def fake_chat_stream(settings, messages):
        assert messages[1]["content"].startswith("Translate the following passage into 中文")
        yield "译文一"
        yield "译文二"

    monkeypatch.setattr(main_module, "chat_stream", fake_chat_stream)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/papers/1/translate-selection/stream",
            json={"text": "Hello world"},
        )

    assert response.status_code == 200
    body = response.text
    assert '"delta": "\u8bd1\u6587\u4e00"' in body or "译文一" in body
    assert "译文二" in body
    assert '"done": true' in body
    assert '"provider": "openai_compatible"' in body


def test_translate_selection_stream_returns_error_event(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.llm import LLMError

    async def fake_chat_stream(settings, messages):
        yield "部分内容"
        raise LLMError("模型服务连接失败")

    monkeypatch.setattr(main_module, "chat_stream", fake_chat_stream)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/papers/1/translate-selection/stream",
            json={"text": "Hello world"},
        )

    assert response.status_code == 200
    body = response.text
    assert "部分内容" in body
    assert "模型服务连接失败" in body


def test_llm_connection_test_uses_current_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: dict[str, object] = {}

    async def fake_chat(settings, messages):
        captured["settings"] = settings
        captured["messages"] = messages
        return "连接正常", "openai_compatible", "demo-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/llm/test",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://example.test/v1",
                "apiKey": "sk-test",
                "model": "demo-model",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["provider"] == "openai_compatible"
    assert body["model"] == "demo-model"
    assert body["sample"] == "连接正常"
    assert captured["settings"]["apiKey"] == "sk-test"
    assert captured["messages"][1]["content"] == "请回复：连接正常"


def test_llm_connection_test_reuses_saved_api_key_when_blank(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: dict[str, object] = {}

    async def fake_chat(settings, messages):
        captured["settings"] = settings
        return "连接正常", "openai_compatible", settings["model"]

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://saved.test/v1",
                "apiKey": "sk-saved",
                "model": "saved-model",
            },
        )
        assert saved.status_code == 200

        response = client.post(
            "/settings/llm/test",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://new.test/v1",
                "model": "new-model",
            },
        )

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert captured["settings"]["baseUrl"] == "http://new.test/v1"
    assert captured["settings"]["model"] == "new-model"
    assert captured["settings"]["apiKey"] == "sk-saved"


def test_embedding_settings_are_saved_without_exposing_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://relay.test/v1",
                "embeddingApiKey": "embed-secret",
                "embeddingModel": "bge-m3",
                "embeddingDimension": 1024,
                "embeddingPath": "/v1/embeddings",
                "embeddingBatchSize": 16,
            },
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["embeddingProvider"] == "openai_compatible"
        assert body["embeddingBaseUrl"] == "http://relay.test/v1"
        assert body["embeddingModel"] == "bge-m3"
        assert body["embeddingDimension"] == 1024
        assert body["embeddingBatchSize"] == 16
        assert body["embeddingApiKeySet"] is True
        assert "embeddingApiKey" not in body

        preserved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://relay.test/v1",
                "embeddingApiKey": "",
                "embeddingModel": "bge-m3",
            },
        )
        assert preserved.status_code == 200
        assert preserved.json()["embeddingApiKeySet"] is True


def test_embedding_settings_can_be_saved_without_llm_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        base = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "apiKey": "sk-saved",
                "model": "chat-model",
            },
        )
        assert base.status_code == 200

        saved = client.post(
            "/settings/llm",
            json={
                "embeddingProvider": "local",
                "embeddingModel": "local-hash",
                "embeddingDimension": 64,
                "embeddingBatchSize": 64,
            },
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["provider"] == "openai_compatible"
        assert body["baseUrl"] == "http://llm.test/v1"
        assert body["model"] == "chat-model"
        assert body["apiKeySet"] is True
        assert body["embeddingProvider"] == "local"
        assert body["embeddingModel"] == "local-hash"
        assert body["embeddingDimension"] == 64
        assert body["embeddingBatchSize"] == 64


def test_embedding_connection_test_uses_current_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: dict[str, object] = {}

    async def fake_request_embedding_vectors(settings, inputs):
        captured["settings"] = settings
        captured["inputs"] = inputs
        return [[0.1, 0.2, 0.3]]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_request_embedding_vectors)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/embedding/test",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://relay.test/v1",
                "embeddingApiKey": "embed-test",
                "embeddingModel": "bge-m3",
                "embeddingDimension": 1024,
                "embeddingPath": "/embeddings",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["provider"] == "openai_compatible"
    assert body["model"] == "bge-m3"
    assert body["dimension"] == 3
    assert body["configuredDimension"] == 1024
    assert body["dimensionMatched"] is False
    assert "建议改为 3" in body["message"]
    assert captured["settings"]["embeddingApiKey"] == "embed-test"
    assert captured["settings"]["embeddingBaseUrl"] == "http://relay.test/v1"
    assert captured["inputs"] == ["连接测试"]


def test_embedding_connection_test_rejects_unconfigured_openai_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/embedding/test",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "",
                "embeddingModel": "text-embedding-3-small",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "Base URL 或 API Key" in body["message"]


def test_expanded_ui_font_scales_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        for scale in ("xsmall", "medium", "xxlarge"):
            saved = client.post("/settings/llm", json={"uiFontScale": scale})
            assert saved.status_code == 200
            assert saved.json()["uiFontScale"] == scale
            assert client.get("/settings").json()["uiFontScale"] == scale


def test_embedding_connection_test_reuses_saved_api_key_when_blank(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: dict[str, object] = {}

    async def fake_request_embedding_vectors(settings, inputs):
        captured["settings"] = settings
        return [[1, 2, 3, 4]]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_request_embedding_vectors)

    with TestClient(main_module.app) as client:
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://saved.test/v1",
                "embeddingApiKey": "embed-saved",
                "embeddingModel": "saved-embedding",
            },
        )
        assert saved.status_code == 200

        response = client.post(
            "/settings/embedding/test",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://new.test/v1",
                "embeddingApiKey": "",
                "embeddingModel": "new-embedding",
            },
        )

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert captured["settings"]["embeddingBaseUrl"] == "http://new.test/v1"
    assert captured["settings"]["embeddingModel"] == "new-embedding"
    assert captured["settings"]["embeddingApiKey"] == "embed-saved"


def test_embedding_connection_test_returns_readable_error_without_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    async def fake_request_embedding_vectors(settings, inputs):
        raise RuntimeError("request failed for sk-123456789secretTOKEN")

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_request_embedding_vectors)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/embedding/test",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://relay.test/v1",
                "embeddingApiKey": "sk-123456789secretTOKEN",
                "embeddingModel": "bge-m3",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["provider"] == "openai_compatible"
    assert body["model"] == "bge-m3"
    assert "sk-***" in body["message"]
    assert "sk-123456789secretTOKEN" not in body["message"]


def test_llm_connection_test_returns_readable_error(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.llm import LLMError

    async def fake_chat(settings, messages):
        raise LLMError("模型服务连接失败")

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/llm/test",
            json={
                "provider": "ollama",
                "ollamaUrl": "http://127.0.0.1:11434",
                "ollamaModel": "llama3.1",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["provider"] == "ollama"
    assert body["model"] == "llama3.1"
    assert body["message"] == "模型服务连接失败"


def test_llm_connection_test_ignores_invalid_proxy_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("NO_PROXY", "::1")

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/llm/test",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://127.0.0.1:9/v1",
                "apiKey": "sk-test",
                "model": "demo-model",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "模型服务连接失败" in body["message"]
    assert "Invalid port" not in body["message"]


def test_llm_model_list_endpoint_returns_models(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: dict[str, object] = {}

    async def fake_list_models(settings):
        captured["settings"] = settings
        return [{"id": "qwen-plus", "ownedBy": "dashscope", "created": None}]

    monkeypatch.setattr(main_module, "list_models", fake_list_models)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/llm/models",
            json={
                "provider": "openai_compatible",
                "baseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "apiKey": "sk-demo",
                "model": "qwen-plus",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["models"][0]["id"] == "qwen-plus"
    assert captured["settings"]["apiKey"] == "sk-demo"


def test_llm_model_list_endpoint_returns_readable_error(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.llm import LLMError

    async def fake_list_models(settings):
        raise LLMError("模型列表请求失败")

    monkeypatch.setattr(main_module, "list_models", fake_list_models)

    with TestClient(main_module.app) as client:
        response = client.post(
            "/settings/llm/models",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://relay.test/v1",
                "model": "demo",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["models"] == []
    assert body["message"] == "模型列表请求失败"
