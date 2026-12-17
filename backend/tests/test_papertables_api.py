from __future__ import annotations

import asyncio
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


def test_search_external_papers_tool_reads_discovery_results_key(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.agent.tools import knowledge_tools
    from backend.app.agent.tools.registry import ToolContext

    async def fake_search_discovery(query: str, **kwargs):
        return {
            "query": query,
            "source": "arxiv",
            "total": 1,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2601.12345v1",
                    "title": "Unbind, Edit, Then Rebind: On Adaptive Editing for Composed Image Retrieval",
                    "authors": [{"name": "Xuhang Lou", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2601.12345v1",
                    "url": "https://arxiv.org/abs/2601.12345v1",
                    "pdfUrl": "https://arxiv.org/pdf/2601.12345v1",
                    "abstract": "Composed Image Retrieval with adaptive editing.",
                    "isOpenAccess": True,
                }
            ],
            "errors": [],
        }

    monkeypatch.setattr(knowledge_tools, "search_discovery", fake_search_discovery)

    ctx = ToolContext(
        session_id="s1",
        turn_id="t1",
        assistant_message_id=1,
        scope_type="global",
        scope_id=None,
        knowledge_mode_enabled=True,
        approval_mode="confirm",
    )
    res = asyncio.run(knowledge_tools._handle_search_external_papers(ctx, {"query": "composed image retrieval", "source": "arxiv"}))
    assert res.ok is True
    assert len(res.data) == 1
    assert res.data[0]["arxivId"] == "2601.12345v1"
    assert "Unbind, Edit, Then Rebind" in res.content


def test_papertable_pipeline_expands_dedupes_scores_and_persists_via_sse(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import discovery as discovery_module
    from backend.app import main as main_module
    from backend.app.agent import papertables as pt_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest

    searched_queries: list[str] = []

    async def fake_search_discovery(query: str, **kwargs):
        searched_queries.append(query)
        return {
            "query": query,
            "source": "auto",
            "total": 3,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2601.00011v1",
                    "title": "Unbind, Edit, Then Rebind: On Adaptive Editing for Composed Image Retrieval",
                    "authors": [{"name": "Xuhang Lou", "role": "author"}, {"name": "Jun Li", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2601.00011v1",
                    "venue": "cs.CV",
                    "abstract": "Composed Image Retrieval aims to retrieve target images via adaptive editing.",
                    "url": "https://arxiv.org/abs/2601.00011v1",
                    "pdfUrl": "https://arxiv.org/pdf/2601.00011v1",
                    "isOpenAccess": True,
                },
                # Duplicate same paper from OpenAlex with DOI & citation count
                {
                    "source": "openalex",
                    "externalId": "https://openalex.org/W999",
                    "title": "Unbind, Edit, Then Rebind: On Adaptive Editing for Composed Image Retrieval",
                    "authors": [{"name": "Xuhang Lou", "role": "author"}],
                    "year": "2026",
                    "doi": "10.48550/arxiv.2601.00011",
                    "citationCount": 7,
                    "isOpenAccess": True,
                },
                {
                    "source": "arxiv",
                    "externalId": "2602.00022v1",
                    "title": "CtrlCIR: Condition-Controlled Composed Image Retrieval",
                    "authors": [{"name": "Junyeong Jang", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2602.00022v1",
                    "venue": "cs.CV",
                    "abstract": "Uses explicit conditions to refine composed image retrieval.",
                    "url": "https://arxiv.org/abs/2602.00022v1",
                    "pdfUrl": "https://arxiv.org/pdf/2602.00022v1",
                    "isOpenAccess": True,
                },
                {
                    "source": "semantic_scholar",
                    "externalId": "s2-123",
                    "title": "Unrelated Graph Kernel Optimization",
                    "authors": [{"name": "Alice Bob", "role": "author"}],
                    "year": "2026",
                    "doi": "10.1000/unrelated",
                    "venue": "NeurIPS",
                    "abstract": "Purely theoretical graph kernels without images.",
                    "url": "https://example.org/unrelated",
                    "isOpenAccess": False,
                },
            ],
            "errors": [],
        }

    monkeypatch.setattr(discovery_module, "search_discovery", fake_search_discovery)
    monkeypatch.setattr(pt_module, "_is_llm_callable", lambda settings: True)

    async def fake_call_llm_json(llm_settings, sys_prompt: str, user_prompt: str):
        if "query planner" in sys_prompt:
            return {
                "expandedQueries": [
                    "Compositional Image Retrieval",
                    "Composed Image Retrieval",
                    "Image Retrieval with Text Edits",
                ],
                "tableName": "combined_compositional_image_retrieval_2026",
                "yearFrom": 2026,
                "yearTo": 2026,
                "targetCount": 10,
            }
        return [
            {"idx": 0, "score": 100, "tag": "Highly Relevant", "reasoning": "提出 REBIND 管线直接解决组合图像检索。"},
            {"idx": 1, "score": 96, "tag": "Highly Relevant", "reasoning": "通过显式条件控制改进参考图加文本检索。"},
            {"idx": 2, "score": 25, "tag": "Tangential", "reasoning": "仅讨论图核优化，与组合图像检索无关。"},
        ]

    monkeypatch.setattr(pt_module, "_call_llm_json", fake_call_llm_json)

    step_counter = {"n": 0}

    async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto", **kwargs):
        step_counter["n"] += 1
        if step_counter["n"] == 1:
            assert any(t["function"]["name"] == "search_and_rank_papers" for t in (tools or []))
            yield LLMTurnResult(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="tc_search_rank",
                        name="search_and_rank_papers",
                        arguments={"user_intent": "帮我找2026年组合图像检索相关的论文", "year_from": 2026, "year_to": 2026, "target_count": 10},
                        raw_arguments='{"user_intent": "帮我找2026年组合图像检索相关的论文"}',
                    )
                ],
                provider="test",
                model="mock-agent",
            )
            return

        yield LLMDeltaEvent(text="已完成检索，共筛选出 2 篇高度相关论文。")
        yield LLMTurnResult(
            content="已完成检索，共筛选出 2 篇高度相关论文。",
            tool_calls=[],
            provider="test",
            model="mock-agent",
        )

    monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)

    with TestClient(main_module.app) as client:
        sess = client.post("/agent/sessions", json={"scopeType": "global", "title": "CIR Search"}).json()
        resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={
                "input": "帮我找2026年组合图像检索相关的论文",
                "ephemeralContext": {"activeTab": "discovery"},
            },
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        event_names = [e[0] for e in events]

        assert "papertable_created" in event_names
        assert "suggestions" in event_names
        assert event_names[-1] == "turn_done"

        pt_event = next(data for name, data in events if name == "papertable_created")
        assert pt_event["name"] == "combined_compositional_image_retrieval_2026.papertable"
        # Low-relevance paper (score 25 < 55) filtered out while 2 high-relevance kept, and duplicate merged
        assert pt_event["rowCount"] == 2
        assert pt_event["rows"][0]["relevance"]["score"] == 100
        assert pt_event["rows"][0]["citationCount"] == 7  # merged from OpenAlex duplicate!
        assert pt_event["rows"][0]["pdfUrl"] == "https://arxiv.org/pdf/2601.00011v1"
        assert pt_event["queryMeta"]["funnel"]["dedupedTotal"] == 3
        assert len(searched_queries) == 3

        # Verify session messages hydrate papertables & suggestions
        hist = client.get(f"/agent/sessions/{sess['id']}/messages").json()
        asst_msg = hist["messages"][1]
        assert len(asst_msg["papertables"]) == 1
        assert asst_msg["papertables"][0]["id"] == pt_event["id"]
        assert len(asst_msg["suggestions"]) >= 1

        # Verify REST CRUD + row import + row delete + table delete
        list_res = client.get(f"/agent/sessions/{sess['id']}/papertables")
        assert list_res.status_code == 200
        assert list_res.json()["total"] == 1

        table_id = pt_event["id"]
        row_id = pt_event["rows"][0]["rowId"]

        imp_res = client.post(
            f"/agent/papertables/{table_id}/rows/{row_id}/import",
            json={"downloadPdf": False, "buildKnowledge": False},
        )
        assert imp_res.status_code == 200
        imp_data = imp_res.json()
        assert imp_data["importResult"]["created"] is True
        local_pid = imp_data["importResult"]["paper"]["id"]
        assert imp_data["papertable"]["rows"][0]["localPaperId"] == local_pid

        # Delete second row
        second_row_id = pt_event["rows"][1]["rowId"]
        del_row_res = client.delete(f"/agent/papertables/{table_id}/rows/{second_row_id}")
        assert del_row_res.status_code == 200
        assert del_row_res.json()["rowCount"] == 1

        # Patch name
        patch_res = client.patch(f"/agent/papertables/{table_id}", json={"name": "cir_refined_2026"})
        assert patch_res.status_code == 200
        assert patch_res.json()["name"] == "cir_refined_2026.papertable"

        # Delete papertable
        del_tbl_res = client.delete(f"/agent/papertables/{table_id}")
        assert del_tbl_res.status_code == 200
        assert client.get(f"/agent/papertables/{table_id}").status_code == 404


def test_papertable_pipeline_deterministic_fallback_without_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import discovery as discovery_module
    from backend.app.agent.papertables import run_search_and_rank_pipeline
    from backend.app.database import connect, init_db
    from backend.app.agent.sessions import create_session

    async def fake_search_discovery(query: str, **kwargs):
        return {
            "query": query,
            "source": "arxiv",
            "total": 2,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2603.00001v1",
                    "title": "Agentic RAG for Scientific Literature Discovery",
                    "authors": [{"name": "Ada Lovelace", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2603.00001v1",
                    "abstract": "Agentic RAG system for automated scientific literature discovery and filtering.",
                    "url": "https://arxiv.org/abs/2603.00001v1",
                    "pdfUrl": "https://arxiv.org/pdf/2603.00001v1",
                    "isOpenAccess": True,
                },
                {
                    "source": "arxiv",
                    "externalId": "2603.00002v1",
                    "title": "Literature Review Workflows Using Retrieval Models",
                    "authors": [{"name": "Grace Hopper", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2603.00002v1",
                    "abstract": "Discusses retrieval pipelines for literature reviews.",
                    "url": "https://arxiv.org/abs/2603.00002v1",
                    "pdfUrl": "https://arxiv.org/pdf/2603.00002v1",
                    "isOpenAccess": True,
                },
                {
                    "source": "arxiv",
                    "externalId": "2603.00003v1",
                    "title": "Quantum Lattice Simulations",
                    "authors": [{"name": "Max Planck", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2603.00003v1",
                    "abstract": "Numerical methods for lattice physics.",
                    "url": "https://arxiv.org/abs/2603.00003v1",
                    "pdfUrl": "https://arxiv.org/pdf/2603.00003v1",
                    "isOpenAccess": True,
                },
            ],
            "errors": [],
        }

    monkeypatch.setattr(discovery_module, "search_discovery", fake_search_discovery)

    init_db()
    with connect() as conn:
        sess = create_session(conn, scope_type="global", title="Fallback Test")

    pt = asyncio.run(
        run_search_and_rank_pipeline(
            conn_factory=connect,
            session_id=sess["id"],
            message_id=None,
            turn_id="t-fallback",
            user_intent="Agentic RAG literature discovery 2026",
            source="arxiv",
            year_from=2026,
            year_to=2026,
            target_count=10,
        )
    )
    assert pt["rowCount"] == 2
    assert pt["rows"][0]["title"] == "Agentic RAG for Scientific Literature Discovery"
    assert pt["rows"][0]["relevance"]["score"] > pt["rows"][1]["relevance"]["score"]
    assert all(r["title"] != "Quantum Lattice Simulations" for r in pt["rows"])


def test_papertable_add_columns_streaming_and_conversational_filter(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.agent import papertables as pt_module
    from backend.app.agent import runtime as runtime_module
    from backend.app.agent.llm_adapter import LLMDeltaEvent, LLMTurnResult, ToolCallRequest
    from backend.app.database import connect, init_db, now_iso
    from backend.app.agent.sessions import create_session

    init_db()
    now = now_iso()
    with connect() as conn:
        # Create a local paper with parsed sections to verify PDF-section-aware column extraction
        cur = conn.execute(
            """
            INSERT INTO papers(title, authors_json, year, arxiv_id, abstract, source, read_status, created_at, updated_at)
            VALUES (?, ?, '2026', '2601.00011v1', ?, 'arxiv', 'unread', ?, ?)
            """,
            (
                "Unbind, Edit, Then Rebind: On Adaptive Editing for Composed Image Retrieval",
                '[{"name":"Xuhang Lou","role":"author"}]',
                "Composed Image Retrieval with REBIND.",
                now,
                now,
            ),
        )
        local_pid = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO paper_sections(paper_id, title, level, section_order, page_start, page_end, text, source, created_at, updated_at)
            VALUES (?, 'Experiments', 1, 1, 5, 6, ?, 'heuristic', ?, ?)
            """,
            (
                local_pid,
                "Evaluated on Fashion-IQ and CIRR with Recall@10 = 51.4%.",
                now,
                now,
            ),
        )

        sess = create_session(conn, scope_type="global", title="Phase 3 Test")
        row1 = pt_module.candidate_to_papertable_row(
            {
                "source": "arxiv",
                "title": "Unbind, Edit, Then Rebind: On Adaptive Editing for Composed Image Retrieval",
                "authors": [{"name": "Xuhang Lou", "role": "author"}],
                "year": "2026",
                "arxiv_id": "2601.00011v1",
                "abstract": "Composed Image Retrieval with REBIND.",
                "pdfUrl": "https://arxiv.org/pdf/2601.00011v1",
                "_relevance": {"score": 98, "tag": "Highly Relevant", "reasoning": "REBIND"},
            }
        )
        row2 = pt_module.candidate_to_papertable_row(
            {
                "source": "openalex",
                "title": "Lightweight CIR Baseline Without PDF",
                "authors": [{"name": "Jane Doe", "role": "author"}],
                "year": "2025",
                "doi": "10.1000/lightcir",
                "abstract": "A lightweight baseline evaluated on CIRCO.",
                "_relevance": {"score": 78, "tag": "Moderately Relevant", "reasoning": "Baseline"},
            }
        )
        table = pt_module.create_papertable(
            conn,
            session_id=sess["id"],
            message_id=None,
            turn_id="t0",
            name="cir_test_2026",
            title="CIR Test",
            query_meta={"userIntent": "CIR"},
            rows=[row1, row2],
        )

    table_id = table["id"]
    monkeypatch.setattr(pt_module, "_is_llm_callable", lambda settings: True)
    seen_excerpts: list[str] = []

    async def fake_call_llm_json(llm_settings, sys_prompt: str, user_prompt: str):
        assert "Fashion-IQ" in user_prompt or "CIRCO" in user_prompt
        if "Fashion-IQ" in user_prompt:
            seen_excerpts.append(user_prompt)
        return [
            {
                "rowId": row1["rowId"],
                "cells": {
                    "method": "REBIND (Cayley transform + Partial Optimal Transport)",
                    "datasets": "Fashion-IQ, CIRR",
                },
            },
            {
                "rowId": row2["rowId"],
                "cells": {
                    "method": "Lightweight Baseline",
                    "datasets": "CIRCO",
                },
            },
        ]

    monkeypatch.setattr(pt_module, "_call_llm_json", fake_call_llm_json)

    # 1. Direct REST streaming endpoint for + Add columns
    with TestClient(main_module.app) as client:
        presets_res = client.get("/agent/papertables/columns/presets")
        assert presets_res.status_code == 200
        assert any(p["key"] == "method" for p in presets_res.json()["items"])

        col_resp = client.post(
            f"/agent/papertables/{table_id}/columns/stream",
            json={"columns": [{"key": "method", "label": "研究方法 (Method)"}, {"key": "datasets", "label": "使用数据集 (Datasets)"}]},
        )
        assert col_resp.status_code == 200
        col_events = _parse_sse(col_resp.text)
        col_event_names = [e[0] for e in col_events]
        assert "papertable_updated" in col_event_names
        assert "papertable_cell_delta" in col_event_names
        assert col_event_names[-1] == "done"
        assert len(seen_excerpts) >= 1  # Confirmed local paper_sections excerpt reached extractor!

        loaded = client.get(f"/agent/papertables/{table_id}").json()
        assert len(loaded["columns"]) == 5  # 3 builtin + 2 custom
        assert loaded["rows"][0]["customCells"]["datasets"]["value"] == "Fashion-IQ, CIRR"
        assert loaded["rows"][0]["customCells"]["datasets"]["status"] == "ready"

        # 2. Conversational Agent turn: add code column + filter min_score >= 90
        turn_step = {"n": 0}

        async def fake_stream_llm_turn(settings, messages, tools=None, tool_mode="auto", **kwargs):
            turn_step["n"] += 1
            if turn_step["n"] == 1:
                tool_names = [t["function"]["name"] for t in (tools or [])]
                assert "add_papertable_columns" in tool_names
                assert "filter_papertable" in tool_names
                yield LLMTurnResult(
                    content="",
                    tool_calls=[
                        ToolCallRequest(
                            id="tc_filter",
                            name="filter_papertable",
                            arguments={"min_score": 90, "require_pdf": True},
                            raw_arguments='{"min_score": 90, "require_pdf": true}',
                        )
                    ],
                    provider="test",
                    model="mock-agent",
                )
                return
            yield LLMDeltaEvent(text="已过滤，保留评分 >= 90 且提供 PDF 的 1 篇论文。")
            yield LLMTurnResult(
                content="已过滤，保留评分 >= 90 且提供 PDF 的 1 篇论文。",
                tool_calls=[],
                provider="test",
                model="mock-agent",
            )

        monkeypatch.setattr(runtime_module, "stream_llm_turn", fake_stream_llm_turn)

        turn_resp = client.post(
            f"/agent/sessions/{sess['id']}/turns/stream",
            json={
                "input": "把评分低于 90 且没有 PDF 的删掉",
                "ephemeralContext": {"activeTab": "discovery", "activePapertableId": table_id},
            },
        )
        assert turn_resp.status_code == 200
        turn_events = _parse_sse(turn_resp.text)
        assert any(name == "papertable_updated" and data["rowCount"] == 1 for name, data in turn_events)

        # 3. Verify custom column deletion works cleanly
        del_col = client.delete(f"/agent/papertables/{table_id}/columns/datasets")
        assert del_col.status_code == 200
        assert all(c["key"] != "datasets" for c in del_col.json()["columns"])
        assert "datasets" not in del_col.json()["rows"][0]["customCells"]


def test_papertable_hydrates_arxiv_pdf_url_for_openalex_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.agent import papertables as pt_module
    from backend.app.database import connect, init_db
    from backend.app import main as main_module

    row = pt_module.candidate_to_papertable_row(
        {
            "source": "openalex",
            "externalId": "https://openalex.org/W3126337491",
            "title": "Scaling Up Visual and Vision-Language Representation Learning With Noisy Text Supervision",
            "authors": [{"name": "Chao Jia", "role": "author"}],
            "year": "2021",
            "doi": "10.48550/arxiv.2102.05918",
            "arxiv_id": "2102.05918",
            "pdfUrl": None,
            "isOpenAccess": True,
        }
    )
    assert row["arxivId"] == "2102.05918"
    assert row["pdfUrl"] == "https://arxiv.org/pdf/2102.05918"
    assert row["pdfUrls"] == ["https://arxiv.org/pdf/2102.05918"]

    # Also verify historical saved rows with pdfUrl=None are hydrated on read
    init_db()
    with TestClient(main_module.app) as client:
        sess = client.post("/agent/sessions", json={"title": "Legacy OpenAlex Row"}).json()
    legacy_row = {**row, "pdfUrl": None, "pdfUrls": []}
    with connect() as conn:
        saved = pt_module.create_papertable(
            conn,
            session_id=sess["id"],
            message_id=None,
            turn_id=None,
            name="legacy_openalex",
            title="Legacy OpenAlex",
            rows=[legacy_row],
            query_meta={},
            suggestions=[],
        )
        loaded = pt_module.get_papertable(conn, saved["id"])

    assert loaded["rows"][0]["pdfUrl"] == "https://arxiv.org/pdf/2102.05918"
    candidate = pt_module.papertable_row_to_discovery_candidate(legacy_row)
    assert candidate["pdfUrl"] == "https://arxiv.org/pdf/2102.05918"
