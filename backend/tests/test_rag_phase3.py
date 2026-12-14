from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    event_name = "message"
    for block in raw.split("\n\n"):
        if not block.strip():
            continue
        data_lines: list[str] = []
        event_name = "message"
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            try:
                events.append((event_name, json.loads("\n".join(data_lines))))
            except json.JSONDecodeError:
                pass
    return events


def test_reranker_settings_secret_isolation_and_test_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect
    from backend.app.secrets import load_settings_with_secrets

    captured_calls: list[dict] = []

    async def fake_rerank(settings, query, documents, *, top_n=None):
        captured_calls.append(
            {
                "baseUrl": settings.get("rerankerBaseUrl"),
                "model": settings.get("rerankerModel"),
                "resolvedKey": main_module._resolve_reranker_api_key(settings),
                "query": query,
                "docs": list(documents),
                "top_n": top_n,
            }
        )
        # Rank doc 1 (KV cache quantization) above doc 0 (tomatoes)
        return [(1, 0.9942), (0, 0.0011)]

    monkeypatch.setattr(main_module, "_request_rerank_scores", fake_rerank)

    with TestClient(main_module.app) as client:
        # 1. Save embedding key + reranker settings without explicit rerankerApiKey on SAME host
        resp = client.post(
            "/settings/llm",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://172.31.170.194:8083/v1",
                "embeddingApiKey": "workstation-shared-secret",
                "embeddingModel": "Qwen3-Embedding-0.6B",
                "embeddingDimension": 1024,
                "rerankerEnabled": True,
                "rerankerBaseUrl": "http://172.31.170.194:8084/v1",
                "rerankerModel": "Qwen3-Reranker-0.6B",
                "rerankerPath": "/rerank",
                "rerankerTopN": 10,
            },
        )
        assert resp.status_code == 200
        saved = resp.json()
        assert saved["rerankerEnabled"] is True
        assert saved["rerankerModel"] == "Qwen3-Reranker-0.6B"
        assert saved["rerankerTopN"] == 10
        assert "rerankerApiKey" not in saved
        assert saved.get("embeddingApiKeySet") is True

        # Same-host test reuses embeddingApiKey safely
        test_res = client.post("/settings/reranker/test", json={})
        assert test_res.status_code == 200
        body = test_res.json()
        assert body["ok"] is True
        assert body["rankingPassed"] is True
        assert body["topScore"] > 0.99
        assert captured_calls[-1]["resolvedKey"] == "workstation-shared-secret"

        # Different-host reranker must NOT inherit embeddingApiKey
        other_host = {
            "embeddingBaseUrl": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "embeddingApiKey": "cloud-secret",
            "rerankerBaseUrl": "http://172.31.170.194:8084/v1",
            "rerankerApiKey": "",
        }
        assert main_module._resolve_reranker_api_key(other_host) == ""

        # Explicit rerankerApiKey is stored in secrets, masked on GET, and preserved on blank save
        resp2 = client.post(
            "/settings/llm",
            json={"rerankerApiKey": "dedicated-rerank-key"},
        )
        assert resp2.status_code == 200
        assert resp2.json().get("rerankerApiKeySet") is True
        assert "rerankerApiKey" not in resp2.json()

        resp3 = client.post("/settings/llm", json={"rerankerTopN": 12})
        assert resp3.status_code == 200
        assert resp3.json()["rerankerTopN"] == 12
        assert resp3.json().get("rerankerApiKeySet") is True

        with connect() as conn:
            loaded = load_settings_with_secrets(conn, "embedding", main_module.DEFAULT_EMBEDDING_SETTINGS)
            assert loaded["rerankerApiKey"] == "dedicated-rerank-key"


