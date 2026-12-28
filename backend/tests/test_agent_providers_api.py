from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def test_provider_lazy_migration_crud_secrets_health_and_export_import(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import providers as providers_module

    async def fake_chat(settings, messages, temperature=0.2):
        if settings.get("model") == "broken-model":
            raise providers_module.LLMError("upstream 503 unavailable")
        return ("连接正常", str(settings.get("provider") or "openai_compatible"), str(settings.get("model") or "ok"))

    async def fake_list_models(settings):
        return [
            {"id": "deepseek-chat", "label": "deepseek-chat"},
            {"id": "deepseek-reasoner", "label": "deepseek-reasoner"},
        ]

    monkeypatch.setattr(providers_module, "chat", fake_chat)
    monkeypatch.setattr(providers_module, "list_models", fake_list_models)

    with TestClient(main_module.app) as client:
        # 1. Configure legacy LLM settings first, then verify lazy migration into provider pool
        res = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "https://api.legacy.example/v1",
                "apiKey": "sk-legacy-secret-123",
                "model": "legacy-fast",
            },
        )
        assert res.status_code == 200

        listed = client.get("/agent/providers")
        assert listed.status_code == 200
        body = listed.json()
        assert body["total"] == 1
        default_provider = body["items"][0]
        assert default_provider["baseUrl"] == "https://api.legacy.example/v1"
        assert default_provider["defaultModel"] == "legacy-fast"
        assert default_provider["apiKeySet"] is True
        assert "apiKey" not in default_provider
        assert "sk-legacy-secret-123" not in json.dumps(body)

        # Cannot delete the sole remaining provider
        del_sole = client.delete(f"/agent/providers/{default_provider['id']}")
        assert del_sole.status_code == 400

        # 2. Add a second provider with its own independent secret key
        created = client.post(
            "/agent/providers",
            json={
                "name": "DeepSeek 官方",
                "preset": "deepseek",
                "protocol": "openai_compatible",
                "baseUrl": "https://api.deepseek.com/v1",
                "apiKey": "sk-deepseek-secret-456",
                "defaultModel": "deepseek-chat",
                "models": ["deepseek-chat", "deepseek-reasoner"],
            },
        )
        assert created.status_code == 200
        ds = created.json()
        assert ds["name"] == "DeepSeek 官方"
        assert ds["apiKeySet"] is True
        assert "sk-deepseek-secret-456" not in json.dumps(ds)

        # 3. Fetch online models
        fetched = client.post(f"/agent/providers/{ds['id']}/models")
        assert fetched.status_code == 200
        assert fetched.json()["ok"] is True
        assert [m["id"] for m in fetched.json()["models"]] == ["deepseek-chat", "deepseek-reasoner"]

        # 4. Single health test & concurrent test-all record latency and status
        single_test = client.post(f"/agent/providers/{ds['id']}/test")
        assert single_test.status_code == 200
        assert single_test.json()["ok"] is True
        assert single_test.json()["elapsedMs"] is not None

        # Make default provider fail on test-all to verify mixed status recording
        upd = client.put(f"/agent/providers/{default_provider['id']}", json={"defaultModel": "broken-model"})
        assert upd.status_code == 200

        all_tests = client.post("/agent/providers/test-all")
        assert all_tests.status_code == 200
        results_by_id = {item["providerId"]: item for item in all_tests.json()["items"]}
        assert results_by_id[ds["id"]]["ok"] is True
        assert results_by_id[default_provider["id"]]["ok"] is False

        refreshed = {item["id"]: item for item in client.get("/agent/providers").json()["items"]}
        assert refreshed[ds["id"]]["lastStatus"] == "ok"
        assert refreshed[default_provider["id"]]["lastStatus"] == "error"

        # 4b. Configure Embedding and Reranker settings with secrets, then verify export/import
        emb_save = client.post(
            "/settings/llm",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://172.31.170.194:8083/v1",
                "embeddingApiKey": "sk-embedding-secret-789",
                "embeddingModel": "Qwen3-Embedding-0.6B",
                "embeddingDimension": 1024,
                "embeddingPath": "/embeddings",
                "embeddingBatchSize": 10,
                "rerankerEnabled": True,
                "rerankerBaseUrl": "http://172.31.170.194:8084/v1",
                "rerankerApiKey": "sk-reranker-secret-012",
                "rerankerModel": "Qwen3-Reranker-0.6B",
                "rerankerPath": "/rerank",
                "rerankerTopN": 8,
            },
        )
        assert emb_save.status_code == 200

        # 5. Export sanitized JSON (zero secrets) and re-import providers + retrieval cleanly
        exported = client.post("/agent/providers/export")
        assert exported.status_code == 200
        exp_data = exported.json()
        assert "sk-legacy-secret-123" not in json.dumps(exp_data)
        assert "sk-deepseek-secret-456" not in json.dumps(exp_data)
        assert "sk-embedding-secret-789" not in json.dumps(exp_data)
        assert "sk-reranker-secret-012" not in json.dumps(exp_data)
        assert len(exp_data["providers"]) == 2
        assert exp_data["embedding"]["embeddingModel"] == "Qwen3-Embedding-0.6B"
        assert exp_data["embedding"]["embeddingDimension"] == 1024
        assert exp_data["reranker"]["rerankerEnabled"] is True
        assert exp_data["reranker"]["rerankerModel"] == "Qwen3-Reranker-0.6B"

        imp_res = client.post(
            "/agent/providers/import",
            json={
                "providers": [
                    {
                        "name": "本地 Ollama",
                        "preset": "ollama",
                        "protocol": "ollama",
                        "baseUrl": "http://127.0.0.1:11434",
                        "defaultModel": "qwen2.5:14b",
                        "models": ["qwen2.5:14b"],
                        "enabled": True,
                    }
                ],
                "embedding": {
                    "embeddingProvider": "openai_compatible",
                    "embeddingBaseUrl": "http://172.31.170.194:8083/v1",
                    "embeddingModel": "Qwen3-Embedding-0.6B",
                    "embeddingDimension": 1024,
                    "embeddingApiKey": "sk-should-be-ignored",
                },
                "reranker": {
                    "rerankerEnabled": True,
                    "rerankerBaseUrl": "http://172.31.170.194:8084/v1",
                    "rerankerModel": "Qwen3-Reranker-0.6B",
                    "rerankerApiKey": "sk-should-also-be-ignored",
                },
                "defaultLanguage": "简体中文",
            },
        )
        assert imp_res.status_code == 200
        imp_body = imp_res.json()
        assert imp_body["imported"] == 1
        assert imp_body["retrievalImported"] is True
        settings_after = client.get("/settings").json()
        assert settings_after["embeddingModel"] == "Qwen3-Embedding-0.6B"
        assert settings_after["embeddingApiKeySet"] is True
        assert settings_after["rerankerModel"] == "Qwen3-Reranker-0.6B"
        assert settings_after["rerankerApiKeySet"] is True
        assert settings_after["defaultLanguage"] == "简体中文"

        # 6. Delete works when >1 providers exist
        del_res = client.delete(f"/agent/providers/{default_provider['id']}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True


def test_auto_routing_override_failover_and_translate_fast_slot(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult
    from backend.app.llm import LLMError

    observed_models: list[tuple[str, str]] = []
    fail_first_primary = {"enabled": False}

    async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto"):
        model = str(settings.get("model") or "")
        base_url = str(settings.get("baseUrl") or "")
        observed_models.append((base_url, model))
        if fail_first_primary["enabled"] and model == "reason-pro":
            raise LLMError("429 Too Many Requests")
        yield LLMDeltaEvent(text=f"由 {model} 回复。")
        yield LLMTurnResult(
            content=f"由 {model} 回复。",
            tool_calls=[],
            provider=str(settings.get("provider") or "openai_compatible"),
            model=model,
        )

    translate_models: list[str] = []

    async def fake_translate_chat(settings, messages, temperature=0.2):
        translate_models.append(str(settings.get("model") or ""))
        return ("注意力机制", "openai_compatible", str(settings.get("model") or ""))

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)
    monkeypatch.setattr(main_module, "chat", fake_translate_chat)

    with TestClient(main_module.app) as client:
        # Create fast/balanced provider and reasoning provider + fallback provider
        p_primary = client.post(
            "/agent/providers",
            json={
                "name": "主供应商",
                "protocol": "openai_compatible",
                "baseUrl": "https://primary.example/v1",
                "apiKey": "sk-primary",
                "defaultModel": "balanced-mid",
                "models": ["fast-mini", "balanced-mid", "reason-pro"],
            },
        ).json()
        p_backup = client.post(
            "/agent/providers",
            json={
                "name": "备用中转",
                "protocol": "openai_compatible",
                "baseUrl": "https://backup.example/v1",
                "apiKey": "sk-backup",
                "defaultModel": "backup-fallback",
                "models": ["backup-fallback"],
            },
        ).json()

        # Save tier routing + fallback chain
        routing_res = client.put(
            "/agent/routing",
            json={
                "autoRoutingEnabled": True,
                "slots": {
                    "fast": {"providerId": p_primary["id"], "model": "fast-mini"},
                    "balanced": {"providerId": p_primary["id"], "model": "balanced-mid"},
                    "reasoning": {"providerId": p_primary["id"], "model": "reason-pro"},
                },
                "fallbacks": [{"providerId": p_backup["id"], "model": "backup-fallback"}],
            },
        )
        assert routing_res.status_code == 200

        # Verify selectable models catalog exposes tiers & providers
        catalog = client.get("/agent/models").json()
        assert catalog["routing"]["autoRoutingEnabled"] is True
        slots = catalog["routing"]["slots"]
        assert slots["fast"]["model"] == "fast-mini"
        assert slots["balanced"]["model"] == "balanced-mid"
        assert slots["reasoning"]["model"] == "reason-pro"

        # Verify translate-selection uses fast slot
        tr = client.post("/papers/1/translate-selection", json={"text": "Attention mechanism", "targetLang": "zh-CN"})
        assert tr.status_code == 200
        assert translate_models == ["fast-mini"]

        # Create global agent session
        sess = client.post("/agent/sessions", json={"scopeType": "global"}).json()

        # Case A: Auto routes short translation/definition query to fast slot
        r_fast = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "翻译一下 transformer 术语什么意思", "modelSelection": "auto"},
        )
        assert r_fast.status_code == 200
        fast_events = _parse_sse(r_fast.text)
        fast_selected = [d for name, d in fast_events if name == "model_selected"]
        assert fast_selected and fast_selected[0]["model"] == "fast-mini"
        assert fast_selected[0]["tier"] == "fast"

        # Case B: Auto routes deep ablation/comparison question to reasoning slot
        r_reason = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "请深入推导该公式并对比消融实验的优缺点", "modelSelection": "auto"},
        )
        assert r_reason.status_code == 200
        reason_events = _parse_sse(r_reason.text)
        reason_selected = [d for name, d in reason_events if name == "model_selected"]
        assert reason_selected and reason_selected[0]["model"] == "reason-pro"
        assert reason_selected[0]["tier"] == "reasoning"

        # Case C: Explicit provider:id:model selection overrides auto routing
        r_explicit = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={
                "input": "请深入推导公式",
                "modelSelection": f"provider:{p_backup['id']}:backup-fallback",
            },
        )
        assert r_explicit.status_code == 200
        exp_events = _parse_sse(r_explicit.text)
        exp_selected = [d for name, d in exp_events if name == "model_selected"]
        assert exp_selected and exp_selected[0]["model"] == "backup-fallback"
        assert exp_selected[0]["providerId"] == p_backup["id"]

        # Case D: Automatic failover when primary raises LLMError before deltas
        fail_first_primary["enabled"] = True
        r_failover = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "深入对比消融实验并推导公式", "modelSelection": "auto"},
        )
        assert r_failover.status_code == 200
        fo_events = _parse_sse(r_failover.text)
        fo_selected = [d for name, d in fo_events if name == "model_selected"]
        assert len(fo_selected) >= 2
        assert fo_selected[0]["model"] == "reason-pro"
        assert fo_selected[0]["isFallback"] is False
        assert fo_selected[1]["model"] == "backup-fallback"
        assert fo_selected[1]["isFallback"] is True
        fo_done = [d for name, d in fo_events if name == "turn_done"]
        assert fo_done and fo_done[0]["status"] == "completed"
        assert fo_done[0]["model"] == "backup-fallback"


