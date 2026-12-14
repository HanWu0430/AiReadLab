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


def test_agent_single_paper_cross_lingual_search_and_expand_chunk_context(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest
    from backend.app.database import connect, now_iso

    # Cross-lingual mock: Chinese query and English KV cache passage map to same direction
    async def fake_embed(settings, inputs):
        vecs = []
        for text in inputs:
            low = text.casefold()
            if "显存" in low or "kv cache" in low:
                vecs.append([1.0, 0.0, 0.0, 0.0])
            else:
                vecs.append([0.0, 1.0, 0.0, 0.0])
        return vecs

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embed)

    long_page3 = (
        "[Page 3]\n"
        "Section 3.1 Memory Bottleneck Analysis. "
        + ("Standard attention caches grow linearly with sequence length during decoding. " * 14)
        + "UNIQUE_EQUATION_START: alpha_t = softmax(q_t K^T / sqrt(d)). "
        + ("We propose adaptive KV cache quantization to alleviate GPU memory bottlenecks without accuracy loss. " * 8)
        + "UNIQUE_EQUATION_END: memory reduction reaches 4.2x."
    )

    step = {"n": 0}
    captured_prompts: list[str] = []
    captured_tool_outputs: dict[str, str] = {}

    async def fake_stream_llm(settings, messages, tools=None, tool_mode="auto", force_text=False):
        step["n"] += 1
        captured_prompts.append(messages[0]["content"])
        if step["n"] == 1:
            tool_names = {t["function"]["name"] for t in (tools or [])}
            assert "expand_chunk_context" in tool_names
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="call_single_search",
                        name="search_paper_context",
                        arguments={"query": "如何解决显存瓶颈？", "scope": "text"},
                        raw_arguments='{"query": "如何解决显存瓶颈？", "scope": "text"}',
                    )
                ],
                provider="test",
                model="mock",
            )
            return
        if step["n"] == 2:
            tool_msg = [m for m in messages if m.get("role") == "tool"][-1]
            captured_tool_outputs["search_paper_context"] = tool_msg["content"]
            # Extract chunk_id from tool output
            import re

            m = re.search(r"chunk_id=(\d+)", tool_msg["content"])
            assert m is not None
            cid = int(m.group(1))
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="call_expand",
                        name="expand_chunk_context",
                        arguments={"chunk_id": cid, "window": 1},
                        raw_arguments=json.dumps({"chunk_id": cid, "window": 1}),
                    ),
                    ToolCallRequest(
                        id="call_kb_multi",
                        name="search_knowledge_base",
                        arguments={"queries": ["显存优化", "KV cache quantization"], "limit": 4},
                        raw_arguments='{"queries": ["显存优化", "KV cache quantization"], "limit": 4}',
                    ),
                ],
                provider="test",
                model="mock",
            )
            return

        for m in messages:
            if m.get("role") == "tool":
                captured_tool_outputs[m["name"]] = m["content"]
        yield LLMDeltaEvent(text="论文提出了自适应 KV cache 量化策略，显存降低 4.2x [第 3 页]。")
        yield LLMTurnResult(
            content="论文提出了自适应 KV cache 量化策略，显存降低 4.2x [第 3 页]。",
            tool_calls=[],
            provider="test",
            model="mock",
        )

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "ollama",
                "embeddingBaseUrl": "http://127.0.0.1:11434",
                "embeddingModel": "qwen3-embedding:0.6b",
                "embeddingDimension": 4,
            },
        ).status_code == 200

        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{kv2026, title={Efficient Long-Context Inference}, author={Alan Turing}, year={2026}}",
            },
        )
        assert imp.status_code == 200
        paper_id = client.get("/papers", params={"query": "Efficient Long-Context Inference"}).json()[0]["id"]
        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/kv.pdf', 'kv.pdf', 'application/pdf', 'h-kv', 4, 'local', 'parsed', ?, ?, ?)
                """,
                (paper_id, long_page3, now, now),
            )
            # Trigger chunks + vector rebuild so single-paper cross-lingual search works immediately
        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        assert client.post("/knowledge/embeddings/rebuild", json={"limit": 100}).status_code == 200

        # Guard: Agent tools must NOT invoke full-library _ensure_fresh_knowledge_chunks
        def fail_full_hash(conn):
            raise AssertionError("Agent tools should use lightweight dirty check, not full SHA-256 scan")

        monkeypatch.setattr(main_module, "_ensure_fresh_knowledge_chunks", fail_full_hash)

        sess = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": paper_id}).json()
        resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "这篇英文论文怎么解决显存瓶颈的？", "ephemeralContext": {"paperId": paper_id, "pageNumber": 1}},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        tool_ends = [d for name, d in events if name == "tool_call_end"]
        assert len(tool_ends) == 3
        assert all(te["status"] == "success" for te in tool_ends)

        # System prompt includes knowledge coverage snapshot
        assert "知识库索引概览" in captured_prompts[0]
        assert "qwen3-embedding:0.6b" in captured_prompts[0]

        # Single-paper Chinese query found the English KV cache passage on Page 3
        assert "KV cache quantization" in captured_tool_outputs["search_paper_context"]
        assert "第 3 页" in captured_tool_outputs["search_paper_context"]

        # Neighbor expansion stitched multiple chunks smoothly without breaking
        assert "Section 3.1 Memory Bottleneck Analysis" in captured_tool_outputs["expand_chunk_context"]
        assert "UNIQUE_EQUATION_START" in captured_tool_outputs["expand_chunk_context"]
        assert "UNIQUE_EQUATION_END" in captured_tool_outputs["expand_chunk_context"]

        # Multi-query search_knowledge_base returns full passage (>450 chars) with chunk_id
        kb_out = captured_tool_outputs["search_knowledge_base"]
        assert "chunk_id=" in kb_out
        assert len(kb_out) > 550


def test_event_driven_single_paper_sync_respects_local_only_auto_embed_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect

    embed_calls: list[list[str]] = []

    async def fake_embed(settings, inputs):
        embed_calls.append(list(inputs))
        return [[0.5, 0.5, 0.5, 0.5] for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embed)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        imp = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{ev1, title={Event Driven RAG}, year={2026}}"},
        )
        assert imp.status_code == 200
        paper_id = client.get("/papers", params={"query": "Event Driven RAG"}).json()[0]["id"]

        # 1. With paid cloud provider and default local_only policy: annotation refreshes chunks ONLY, no remote embed call
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "cloud-embed",
                "embeddingDimension": 4,
            },
        ).status_code == 200

        ann1 = client.post(
            f"/papers/{paper_id}/annotations",
            json={"text": "Cloud policy note", "note": "Should chunk without remote billing", "pageNumber": 1},
        )
        assert ann1.status_code == 200
        assert len(embed_calls) == 0
        with connect() as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_chunks WHERE paper_id = ? AND source_type = 'annotation'",
                (paper_id,),
            ).fetchone()["c"]
            assert int(cnt) == 1

        # 2. Switch to local Ollama provider -> annotation/report mutations automatically embed single paper in background
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "ollama",
                "embeddingBaseUrl": "http://127.0.0.1:11434",
                "embeddingModel": "qwen3-embedding:0.6b",
                "embeddingDimension": 4,
            },
        ).status_code == 200

        rep = client.put(
            f"/papers/{paper_id}/report/reading_report",
            json={"content": "# 自动向量化测试\n\n保存报告后应自动触发单篇增量向量化。"},
        )
        assert rep.status_code == 200
        assert len(embed_calls) >= 1

        status = client.get(f"/papers/{paper_id}/knowledge-status").json()
        assert status["semanticReady"] is True
        assert status["embedding"]["pending"] == 0