def test_two_stage_reranker_hybrid_search_multi_query_and_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest
    from backend.app.database import connect, now_iso

    # Embeddings give nearly identical scores so Reranker decides the winner
    async def fake_embed(settings, inputs):
        return [[1.0, 0.0, 0.0, 0.0] for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embed)

    rerank_state = {"calls": 0, "should_fail": False}

    async def fake_rerank(settings, query, documents, *, top_n=None):
        rerank_state["calls"] += 1
        if rerank_state["should_fail"]:
            raise main_module.HTTPException(status_code=400, detail="无法连接 Reranker 服务：timeout")
        scored = []
        for idx, doc in enumerate(documents):
            if "GOLD_EVIDENCE_TOKEN" in doc:
                scored.append((idx, 0.998))
            else:
                scored.append((idx, 0.05))
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored

    monkeypatch.setattr(main_module, "_request_rerank_scores", fake_rerank)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://172.31.170.194:8083/v1",
                "embeddingModel": "Qwen3-Embedding-0.6B",
                "embeddingDimension": 4,
                "rerankerEnabled": True,
                "rerankerBaseUrl": "http://172.31.170.194:8084/v1",
                "rerankerModel": "Qwen3-Reranker-0.6B",
                "rerankerTopN": 8,
            },
        ).status_code == 200

        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": (
                    "@article{p1, title={Cache Optimization Baseline}, author={Alice}, year={2025}}\n"
                    "@article{p2, title={Adaptive Precision Inference}, author={Bob}, year={2026}}"
                ),
            },
        )
        assert imp.status_code == 200
        papers = client.get("/papers").json()
        p1 = next(p for p in papers if "Baseline" in p["title"])
        p2 = next(p for p in papers if "Precision" in p["title"])
        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/p1.pdf', 'p1.pdf', 'application/pdf', 'h1', 2, 'local', 'parsed', ?, ?, ?)
                """,
                (p1["id"], "[Page 1]\nKV cache optimization optimization optimization overview.", now, now),
            )
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/p2.pdf', 'p2.pdf', 'application/pdf', 'h2', 2, 'local', 'parsed', ?, ?, ?)
                """,
                (p2["id"], "[Page 2]\nGOLD_EVIDENCE_TOKEN: 4-bit KV cache quantization achieves 3.8x memory savings.", now, now),
            )
        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        assert client.post("/knowledge/embeddings/rebuild", json={"limit": 100}).status_code == 200

        # 1. Direct /knowledge/hybrid-search uses Reranker and promotes GOLD_EVIDENCE_TOKEN to #1
        hs = client.post("/knowledge/hybrid-search", json={"query": "KV cache optimization", "limit": 5})
        assert hs.status_code == 200
        hs_data = hs.json()
        assert hs_data["rerank"]["applied"] is True
        assert hs_data["rerank"]["model"] == "Qwen3-Reranker-0.6B"
        assert "GOLD_EVIDENCE_TOKEN" in hs_data["items"][0]["content"]
        assert hs_data["items"][0]["rerankScore"] == 0.998

        # 2. Agent multi-query search_knowledge_base runs Reranker ONCE after multi-query RRF fusion
        rerank_state["calls"] = 0
        captured_tool_out: dict[str, str] = {}
        captured_prompt: list[str] = []
        step = {"n": 0}

        async def fake_stream_llm(settings, messages, tools=None, tool_mode="auto", force_text=False):
            step["n"] += 1
            captured_prompt.append(messages[0]["content"])
            if step["n"] == 1:
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="c1",
                            name="search_knowledge_base",
                            arguments={"queries": ["显存优化", "KV cache optimization"], "limit": 4},
                            raw_arguments='{"queries": ["显存优化", "KV cache optimization"], "limit": 4}',
                        )
                    ],
                    provider="test",
                    model="mock",
                )
                return
            for m in messages:
                if m.get("role") == "tool":
                    captured_tool_out[m["name"]] = m["content"]
            yield LLMDeltaEvent(text="精排结果显示 4-bit KV cache 量化可降低 3.8x 显存。")
            yield LLMTurnResult(content="精排结果显示 4-bit KV cache 量化可降低 3.8x 显存。", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm)

        sess = client.post("/agent/sessions", json={"scopeType": "library"}).json()
        sse = client.post(f"/agent/sessions/{sess['id']}/turns/stream", json={"input": "对比各篇论文的显存优化效果"})
        assert sse.status_code == 200
        assert rerank_state["calls"] == 1  # Single-pass rerank after 2-query fusion
        assert "Qwen3-Reranker-0.6B" in captured_prompt[0]
        assert "GOLD_EVIDENCE_TOKEN" in captured_tool_out["search_knowledge_base"]
        assert "精排=0.998" in captured_tool_out["search_knowledge_base"]

        # 3. Graceful fallback when Reranker fails: hybrid search still returns 200 with RRF results
        rerank_state["should_fail"] = True
        fb = client.post("/knowledge/hybrid-search", json={"query": "KV cache optimization", "limit": 5})
        assert fb.status_code == 200
        fb_data = fb.json()
        assert fb_data["rerank"]["applied"] is False
        assert "timeout" in (fb_data["rerank"]["warning"] or "")
        assert len(fb_data["items"]) >= 2