def test_explicit_translation_model_routing_export_and_provider_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import providers as providers_module

    used_translate_models: list[str] = []

    async def fake_chat(settings, messages, temperature=0.2):
        used_translate_models.append(str(settings.get("model") or ""))
        return ("译文结果", str(settings.get("provider") or "openai_compatible"), str(settings.get("model") or ""))

    async def fake_chat_stream(settings, messages):
        used_translate_models.append(str(settings.get("model") or ""))
        yield "流式译文"

    monkeypatch.setattr(main_module, "chat", fake_chat)
    monkeypatch.setattr(main_module, "chat_stream", fake_chat_stream)
    monkeypatch.setattr(providers_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        p_fast = client.post(
            "/agent/providers",
            json={
                "name": "Fast Provider",
                "protocol": "openai_compatible",
                "baseUrl": "https://fast.example/v1",
                "apiKey": "sk-fast",
                "defaultModel": "fast-chat",
                "models": ["fast-chat"],
            },
        ).json()
        p_tr = client.post(
            "/agent/providers",
            json={
                "name": "Translate Provider",
                "protocol": "openai_compatible",
                "baseUrl": "https://tr.example/v1",
                "apiKey": "sk-tr",
                "defaultModel": "qwen-mt-turbo",
                "models": ["qwen-mt-turbo", "qwen-mt-plus"],
            },
        ).json()

        saved_routing = client.put(
            "/agent/routing",
            json={
                "slots": {
                    "fast": {"providerId": p_fast["id"], "model": "fast-chat"},
                    "balanced": {"providerId": p_fast["id"], "model": "fast-chat"},
                    "reasoning": {"providerId": p_fast["id"], "model": "fast-chat"},
                },
                "translation": {"providerId": p_tr["id"], "model": "qwen-mt-plus"},
            },
        )
        assert saved_routing.status_code == 200
        assert saved_routing.json()["translation"] == {"providerId": p_tr["id"], "model": "qwen-mt-plus"}

        r1 = client.post("/papers/1/translate-selection", json={"text": "Attention is all you need"})
        assert r1.status_code == 200
        assert r1.json()["model"] == "qwen-mt-plus"

        r2 = client.post("/papers/1/translate-selection/stream", json={"text": "Attention is all you need"})
        assert r2.status_code == 200
        assert '"model": "qwen-mt-plus"' in r2.text
        assert used_translate_models == ["qwen-mt-plus", "qwen-mt-plus"]

        exported = client.post("/agent/providers/export").json()
        assert exported["routing"]["translation"] == {"providerId": p_tr["id"], "model": "qwen-mt-plus"}

        # Clearing translation slot falls back to fast slot
        cleared = client.put("/agent/routing", json={"translation": {"providerId": "", "model": ""}})
        assert cleared.status_code == 200
        assert cleared.json()["translation"] == {"providerId": "", "model": ""}
        r3 = client.post("/papers/1/translate-selection", json={"text": "Hello"})
        assert r3.status_code == 200
        assert r3.json()["model"] == "fast-chat"

        # Deleting provider referenced by translation clears dangling reference
        client.put("/agent/routing", json={"translation": {"providerId": p_tr["id"], "model": "qwen-mt-turbo"}})
        assert client.delete(f"/agent/providers/{p_tr['id']}").status_code == 200
        assert client.get("/agent/routing").json()["translation"] == {"providerId": "", "model": ""}
