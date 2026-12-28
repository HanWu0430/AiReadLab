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


def test_agent_runtime_reads_deep_pages_via_tool_calling_and_isolates_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest

    captured_calls: list[dict] = []

    async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto"):
        captured_calls.append({"messages": list(messages), "toolNames": [t["function"]["name"] for t in (tools or [])]})
        step_index = len(captured_calls)
        if step_index == 1:
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="tc_outline",
                        name="get_paper_outline",
                        arguments={},
                        raw_arguments="{}",
                    )
                ],
                provider="test",
                model="mock-agent",
            )
            return
        if step_index == 2:
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="tc_pages",
                        name="read_paper_pages",
                        arguments={"start_page": 45, "end_page": 45},
                        raw_arguments='{"start_page": 45, "end_page": 45}',
                    )
                ],
                provider="test",
                model="mock-agent",
            )
            return
        # Final step verifies tool output actually contains page 45 content far beyond 18K chars
        last_tool_msg = [m for m in messages if m.get("role") == "tool"][-1]["content"]
        assert "DEEP_PAGE_45_ABLATION_RESULT" in last_tool_msg
        yield LLMDeltaEvent(text="根据第 45 页正文，关键消融结果是 ")
        yield LLMDeltaEvent(text="DEEP_PAGE_45_ABLATION_RESULT [第 45 页]。")
        yield LLMTurnResult(
            content="根据第 45 页正文，关键消融结果是 DEEP_PAGE_45_ABLATION_RESULT [第 45 页]。",
            tool_calls=[],
            provider="test",
            model="mock-agent",
        )

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)

    with TestClient(main_module.app) as client:
        # A legacy client's reading preference must not disable knowledge tools.
        assert client.put("/settings/workspace", json={"workspaceMode": "reading"}).status_code == 200

        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{longp, title={Long 50-Page Paper}, author={Alan Turing}, year={2026}, abstract={Long paper test.}}",
            },
        )
        assert imp.status_code == 200
        paper_id = client.get("/papers", params={"query": "Long 50-Page Paper"}).json()[0]["id"]

        # Insert 45 pages (>30,000 chars) so page 45 is way past old 18,000-char hard truncation
        pages_text = "\n\n".join(
            [f"[Page {i}]\nFiller content on page {i}. " + ("x" * 700) for i in range(1, 45)]
            + ["[Page 45]\nAblation Study: DEEP_PAGE_45_ABLATION_RESULT achieves 94.2% F1."]
        )
        now = main_module.now_iso()
        with main_module.connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                ) VALUES (?, ?, 'long.pdf', 'application/pdf', 45, 'local', 'parsed', ?, ?, ?)
                """,
                (paper_id, str(tmp_path / "long.pdf"), pages_text, now, now),
            )

        sess_a = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": paper_id}).json()
        sess_b = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": paper_id}).json()

        resp = client.post(
            f"/agent/sessions/{sess_a['id']}/turns/stream",
            json={
                "input": "第 45 页的消融实验结果是什么？",
                "ephemeralContext": {"paperId": paper_id, "pageNumber": 45},
            },
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        event_names = [e[0] for e in events]
        assert "turn_start" in event_names
        assert event_names.count("tool_call_start") == 2
        assert event_names.count("tool_call_end") == 2
        assert "citation" in event_names
        assert "delta" in event_names
        assert event_names[-1] == "turn_done"

        assert "search_knowledge_base" in captured_calls[0]["toolNames"]
        assert "read_paper_pages" in captured_calls[0]["toolNames"]

        # Verify persisted history in session A vs empty isolated session B
        hist_a = client.get(f"/agent/sessions/{sess_a['id']}/messages").json()
        hist_b = client.get(f"/agent/sessions/{sess_b['id']}/messages").json()
        assert len(hist_a["messages"]) == 2
        assert "DEEP_PAGE_45_ABLATION_RESULT" in hist_a["messages"][1]["content"]
        assert len(hist_a["messages"][1]["toolCalls"]) == 2
        assert any(c.get("pageNumber") == 45 for c in hist_a["messages"][1]["citations"])
        assert len(hist_b["messages"]) == 0


def test_agent_knowledge_mode_exposes_knowledge_tool_and_fallback_parser(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import (
        LLMDeltaEvent,
        LLMTurnResult,
        _build_prompt_fallback_messages,
        _parse_fallback_tool_calls,
    )

    # Verify fallback parser handles <tool_call> tags cleanly
    cleaned, calls = _parse_fallback_tool_calls(
        '先查一下大纲。\n<tool_call>{"name": "get_paper_outline", "arguments": {"paper_id": 7}}</tool_call>'
    )
    assert cleaned == "先查一下大纲。"
    assert len(calls) == 1
    assert calls[0].name == "get_paper_outline"
    assert calls[0].arguments == {"paper_id": 7}

    fallback_msgs = _build_prompt_fallback_messages(
        [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
        [{"type": "function", "function": {"name": "demo_tool", "description": "desc", "parameters": {}}}],
    )
    assert "<tool_call>" in fallback_msgs[0]["content"]
    assert "demo_tool" in fallback_msgs[0]["content"]

    seen_tools: list[str] = []

    async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto"):
        seen_tools.extend(t["function"]["name"] for t in (tools or []))
        yield LLMDeltaEvent(text="知识库模式就绪。")
        yield LLMTurnResult(content="知识库模式就绪。", tool_calls=[], provider="test", model="mock")

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        sess = client.post("/agent/sessions", json={"scopeType": "library"}).json()
        resp = client.post(f"/agent/sessions/{sess['id']}/turns/stream", json={"input": "总结一下库里论文"})
        assert resp.status_code == 200
        assert "search_knowledge_base" in seen_tools


def test_agent_knowledge_search_auto_syncs_chunks_and_filters_by_collection_and_tag(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest
    from backend.app.database import ensure_collections, ensure_tags, json_dump

    call_step = {"n": 0}
    captured_system_prompts: list[str] = []

    async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto"):
        call_step["n"] += 1
        captured_system_prompts.append(messages[0]["content"])
        if call_step["n"] == 1:
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="tc_kb_col",
                        name="search_knowledge_base",
                        arguments={"query": "retrieval benchmark", "collection": "RAG综述组"},
                        raw_arguments='{"query": "retrieval benchmark", "collection": "RAG综述组"}',
                    )
                ],
                provider="test",
                model="mock-agent",
            )
            return
        tool_output = [m for m in messages if m.get("role") == "tool"][-1]["content"]
        assert "RAG Benchmark Paper" in tool_output
        assert "Vision Benchmark Paper" not in tool_output
        yield LLMDeltaEvent(text="已在 RAG综述组 集合中检索到目标证据。")
        yield LLMTurnResult(
            content="已在 RAG综述组 集合中检索到目标证据。",
            tool_calls=[],
            provider="test",
            model="mock-agent",
        )

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        now = main_module.now_iso()
        with main_module.connect() as conn:
            cur_a = conn.execute(
                """
                INSERT INTO papers(title, authors_json, abstract, source, read_status, created_at, updated_at)
                VALUES ('RAG Benchmark Paper', '[]', 'A study on retrieval benchmark metrics.', 'local', 'unread', ?, ?)
                """,
                (now, now),
            )
            paper_a = int(cur_a.lastrowid)
            ensure_collections(conn, paper_a, ["RAG综述组"], source="local")
            ensure_tags(conn, paper_a, ["rag-eval"], source="local")

            cur_b = conn.execute(
                """
                INSERT INTO papers(title, authors_json, abstract, source, read_status, created_at, updated_at)
                VALUES ('Vision Benchmark Paper', '[]', 'A study on retrieval benchmark for vision.', 'local', 'unread', ?, ?)
                """,
                (now, now),
            )
            paper_b = int(cur_b.lastrowid)
            ensure_collections(conn, paper_b, ["视觉组"], source="local")

            # Confirm zero chunks exist initially (user never clicked manual rebuild)
            assert conn.execute("SELECT COUNT(*) AS cnt FROM knowledge_chunks").fetchone()["cnt"] == 0

        sess = client.post("/agent/sessions", json={"scopeType": "library"}).json()
        resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={
                "input": "对比一下 RAG综述组 里的评估指标",
                "ephemeralContext": {"collectionFilter": "RAG综述组"},
            },
        )
        assert resp.status_code == 200
        assert "RAG综述组" in captured_system_prompts[0]
        assert "rag-eval" in captured_system_prompts[0]

        # Verify chunks were automatically built and unchanged embeddings survive incremental syncs
        with main_module.connect() as conn:
            chunk_row = conn.execute(
                "SELECT id, content_hash FROM knowledge_chunks WHERE paper_id = ? LIMIT 1",
                (paper_a,),
            ).fetchone()
            assert chunk_row is not None
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_json, content_hash,
                    status, created_at, updated_at
                ) VALUES (?, 'openai_compatible', 'text-embedding-3-small', 2, ?, ?, 'ready', ?, ?)
                """,
                (chunk_row["id"], json_dump([0.5, 0.5]), chunk_row["content_hash"], now, now),
            )
            # Add an annotation to paper_b and trigger _ensure_fresh_knowledge_chunks: paper_a's embedding must survive!
            conn.execute(
                """
                INSERT INTO annotations(paper_id, text, source, color, created_at, updated_at)
                VALUES (?, 'new note on paper b', 'local', '#facc15', ?, ?)
                """,
                (paper_b, main_module.now_iso(), main_module.now_iso()),
            )
            assert main_module._ensure_fresh_knowledge_chunks(conn) is True
            surviving = conn.execute(
                "SELECT status FROM knowledge_embeddings WHERE chunk_id = ?",
                (chunk_row["id"],),
            ).fetchone()
            assert surviving is not None and surviving["status"] == "ready"