def test_agent_topic_synthesis_and_add_papers_flywheel(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
            },
        ).status_code == 200

        # Ensure builtin /compare skill has zero validation errors with topic_propose group
        skills = client.get("/agent/skills").json()["items"]
        compare_skill = next(s for s in skills if s["id"] == "cross-paper-compare")
        assert compare_skill["validationErrors"] == []
        assert "topic_propose" in compare_skill["toolGroups"]

        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": (
                    "@article{a1, title={KV Cache Compression}, author={A}, year={2025}}\n"
                    "@article{a2, title={Paged Attention Serving}, author={B}, year={2025}}"
                ),
            },
        )
        assert imp.status_code == 200
        pids = [p["id"] for p in client.get("/papers").json()]
        assert len(pids) == 2

        # Step A: In default 'confirm' mode with /compare, Agent proposes save_topic_synthesis
        turn_step = {"n": 0}

        async def fake_stream_confirm(settings, messages, tools=None, tool_mode="auto", force_text=False):
            turn_step["n"] += 1
            if turn_step["n"] == 1:
                tool_names = {t["function"]["name"] for t in (tools or [])}
                assert "save_topic_synthesis" in tool_names
                assert "list_research_topics" in tool_names
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="call_save_syn",
                            name="save_topic_synthesis",
                            arguments={
                                "topic_name": "LLM 显存优化综述",
                                "description": "跨论文对比 KV Cache 与 PagedAttention",
                                "content": "## 对比矩阵\n| 论文 | 核心机制 |\n|---|---|\n| KV Cache | 量化压缩 |",
                                "paper_ids": pids,
                            },
                            raw_arguments="{}",
                        )
                    ],
                    provider="test",
                    model="mock",
                )
                return
            yield LLMDeltaEvent(text="已生成沉淀研究综述的待确认提案。")
            yield LLMTurnResult(content="已生成沉淀研究综述的待确认提案。", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_confirm)

        sess = client.post("/agent/sessions", json={"scopeType": "library"}).json()
        res = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "/compare 帮我把这两篇显存优化论文做成对比矩阵并存成主题综述"},
        )
        assert res.status_code == 200
        events = _parse_sse(res.text)
        proposals = [d for name, d in events if name == "action_proposal"]
        assert len(proposals) == 1
        proposal = proposals[0]
        assert proposal["actionType"] == "save_topic_synthesis"
        assert proposal["status"] == "pending"

        # Confirm the proposal -> creates topic, attaches both papers, saves synthesis
        confirmed = client.post(f"/agent/actions/{proposal['id']}/confirm")
        assert confirmed.status_code == 200
        conf_data = confirmed.json()
        assert conf_data["status"] == "applied"
        topic_id = conf_data["result"]["topicId"]

        topic_detail = client.get(f"/research-topics/{topic_id}").json()
        assert topic_detail["name"] == "LLM 显存优化综述"
        assert topic_detail["paperCount"] == 2
        assert "## 对比矩阵" in topic_detail["summary"]

        # Step B: Subsequent turn sees existing research topic in system prompt & can append in auto_write mode
        assert client.patch(f"/agent/sessions/{sess['id']}", json={"approvalMode": "auto_write"}).status_code == 200
        turn_step["n"] = 0
        captured_prompt: list[str] = []

        async def fake_stream_auto(settings, messages, tools=None, tool_mode="auto", force_text=False):
            turn_step["n"] += 1
            captured_prompt.append(messages[0]["content"])
            if turn_step["n"] == 1:
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="call_append_syn",
                            name="save_topic_synthesis",
                            arguments={
                                "topic_id": topic_id,
                                "mode": "append",
                                "content": "### 补充局限性\n需要结合硬件 Kernel 协同优化。",
                            },
                            raw_arguments="{}",
                        )
                    ],
                    provider="test",
                    model="mock",
                )
                return
            yield LLMDeltaEvent(text="已自动追加到研究主题综述。")
            yield LLMTurnResult(content="已自动追加到研究主题综述。", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_auto)

        res2 = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "/compare 把硬件 Kernel 局限性补充进刚才的综述"},
        )
        assert res2.status_code == 200
        assert "LLM 显存优化综述" in captured_prompt[0]

        topic_after = client.get(f"/research-topics/{topic_id}").json()
        assert "## 对比矩阵" in topic_after["summary"]
        assert "### 补充局限性" in topic_after["summary"]


def test_embedding_error_formatting_and_rebuild_fail_fast(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import httpx
    from backend.app import main as main_module
    from backend.app.database import connect, now_iso

    # Empty ConnectTimeout string still produces actionable message
    formatted = main_module._format_httpx_request_error(httpx.ConnectTimeout(""))
    assert "连接超时" in formatted

    call_count = {"n": 0}

    async def always_timeout(settings, inputs):
        call_count["n"] += 1
        raise main_module.HTTPException(
            status_code=400,
            detail=f"无法连接 Embedding 服务：{main_module._format_httpx_request_error(httpx.ConnectTimeout(''))}",
        )

    monkeypatch.setattr(main_module, "_request_embedding_vectors", always_timeout)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://172.31.170.194:8083/v1",
                "embeddingModel": "Qwen3-Embedding-0.6B",
                "embeddingDimension": 1024,
                "embeddingBatchSize": 2,
            },
        ).status_code == 200

        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "\n".join(
                    f"@article{{p{i}, title={{Paper Title {i}}}, author={{Author {i}}}, year={{2025}}}}"
                    for i in range(6)
                ),
            },
        )
        assert imp.status_code == 200
        assert client.post("/knowledge/chunks/rebuild").status_code == 200

        # 6 chunks with batchSize=2 would be 3 batches; fail-fast must stop after 1 batch!
        res = client.post("/knowledge/embeddings/rebuild", json={"limit": 50})
        assert res.status_code == 200
        data = res.json()
        assert call_count["n"] == 1
        assert data["generated"] == 0
        assert data["failed"] == 2
        assert data["remaining"] == 4
        assert data["errors"] and "连接超时" in data["errors"][0]

