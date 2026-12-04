from __future__ import annotations

from fastapi.testclient import TestClient


def test_paper_question_uses_paper_context_and_annotations(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "这篇论文的核心贡献是测试问答链路。", "test", "qa-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Question Target}, author={Ada Lovelace}, year={2026}, abstract={A test abstract.}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Question Target"}).json()[0]["id"]
        client.post(
            f"/papers/{paper_id}/annotations",
            json={"text": "important annotated passage", "note": "user evidence", "pageNumber": 2},
        )
        now = main_module.now_iso()
        with main_module.connect() as conn:
            file_cursor = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                )
                VALUES(?, ?, 'qa-structure.pdf', 'application/pdf', 4, 'local', 'parsed', 'full text fallback', ?, ?)
                """,
                (paper_id, str(tmp_path / "qa-structure.pdf"), now, now),
            )
            conn.execute(
                """
                INSERT INTO paper_sections(
                    paper_id, file_id, title, level, section_order, page_start, page_end,
                    text, source, created_at, updated_at
                ) VALUES(?, ?, 'Method', 1, 1, 2, 3, 'section-level method evidence', 'heuristic', ?, ?)
                """,
                (paper_id, int(file_cursor.lastrowid), now, now),
            )

        response = client.post(f"/papers/{paper_id}/ask", json={"question": "核心贡献是什么？"})

    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "这篇论文的核心贡献是测试问答链路。"
    assert data["provider"] == "test"
    assert data["model"] == "qa-model"
    assert data["stats"]["annotations"] == 1
    assert data["stats"]["sections"] == 1
    assert captured
    user_prompt = captured[0][1]["content"]
    assert "核心贡献是什么？" in user_prompt
    assert "Question Target" in user_prompt
    assert "A test abstract." in user_prompt
    assert "论文结构章节" in user_prompt
    assert "section-level method evidence" in user_prompt
    assert "important annotated passage" in user_prompt
    assert "user evidence" in user_prompt


def test_paper_question_can_use_semantic_knowledge_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import json_dump

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "语义证据显示方法章节最相关。", "test", "qa-model"

    async def fake_embedding_vectors(settings, inputs):
        return [[1.0, 0.0] for _ in inputs]

    monkeypatch.setattr(main_module, "chat", fake_chat)
    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embedding_vectors)

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Semantic QA Target}, author={Ada Lovelace}, year={2026}, abstract={A semantic qa abstract.}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Semantic QA Target"}).json()[0]["id"]
        now = main_module.now_iso()
        with main_module.connect() as conn:
            file_cursor = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                )
                VALUES(?, ?, 'semantic-qa.pdf', 'application/pdf', 4, 'local', 'parsed', 'semantic method architecture evidence', ?, ?)
                """,
                (paper_id, str(tmp_path / "semantic-qa.pdf"), now, now),
            )
            conn.execute(
                """
                INSERT INTO paper_sections(
                    paper_id, file_id, title, level, section_order, page_start, page_end,
                    text, source, created_at, updated_at
                ) VALUES(?, ?, 'Semantic Method', 1, 1, 2, 3, 'semantic evidence from method section', 'heuristic', ?, ?)
                """,
                (paper_id, int(file_cursor.lastrowid), now, now),
            )

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "mock-qa-embed",
                "embeddingDimension": 2,
            },
        ).status_code == 200
        with main_module.connect() as conn:
            chunk = conn.execute("SELECT id, content_hash FROM knowledge_chunks WHERE source_type = 'section' LIMIT 1").fetchone()
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_json, content_hash,
                    status, error, created_at, updated_at
                ) VALUES(?, 'openai_compatible', 'mock-qa-embed', 2, ?, ?, 'ready', NULL, ?, ?)
                """,
                (chunk["id"], json_dump([1.0, 0.0]), chunk["content_hash"], now, now),
            )

        response = client.post(f"/papers/{paper_id}/ask", json={"question": "方法证据是什么？", "useSemanticEvidence": True})

    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "语义证据显示方法章节最相关。"
    assert data["stats"]["semanticEvidence"] == 1
    assert data["semanticWarning"] is None
    assert data["semanticEvidence"][0]["sourceType"] == "section"
    assert data["semanticEvidence"][0]["semanticScore"] == 1
    assert captured
    user_prompt = captured[0][1]["content"]
    assert "语义检索证据" in user_prompt
    assert "semantic evidence from method section" in user_prompt
    assert "相似度：100%" in user_prompt


def test_paper_question_rejects_empty_question(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Empty Question Target}}"},
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Empty Question Target"}).json()[0]["id"]

        response = client.post(f"/papers/{paper_id}/ask", json={"question": "   "})

    assert response.status_code == 400


def test_paper_context_search_finds_metadata_text_and_annotations(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Search Target}, abstract={Retrieval augmented reading matters.}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Search Target"}).json()[0]["id"]
        now = main_module.now_iso()
        with main_module.connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, page_count, source,
                    parse_status, parsed_text, created_at, updated_at
                )
                VALUES(?, ?, ?, 'application/pdf', 1, 'local', 'parsed', ?, ?, ?)
                """,
                (
                    paper_id,
                    str(tmp_path / "paper.pdf"),
                    "paper.pdf",
                    "The method uses context search before retrieval augmented generation.",
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO paper_sections(
                    paper_id, file_id, title, level, section_order, page_start, page_end,
                    text, source, created_at, updated_at
                ) VALUES(?, (SELECT id FROM paper_files WHERE paper_id = ? LIMIT 1), 'Context Section', 1, 1, 3, 3, ?, 'heuristic', ?, ?)
                """,
                (paper_id, paper_id, "section evidence for context navigation", now, now),
            )
        client.post(
            f"/papers/{paper_id}/annotations",
            json={"text": "annotation evidence for context search", "note": "ask from evidence", "pageNumber": 4},
        )

        all_response = client.post(f"/papers/{paper_id}/context-search", json={"query": "context", "scope": "all"})
        annotation_response = client.post(
            f"/papers/{paper_id}/context-search",
            json={"query": "evidence", "scope": "annotations"},
        )
        empty_response = client.post(f"/papers/{paper_id}/context-search", json={"query": "   "})

    assert all_response.status_code == 200
    all_results = all_response.json()["results"]
    assert any(item["type"] == "text" and "context search" in item["snippet"] for item in all_results)
    assert any(item["type"] == "section" and item["pageNumber"] == 3 for item in all_results)
    assert any(item["type"] == "annotation" for item in all_results)
    assert annotation_response.status_code == 200
    assert annotation_response.json()["results"][0]["pageNumber"] == 4
    assert empty_response.status_code == 400