def test_agent_forces_clean_final_synthesis_when_tool_step_budget_exhausted(tmp_path, monkeypatch):
    """Reproduces the exact DeepSeek multi-step reading scenario: when the model keeps calling
    tools up to maxSteps, the last tool call still succeeds (never '工具当前不可用') and a
    dedicated force_text=True synthesis turn produces the complete final answer."""
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import (
        LLMDeltaEvent,
        LLMTurnResult,
        ToolCallRequest,
        _build_plain_synthesis_messages,
    )

    # Unit check: plain synthesis message builder converts assistant tool_calls & tool outputs cleanly
    flattened = _build_plain_synthesis_messages(
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "创新点是什么"},
            {
                "role": "assistant",
                "content": "我先读第 1 页。",
                "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_paper_pages", "arguments": '{"start_page": 1}'}}],
            },
            {"role": "tool", "tool_call_id": "c1", "name": "read_paper_pages", "content": "第 1 页原文证据"},
        ]
    )
    assert all("tool_calls" not in m and m["role"] in {"system", "user", "assistant"} for m in flattened)
    assert any("第 1 页原文证据" in m["content"] for m in flattened)

    calls_seen: list[dict] = []

    async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto", force_text=False):
        calls_seen.append({"force_text": force_text, "tools_count": len(tools or []), "last_msg": messages[-1]["content"]})
        step_n = len(calls_seen)
        if not force_text:
            # Simulate a chatty model that emits a preamble + tool call on EVERY allowed tool step (1..3)
            yield LLMDeltaEvent(text=f"正在读取第 {step_n} 部分内容。")
            yield LLMTurnResult(
                content=f"正在读取第 {step_n} 部分内容。",
                tool_calls=[
                    ToolCallRequest(
                        id=f"tc_read_{step_n}",
                        name="read_paper_pages",
                        arguments={"start_page": step_n, "end_page": step_n},
                        raw_arguments=json.dumps({"start_page": step_n, "end_page": step_n}),
                    )
                ],
                provider="test",
                model="deepseek-v4.1-flash",
            )
            return
        # Dedicated final synthesis turn (force_text=True)
        assert "[系统收敛提示]" in messages[-1]["content"]
        yield LLMDeltaEvent(text="### 核心创新点总结\n1. 提出了基于发散推理的检索扩展框架 [第 1 页]；\n2. 设计了自适应重排序机制 [第 3 页]。")
        yield LLMTurnResult(
            content="### 核心创新点总结\n1. 提出了基于发散推理的检索扩展框架 [第 1 页]；\n2. 设计了自适应重排序机制 [第 3 页]。",
            tool_calls=[],
            provider="test",
            model="deepseek-v4.1-flash",
        )

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        # Configure tight maxSteps=3 to hit the budget boundary quickly
        assert client.put("/agent/settings", json={"maxSteps": 3}).status_code == 200

        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{ldre, title={LDRE: LLM-based Divergent Reasoning}, author={Test Author}, year={2026}}",
            },
        )
        assert imp.status_code == 200
        paper_id = client.get("/papers", params={"query": "LDRE"}).json()[0]["id"]
        now = main_module.now_iso()
        pages_text = "\n\n".join([f"[Page {i}]\nPage {i} discusses divergent reasoning innovation #{i}." for i in range(1, 6)])
        with main_module.connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                ) VALUES (?, ?, 'ldre.pdf', 'application/pdf', 5, 'local', 'parsed', ?, ?, ?)
                """,
                (paper_id, str(tmp_path / "ldre.pdf"), pages_text, now, now),
            )

        sess = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": paper_id}).json()
        resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "这篇论文的主要创新点是什么？", "ephemeralContext": {"paperId": paper_id, "pageNumber": 1}},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        tool_ends = [data for name, data in events if name == "tool_call_end"]
        # All 3 tool steps must succeed — NO fake '当前不可用' error!
        assert len(tool_ends) == 3
        assert all(te["status"] == "success" for te in tool_ends)
        assert all("当前不可用" not in te["summary"] for te in tool_ends)

        # 4th LLM call must be force_text=True synthesis and persist the complete final answer
        assert len(calls_seen) == 4
        assert calls_seen[-1]["force_text"] is True

        hist = client.get(f"/agent/sessions/{sess['id']}/messages").json()
        asst_msg = hist["messages"][1]
        assert asst_msg["status"] == "completed"
        assert "核心创新点总结" in asst_msg["content"]
        assert "基于发散推理的检索扩展框架" in asst_msg["content"]


def test_agent_paper_tools_handle_unparsed_remote_pdf_gracefully_and_auto_parse_local_pdf(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    import fitz

    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest

    # Scenario 1: Remote-only unparsed paper — outline guides clearly, read_paper_pages/section do NOT emit error,
    # and multi-word search_paper_context still matches abstract tokens.
    step_counter = {"n": 0}
    captured_tool_msgs: list[dict] = []

    async def fake_stream_remote(settings, messages, tools=None, tool_mode="auto", force_text=False):
        step_counter["n"] += 1
        step = step_counter["n"]
        if step == 1:
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(id="c1", name="get_paper_outline", arguments={}, raw_arguments="{}"),
                    ToolCallRequest(id="c2", name="read_paper_pages", arguments={"start_page": 1, "end_page": 2}, raw_arguments='{"start_page": 1, "end_page": 2}'),
                    ToolCallRequest(id="c3", name="read_paper_section", arguments={"section_title": "Method"}, raw_arguments='{"section_title": "Method"}'),
                    ToolCallRequest(
                        id="c4",
                        name="search_paper_context",
                        arguments={"query": "Q-Former two-stage pre-training frozen image encoder", "scope": "all"},
                        raw_arguments='{"query": "Q-Former two-stage pre-training frozen image encoder", "scope": "all"}',
                    ),
                ],
                provider="test",
                model="mock-agent",
            )
            return
        captured_tool_msgs.extend(m for m in messages if m.get("role") == "tool")
        yield LLMDeltaEvent(text="基于摘要完成速览，正文细节材料不足。")
        yield LLMTurnResult(content="基于摘要完成速览，正文细节材料不足。", tool_calls=[], provider="test", model="mock-agent")

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_remote)

    with TestClient(main_module.app) as client:
        imp = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": (
                    "@article{blip2, title={BLIP-2: Bootstrapping Language-Image Pre-training with Frozen Image Encoders and Large Language Models}, "
                    "author={Junnan Li}, year={2023}, "
                    "abstract={BLIP-2 proposes a generic two-stage pre-training strategy using a frozen image encoder and frozen large language model.}}"
                ),
            },
        )
        assert imp.status_code == 200
        paper_id = client.get("/papers", params={"query": "BLIP-2"}).json()[0]["id"]
        now = main_module.now_iso()
        with main_module.connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                ) VALUES (?, 'mendeley-api://files/remote-id', 'full_text.pdf', 'application/pdf', NULL, 'mendeley-api', 'remote', '', ?, ?)
                """,
                (paper_id, now, now),
            )

        sess = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": paper_id}).json()
        resp = client.post(f"/agent/sessions/{sess['id']}/turns/stream", json={"input": "/digest"})
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        tool_ends = [data for name, data in events if name == "tool_call_end"]
        assert len(tool_ends) == 4
        # None of the tools should fail with red error status just because PDF is remote/unparsed
        assert all(te["status"] == "success" for te in tool_ends)

        by_name = {m["name"]: m["content"] for m in captured_tool_msgs}
        outline_data = json.loads(by_name["get_paper_outline"])
        assert outline_data["hasParsedText"] is False
        assert outline_data["hasSections"] is False
        assert "请勿继续调用" in outline_data["readingGuidance"]
        # Multi-word search_paper_context should match the abstract rather than returning empty
        assert "论文元数据与摘要" in by_name["search_paper_context"]
        assert "two-stage pre-training" in by_name["search_paper_context"]

        # Scenario 2: Add an unparsed local multipart-wrapped PDF on disk; calling get_paper_outline / read_paper_pages
        # should auto-unwrap & parse it on demand and return real page text.
        doc = fitz.open()
        p1 = doc.new_page()
        p1.insert_text((60, 80), "Introduction\nQ-Former bridges frozen image encoder and LLM cleanly.", fontsize=11)
        clean_pdf_bytes = doc.tobytes()
        doc.close()

        boundary = b"--TestBoundary9876"
        local_pdf = tmp_path / "mendeley-local-wrapped.pdf"
        local_pdf.write_bytes(
            boundary
            + b'\r\nContent-Disposition: form-data; name="file"\r\nContent-Type: application/octet-stream\r\n\r\n'
            + clean_pdf_bytes
            + b"\r\n"
            + boundary
            + b"--\r\n"
        )
        with main_module.connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                ) VALUES (?, ?, 'full_text.pdf', 'application/pdf', 0, 'mendeley-api-download', 'pending', '', ?, ?)
                """,
                (paper_id, str(local_pdf), now, now),
            )

        step2 = {"n": 0}
        tool_msgs_2: list[dict] = []

        async def fake_stream_local(settings, messages, tools=None, tool_mode="auto", force_text=False):
            step2["n"] += 1
            if step2["n"] == 1:
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(id="c10", name="get_paper_outline", arguments={}, raw_arguments="{}"),
                        ToolCallRequest(id="c11", name="read_paper_pages", arguments={"start_page": 1, "end_page": 1}, raw_arguments='{"start_page": 1, "end_page": 1}'),
                    ],
                    provider="test",
                    model="mock-agent",
                )
                return
            tool_msgs_2.extend(m for m in messages if m.get("role") == "tool")
            yield LLMDeltaEvent(text="已自动解析并读取第 1 页正文。")
            yield LLMTurnResult(content="已自动解析并读取第 1 页正文。", tool_calls=[], provider="test", model="mock-agent")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_local)
        sess2 = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": paper_id}).json()
        resp2 = client.post(f"/agent/sessions/{sess2['id']}/turns/stream", json={"input": "帮我读一下第一页"})
        assert resp2.status_code == 200
        events2 = _parse_sse(resp2.text)
        tool_ends2 = [data for name, data in events2 if name == "tool_call_end"]
        assert len(tool_ends2) == 2
        assert all(te["status"] == "success" for te in tool_ends2)
        by_name_2 = {m["name"]: m["content"] for m in tool_msgs_2}
        assert json.loads(by_name_2["get_paper_outline"])["hasParsedText"] is True
        assert "Q-Former bridges frozen image encoder" in by_name_2["read_paper_pages"]
        assert local_pdf.read_bytes().startswith(b"%PDF-")


def test_agent_thinking_mode_streams_persists_and_formats_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import (
        LLMDeltaEvent,
        LLMReasoningDeltaEvent,
        LLMTurnResult,
        _ThinkTagSplitter,
        _apply_thinking_payload,
    )

    # Verify _apply_thinking_payload respects local vs strict cloud hosts
    p_local = {"model": "qwen3.5-35b-a3b", "messages": []}
    assert _apply_thinking_payload(p_local, {"baseUrl": "http://172.31.224.77:8000/v1", "thinkingMode": "on"}, "openai_compatible") == "chat_template_kwargs"
    assert p_local["chat_template_kwargs"] == {"enable_thinking": True}

    p_local_off = {"model": "qwen3.5-35b-a3b", "messages": []}
    assert _apply_thinking_payload(p_local_off, {"baseUrl": "http://172.31.224.77:8000/v1", "thinkingMode": "off"}, "openai_compatible") == "chat_template_kwargs"
    assert p_local_off["chat_template_kwargs"] == {"enable_thinking": False}

    p_openai_off = {"model": "gpt-4.1-mini", "messages": []}
    assert _apply_thinking_payload(p_openai_off, {"baseUrl": "https://api.openai.com/v1", "thinkingMode": "off"}, "openai_compatible") is None
    assert "chat_template_kwargs" not in p_openai_off

    # Verify _ThinkTagSplitter splits chunked <think>...</think> boundaries cleanly
    splitter = _ThinkTagSplitter()
    emitted = []
    for ch in ["<th", "ink>\nStep 1", " logic</thi", "nk>\n\nFinal answer"]:
        emitted.extend(splitter.feed(ch))
    emitted.extend(splitter.flush())
    reasoning_out = "".join(txt for kind, txt in emitted if kind == "reasoning")
    content_out = "".join(txt for kind, txt in emitted if kind == "content")
    assert reasoning_out == "Step 1 logic"
    assert content_out == "Final answer"

    seen_thinking_modes: list[str] = []

    async def fake_stream_with_thinking(settings, messages, tools=None, tool_mode="auto"):
        seen_thinking_modes.append(str(settings.get("thinkingMode")))
        yield LLMReasoningDeltaEvent(text="先分析问题条件。")
        yield LLMReasoningDeltaEvent(text="再核对公式推导。")
        yield LLMDeltaEvent(text="这是最终推导结论。")
        yield LLMTurnResult(
            content="这是最终推导结论。",
            reasoning="先分析问题条件。再核对公式推导。",
            tool_calls=[],
            provider="test",
            model="qwen3.5-35b-a3b",
        )

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_with_thinking)

    with TestClient(main_module.app) as client:
        sess = client.post("/agent/sessions", json={"scopeType": "global"}).json()
        resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "请推导这个损失函数", "thinkingMode": "on"},
        )
        assert resp.status_code == 200
        assert seen_thinking_modes == ["on"]
        events = _parse_sse(resp.text)
        r_deltas = [data["text"] for name, data in events if name == "reasoning_delta"]
        assert "".join(r_deltas) == "先分析问题条件。再核对公式推导。"
        assert [data["text"] for name, data in events if name == "delta"] == ["这是最终推导结论。"]

        hist = client.get(f"/agent/sessions/{sess['id']}/messages").json()
        asst = hist["messages"][1]
        assert asst["reasoning"] == "先分析问题条件。再核对公式推导。"
        assert asst["content"] == "这是最终推导结论。"


def test_agent_cancel_endpoint_and_stale_streaming_healing(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    import asyncio
    from backend.app import main as main_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult

    async def _run_cancel_scenario():
        started_event = asyncio.Event()

        async def slow_stream_llm_turn(settings, messages, tools=None, tool_mode="auto", force_text=False):
            yield LLMDeltaEvent(text="部分已生成")
            started_event.set()
            await asyncio.sleep(30)
            yield LLMTurnResult(content="不会到达", tool_calls=[], provider="test", model="mock")

        monkeypatch.setattr(runtime_module, "stream_llm_turn", slow_stream_llm_turn)

        with TestClient(main_module.app) as client:
            sess = client.post("/agent/sessions", json={"scopeType": "global"}).json()
            sid = sess["id"]

            collected: list[tuple[str, dict]] = []

            async def _consume_turn():
                async for evt in runtime_module.run_agent_turn_stream(
                    session_id=sid,
                    user_input="测试中途取消",
                ):
                    collected.append(evt)

            task = asyncio.create_task(_consume_turn())
            await asyncio.wait_for(started_event.wait(), timeout=2.0)

            cancel_res = await asyncio.to_thread(client.post, f"/agent/sessions/{sid}/cancel")
            assert cancel_res.status_code == 200
            assert cancel_res.json()["cancelled"] is True

            await asyncio.wait_for(task, timeout=2.0)
            done_evts = [d for name, d in collected if name == "turn_done"]
            assert done_evts and done_evts[0]["status"] == "cancelled"

            hist = client.get(f"/agent/sessions/{sid}/messages").json()
            asst_msg = hist["messages"][-1]
            assert asst_msg["status"] == "cancelled"
            assert "部分已生成" in asst_msg["content"]

            # Also verify orphaned 'streaming' rows + 'running' tool calls in SQLite heal to 'cancelled'
            now = main_module.now_iso()
            with main_module.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO agent_messages(
                        session_id, turn_id, role, content, citations_json, status, created_at
                    ) VALUES (?, 'orphaned-turn-1', 'assistant', '', '[]', 'streaming', ?)
                    """,
                    (sid, now),
                )
                msg_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
                conn.execute(
                    """
                    INSERT INTO agent_tool_calls(
                        session_id, message_id, turn_id, call_id, tool_name,
                        arguments_json, status, created_at
                    ) VALUES (?, ?, 'orphaned-turn-1', 'tc-orphan', 'read_paper_pages', '{}', 'running', ?)
                    """,
                    (sid, msg_id, now),
                )

            healed_hist = client.get(f"/agent/sessions/{sid}/messages").json()
            orphan_msg = next(m for m in healed_hist["messages"] if m["turnId"] == "orphaned-turn-1")
            assert orphan_msg["status"] == "cancelled"
            assert orphan_msg["toolCalls"][0]["status"] == "cancelled"

    asyncio.run(_run_cancel_scenario())


def test_database_uses_wal_mode_and_busy_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app.database import connect, init_db

    init_db()
    with connect() as conn:
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        busy_timeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])

    assert journal_mode == "wal"
    assert busy_timeout >= 30000


def test_stream_turn_pre_persistence_and_router_errors_emit_sse_error_event(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    import sqlite3
    from backend.app import main as main_module
    from backend.app.agent import router as router_module
    from backend.app.agent import runtime as runtime_module

    def boom_coverage(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(runtime_module, "_load_knowledge_coverage_hint", boom_coverage)

    with TestClient(main_module.app) as client:
        sess = client.post("/agent/sessions", json={"scopeType": "global"}).json()
        resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "e⊥re f向量首次提到是在论文的哪里"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        err_events = [data for name, data in events if name == "error"]
        assert err_events, f"Expected SSE error event, got: {events}"
        assert "database is locked" in err_events[0]["message"]

        # Also verify router.event_generator catches unexpected generator crashes cleanly
        async def broken_generator(**kwargs):
            if False:
                yield ("turn_start", {})
            raise RuntimeError("simulated router generator crash")

        monkeypatch.setattr(router_module, "run_agent_turn_stream", broken_generator)
        resp2 = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={"input": "触发路由层异常兜底"},
        )
        assert resp2.status_code == 200
        events2 = _parse_sse(resp2.text)
        err_events2 = [data for name, data in events2 if name == "error"]
        assert err_events2
        assert "simulated router generator crash" in err_events2[0]["message"]

