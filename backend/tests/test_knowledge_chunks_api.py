from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _create_paper(conn, title: str) -> int:
    from backend.app.database import json_dump, now_iso

    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO papers(
            title, authors_json, year, doi, arxiv_id, venue, abstract,
            source, external_key, zotero_key, read_status, created_at, updated_at
        ) VALUES(?, ?, '2026', NULL, NULL, 'TestConf', ?, 'local', NULL, NULL, 'unread', ?, ?)
        """,
        (title, json_dump([{"name": "Ada Lovelace", "role": "author"}]), f"Abstract for {title} retrieval", now, now),
    )
    return int(cursor.lastrowid)


def _add_full_sources(conn, paper_id: int, keyword: str = "retrieval") -> dict[str, int]:
    from backend.app.database import now_iso

    now = now_iso()
    file_cursor = conn.execute(
        """
        INSERT INTO paper_files(
            paper_id, path, original_name, mime_type, file_hash, page_count,
            source, parse_status, parsed_text, created_at, updated_at
        ) VALUES(?, ?, ?, 'application/pdf', ?, 4, 'local', 'parsed', ?, ?, ?)
        """,
        (
            paper_id,
            f"/tmp/paper-{paper_id}.pdf",
            f"paper-{paper_id}.pdf",
            f"hash-{paper_id}",
            f"Parsed PDF text contains {keyword} evidence and experimental details.",
            now,
            now,
        ),
    )
    file_id = int(file_cursor.lastrowid)
    section_cursor = conn.execute(
        """
        INSERT INTO paper_sections(
            paper_id, file_id, title, level, section_order, page_start, page_end,
            text, source, created_at, updated_at
        ) VALUES(?, ?, 'Method', 1, 1, 2, 3, ?, 'heuristic', ?, ?)
        """,
        (paper_id, file_id, f"Section text discusses {keyword} architecture.", now, now),
    )
    annotation_cursor = conn.execute(
        """
        INSERT INTO annotations(
            paper_id, file_id, text, translation, note, page_number, color,
            position_json, source, external_key, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, 2, '#facc15', NULL, 'local', NULL, ?, ?)
        """,
        (paper_id, file_id, f"Highlighted {keyword} passage", f"{keyword} ??", f"note about {keyword}", now, now),
    )
    report_cursor = conn.execute(
        """
        INSERT INTO reading_reports(
            paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at
        ) VALUES(?, 'reading_report', ?, 'manual', NULL, 'draft', NULL, ?, ?)
        """,
        (paper_id, f"Report draft summarizes {keyword} limitations and contributions.", now, now),
    )
    return {
        "file_id": file_id,
        "section_id": int(section_cursor.lastrowid),
        "annotation_id": int(annotation_cursor.lastrowid),
        "report_id": int(report_cursor.lastrowid),
    }


def _chunk_count(conn) -> int:
    row = conn.execute("SELECT COUNT(*) AS count FROM knowledge_chunks").fetchone()
    return int(row["count"] or 0)


def test_knowledge_chunks_rebuild_creates_all_sources_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Chunk Coverage Paper")
            _add_full_sources(conn, paper_id)

        response = client.post("/knowledge/chunks/rebuild")
        assert response.status_code == 200
        data = response.json()
        assert data["rebuilt"] is True
        assert data["stale"] is False
        assert data["chunks"] >= 5
        for source_type in ["metadata", "text", "section", "annotation", "report"]:
            assert data["byType"][source_type] >= 1

        with connect() as conn:
            first_count = _chunk_count(conn)
            duplicate_check = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       COUNT(DISTINCT paper_id || ':' || source_type || ':' || source_id || ':' || chunk_index) AS unique_count
                FROM knowledge_chunks
                """
            ).fetchone()
            assert int(duplicate_check["total"]) == int(duplicate_check["unique_count"])

        second = client.post("/knowledge/chunks/rebuild")
        assert second.status_code == 200
        assert second.json()["chunks"] == first_count
        with connect() as conn:
            assert _chunk_count(conn) == first_count

        status = client.get("/knowledge/chunks/status")
        assert status.status_code == 200
        assert status.json()["stale"] is False


def test_list_knowledge_chunks_supports_filters_and_navigation_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Chunk Browser Paper")
            ids = _add_full_sources(conn, paper_id, "browser")

        rebuild = client.post("/knowledge/chunks/rebuild")
        assert rebuild.status_code == 200

        response = client.get("/knowledge/chunks", params={"sourceType": "section", "query": "architecture", "limit": 5})
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["limit"] == 5
        assert data["status"]["chunks"] >= 5
        assert len(data["items"]) == 1
        item = data["items"][0]
        assert item["paperId"] == paper_id
        assert item["paperTitle"] == "Chunk Browser Paper"
        assert item["sourceType"] == "section"
        assert item["sourceId"] == ids["section_id"]
        assert item["fileId"] == ids["file_id"]
        assert item["pageNumber"] == 2
        assert item["title"] == "Method"
        assert "browser architecture" in item["content"]
        assert item["metadata"]["pageEnd"] == 3

        text_response = client.get("/knowledge/chunks", params={"paperId": paper_id, "sourceType": "text", "query": "experimental"})
        assert text_response.status_code == 200
        text_data = text_response.json()
        assert text_data["total"] >= 1
        assert all(chunk["sourceType"] == "text" for chunk in text_data["items"])
        assert all(chunk["paperId"] == paper_id for chunk in text_data["items"])

        limited = client.get("/knowledge/chunks", params={"limit": 2})
        assert limited.status_code == 200
        assert limited.json()["limit"] == 2
        assert len(limited.json()["items"]) == 2


def test_search_knowledge_chunks_scores_evidence_and_respects_source_type(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Evidence Retrieval Paper")
            ids = _add_full_sources(conn, paper_id, "evidence")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200

        missing = client.post("/knowledge/chunks/search", json={"query": "   "})
        assert missing.status_code == 400

        response = client.post("/knowledge/chunks/search", json={"query": "evidence architecture", "sourceType": "section", "limit": 5})
        assert response.status_code == 200
        data = response.json()
        assert data["query"] == "evidence architecture"
        assert data["total"] == 1
        assert data["items"][0]["sourceType"] == "section"
        assert data["items"][0]["sourceId"] == ids["section_id"]
        assert data["items"][0]["score"] > 0
        assert "evidence architecture" in data["items"][0]["snippet"]

        annotation_response = client.post("/knowledge/chunks/search", json={"query": "note about evidence", "sourceType": "annotation"})
        assert annotation_response.status_code == 200
        annotation_data = annotation_response.json()
        assert annotation_data["total"] == 1
        assert annotation_data["items"][0]["sourceType"] == "annotation"
        assert annotation_data["items"][0]["sourceId"] == ids["annotation_id"]
        assert annotation_data["items"][0]["paperId"] == paper_id


def test_knowledge_embedding_status_tracks_ready_missing_and_stale_chunks(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, json_dump, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Embedding Status Paper")
            _add_full_sources(conn, paper_id, "embedding")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        empty_status = client.get("/knowledge/embeddings/status")
        assert empty_status.status_code == 200
        empty_data = empty_status.json()
        assert empty_data["configured"] is False
        assert "Base URL 或 API Key" in empty_data["configurationError"]
        assert empty_data["chunks"] >= 1
        assert empty_data["embedded"] == 0
        assert empty_data["pending"] == empty_data["chunks"]
        assert empty_data["stale"] is True

        with connect() as conn:
            first_chunk = conn.execute("SELECT id, content_hash FROM knowledge_chunks ORDER BY id LIMIT 1").fetchone()
            now = now_iso()
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_json, content_hash,
                    status, error, created_at, updated_at
                ) VALUES(?, 'openai_compatible', 'text-embedding-3-small', 1536, ?, ?, 'ready', NULL, ?, ?)
                """,
                (first_chunk["id"], json_dump([0.1, 0.2]), first_chunk["content_hash"], now, now),
            )

        partial_status = client.get("/knowledge/embeddings/status")
        assert partial_status.status_code == 200
        partial_data = partial_status.json()
        assert partial_data["embedded"] == 1
        assert partial_data["pending"] == partial_data["chunks"] - 1

        with connect() as conn:
            first_chunk = conn.execute("SELECT id FROM knowledge_chunks ORDER BY id LIMIT 1").fetchone()
            conn.execute("UPDATE knowledge_embeddings SET content_hash = 'old-hash' WHERE chunk_id = ?", (first_chunk["id"],))

        stale_status = client.get("/knowledge/embeddings/status")
        assert stale_status.status_code == 200
        stale_data = stale_status.json()
        assert stale_data["embedded"] == 0
        assert stale_data["staleEmbeddings"] == 1
        assert stale_data["stale"] is True


def test_knowledge_embedding_status_returns_failed_samples(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Embedding Failure Paper")
            _add_full_sources(conn, paper_id, "failure")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200

        with connect() as conn:
            first_chunk = conn.execute("SELECT id, content_hash FROM knowledge_chunks ORDER BY id LIMIT 1").fetchone()
            now = now_iso()
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_json, content_hash,
                    status, error, created_at, updated_at
                ) VALUES(?, 'openai_compatible', 'text-embedding-3-small', 1536, NULL, ?, 'failed', ?, ?, ?)
                """,
                (first_chunk["id"], first_chunk["content_hash"], "Embedding API failed: HTTP 401 sk-123456789secretTOKEN", now, now),
            )

        response = client.get("/knowledge/embeddings/status")
        assert response.status_code == 200
        body = response.json()
        assert body["failed"] == 1
        assert len(body["failedSamples"]) == 1
        sample = body["failedSamples"][0]
        assert sample["paperTitle"] == "Embedding Failure Paper"
        assert sample["chunkId"] == first_chunk["id"]
        assert "sk-***" in sample["error"]
        assert "sk-123456789secretTOKEN" not in sample["error"]


def test_rebuild_knowledge_embeddings_generates_missing_vectors_once(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app import main as main_module

    captured: dict[str, object] = {"calls": 0}

    async def fake_embedding_vectors(settings, inputs):
        captured["calls"] = int(captured["calls"]) + 1
        captured["settings"] = settings
        captured["inputs"] = inputs
        return [[0.1, 0.2, 0.3] for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embedding_vectors)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Embedding Rebuild Paper")
            _add_full_sources(conn, paper_id, "vector")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "mock-embed",
                "embeddingDimension": 3,
                "embeddingBatchSize": 4,
            },
        )
        assert saved.status_code == 200

        response = client.post("/knowledge/embeddings/rebuild", json={"limit": 3})
        assert response.status_code == 200
        data = response.json()
        assert data["generated"] == 3
        assert data["failed"] == 0
        assert data["requested"] == 3
        assert data["totalCandidates"] == data["status"]["chunks"]
        assert data["remaining"] == data["status"]["chunks"] - 3
        assert data["skipped"] == data["remaining"]
        assert data["status"]["embedded"] == 3
        assert captured["settings"]["embeddingModel"] == "mock-embed"
        assert len(captured["inputs"]) == 3

        with connect() as conn:
            rows = conn.execute("SELECT vector_json, status, dimension FROM knowledge_embeddings").fetchall()
            assert len(rows) == 3
            assert {row["status"] for row in rows} == {"ready"}
            assert {row["dimension"] for row in rows} == {3}

        repeated = client.post("/knowledge/embeddings/rebuild", json={"limit": 500})
        assert repeated.status_code == 200
        assert repeated.json()["generated"] == data["status"]["chunks"] - 3
        assert repeated.json()["remaining"] == 0
        assert int(captured["calls"]) == 2

        no_more = client.post("/knowledge/embeddings/rebuild", json={"limit": 500})
        assert no_more.status_code == 200
        assert no_more.json()["generated"] == 0
        assert no_more.json()["totalCandidates"] == 0
        assert no_more.json()["remaining"] == 0
        assert int(captured["calls"]) == 2


def test_local_embedding_rebuild_and_semantic_search_without_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Local Embedding Paper")
            _add_full_sources(conn, paper_id, "localneedle")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "local",
                "embeddingModel": "local-hash",
                "embeddingDimension": 64,
            },
        )
        assert saved.status_code == 200

        rebuild = client.post("/knowledge/embeddings/rebuild", json={"limit": 100})
        assert rebuild.status_code == 200
        data = rebuild.json()
        assert data["failed"] == 0
        assert data["generated"] == data["status"]["chunks"]
        assert data["status"]["provider"] == "local"
        assert data["status"]["embedded"] == data["status"]["chunks"]
        assert data["status"]["apiKeySet"] is False

        response = client.post("/knowledge/embeddings/search", json={"query": "localneedle architecture", "limit": 5})
        assert response.status_code == 200
        body = response.json()
        assert body["embedding"]["provider"] == "local"
        assert body["total"] >= 1
        assert body["items"][0]["paperId"] == paper_id
        assert body["items"][0]["semanticScore"] > 0


def test_semantic_search_knowledge_embeddings_ranks_ready_vectors(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, json_dump, now_iso
    from backend.app import main as main_module

    async def fake_embedding_vectors(settings, inputs):
        vectors = []
        for value in inputs:
            text = value.casefold()
            if "architecture" in text:
                vectors.append([1.0, 0.0])
            elif "note" in text:
                vectors.append([0.0, 1.0])
            else:
                vectors.append([0.6, 0.4])
        return vectors

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embedding_vectors)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Semantic Search Paper")
            ids = _add_full_sources(conn, paper_id, "architecture")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "mock-semantic",
                "embeddingDimension": 2,
            },
        )
        assert saved.status_code == 200

        with connect() as conn:
            rows = conn.execute("SELECT id, source_type, content_hash FROM knowledge_chunks ORDER BY id").fetchall()
            now = now_iso()
            for row in rows:
                vector = [1.0, 0.0] if row["source_type"] == "section" else [0.0, 1.0]
                conn.execute(
                    """
                    INSERT INTO knowledge_embeddings(
                        chunk_id, provider, model, dimension, vector_json, content_hash,
                        status, error, created_at, updated_at
                    ) VALUES(?, 'openai_compatible', 'mock-semantic', 2, ?, ?, 'ready', NULL, ?, ?)
                    """,
                    (row["id"], json_dump(vector), row["content_hash"], now, now),
                )

        missing = client.post("/knowledge/embeddings/search", json={"query": "   "})
        assert missing.status_code == 400

        response = client.post("/knowledge/embeddings/search", json={"query": "architecture retrieval", "limit": 5})
        assert response.status_code == 200
        data = response.json()
        assert data["query"] == "architecture retrieval"
        assert data["total"] >= 1
        assert data["embedding"]["embedded"] == len(rows)
        assert data["items"][0]["sourceType"] == "section"
        assert data["items"][0]["sourceId"] == ids["section_id"]
        assert data["items"][0]["semanticScore"] == 1
        assert data["items"][0]["score"] == 1000

        filtered = client.post("/knowledge/embeddings/search", json={"query": "note evidence", "sourceType": "annotation"})
        assert filtered.status_code == 200
        filtered_data = filtered.json()
        assert filtered_data["total"] >= 1
        assert all(item["sourceType"] == "annotation" for item in filtered_data["items"])
        assert filtered_data["items"][0]["sourceId"] == ids["annotation_id"]


def test_hybrid_search_combines_keyword_and_semantic_results(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, json_dump, now_iso
    from backend.app import main as main_module

    async def fake_embedding_vectors(settings, inputs):
        return [[1.0, 0.0] for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embedding_vectors)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Hybrid Search Paper")
            ids = _add_full_sources(conn, paper_id, "hybrid")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "mock-hybrid",
                "embeddingDimension": 2,
            },
        ).status_code == 200
        with connect() as conn:
            section_chunk = conn.execute("SELECT id, content_hash FROM knowledge_chunks WHERE source_type = 'section' LIMIT 1").fetchone()
            now = now_iso()
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_json, content_hash,
                    status, error, created_at, updated_at
                ) VALUES(?, 'openai_compatible', 'mock-hybrid', 2, ?, ?, 'ready', NULL, ?, ?)
                """,
                (section_chunk["id"], json_dump([1.0, 0.0]), section_chunk["content_hash"], now, now),
            )

        missing = client.post("/knowledge/hybrid-search", json={"query": "   "})
        assert missing.status_code == 400

        response = client.post("/knowledge/hybrid-search", json={"query": "hybrid architecture", "limit": 5})
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert data["items"][0]["sourceType"] == "section"
        assert data["items"][0]["sourceId"] == ids["section_id"]
        assert data["items"][0]["semanticScore"] == 1
        assert data["items"][0]["keywordScore"] > 0
        assert data["items"][0]["hybridScore"] > 0


def test_hybrid_search_falls_back_to_keyword_when_semantic_unavailable(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Keyword Fallback Paper")
            _add_full_sources(conn, paper_id, "fallback")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "disabled",
                "embeddingModel": "disabled",
            },
        ).status_code == 200
        response = client.post("/knowledge/hybrid-search", json={"query": "fallback architecture", "limit": 5})
        assert response.status_code == 200
        data = response.json()
        assert data["semanticWarning"]
        assert data["total"] >= 1
        assert any(item["keywordScore"] > 0 for item in data["items"])


def test_knowledge_base_question_uses_hybrid_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app import main as main_module

    captured: dict[str, object] = {}

    async def fake_chat(settings, messages):
        captured["messages"] = messages
        return "本地知识库证据表明 hybrid architecture 是相关主题。[证据 1]", "test", "kb-model"

    async def fake_embedding_vectors(settings, inputs):
        return [[1.0, 0.0] for _ in inputs]

    monkeypatch.setattr(main_module, "chat", fake_chat)
    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embedding_vectors)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Knowledge QA Paper")
            _add_full_sources(conn, paper_id, "hybrid")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "disabled",
                "embeddingModel": "disabled",
            },
        ).status_code == 200

        missing = client.post("/knowledge/ask", json={"question": "   "})
        assert missing.status_code == 400

        response = client.post("/knowledge/ask", json={"question": "hybrid architecture 有哪些证据？", "limit": 5})

    assert response.status_code == 200
    data = response.json()
    assert data["answer"].startswith("本地知识库证据表明")
    assert data["provider"] == "test"
    assert data["model"] == "kb-model"
    assert data["stats"]["evidence"] >= 1
    assert data["stats"]["papers"] == 1
    assert data["evidence"][0]["paperTitle"] == "Knowledge QA Paper"
    assert data["citations"][0]["paperTitle"] == "Knowledge QA Paper"
    assert data["citations"][0]["key"].startswith("K1-P")
    assert data["citations"][0]["chunkId"] == data["evidence"][0]["id"]
    assert data["citations"][0]["paperId"] == data["evidence"][0]["paperId"]
    assert data["citations"][0]["sourceLabel"]
    assert data["materialStatus"]["level"] == "limited"
    assert "证据覆盖较窄" in data["materialStatus"]["message"]
    messages = captured["messages"]
    assert "hybrid architecture 有哪些证据？" in messages[1]["content"]
    assert "本地知识库证据" in messages[1]["content"]
    assert "材料充分性" in messages[1]["content"]
    assert "引用来源" in messages[1]["content"]
    assert "Knowledge QA Paper" in messages[1]["content"]
    assert "证据 1" in messages[1]["content"]


def test_knowledge_base_question_returns_local_insufficient_answer_without_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    async def fake_chat(settings, messages):
        raise AssertionError("chat should not be called without retrieved evidence")

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        response = client.post("/knowledge/ask", json={"question": "这个空知识库里有什么证据？", "limit": 5})

    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["model"] == "evidence-gate"
    assert data["answer"].startswith("证据不足")
    assert data["evidence"] == []
    assert data["citations"] == []
    assert data["materialStatus"]["level"] == "insufficient"
    assert data["stats"]["evidence"] == 0


def test_knowledge_chunks_status_becomes_stale_after_source_change(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Chunk Stale Paper")
            ids = _add_full_sources(conn, paper_id)

        assert client.post("/knowledge/chunks/rebuild").json()["stale"] is False
        assert client.get("/knowledge/chunks/status").json()["stale"] is False

        with connect() as conn:
            conn.execute(
                "UPDATE annotations SET note = ?, updated_at = ? WHERE id = ?",
                ("changed note that should stale chunk signature", now_iso(), ids["annotation_id"]),
            )

        stale_status = client.get("/knowledge/chunks/status")
        assert stale_status.status_code == 200
        assert stale_status.json()["stale"] is True


def test_rebuild_single_paper_only_replaces_that_papers_chunks(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_a = _create_paper(conn, "Paper A")
            paper_b = _create_paper(conn, "Paper B")
            _add_full_sources(conn, paper_a, "alpha")
            _add_full_sources(conn, paper_b, "beta")

        full = client.post("/knowledge/chunks/rebuild")
        assert full.status_code == 200

        with connect() as conn:
            b_before = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, paper_id, source_type, source_id, chunk_index, content_hash
                    FROM knowledge_chunks
                    WHERE paper_id = ?
                    ORDER BY id
                    """,
                    (paper_b,),
                ).fetchall()
            ]
            now = now_iso()
            conn.execute(
                """
                INSERT INTO annotations(
                    paper_id, file_id, text, translation, note, page_number, color,
                    position_json, source, external_key, created_at, updated_at
                ) VALUES(?, NULL, 'new alpha annotation', NULL, '', 1, '#facc15', NULL, 'local', NULL, ?, ?)
                """,
                (paper_a, now, now),
            )

        response = client.post("/knowledge/chunks/rebuild-paper", json={"paperId": paper_a})
        assert response.status_code == 200
        data = response.json()
        assert data["rebuilt"] is True
        assert data["paperId"] == paper_a
        assert data["paperChunks"] >= 1

        with connect() as conn:
            b_after = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, paper_id, source_type, source_id, chunk_index, content_hash
                    FROM knowledge_chunks
                    WHERE paper_id = ?
                    ORDER BY id
                    """,
                    (paper_b,),
                ).fetchall()
            ]
            assert b_after == b_before
            a_annotation = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM knowledge_chunks
                WHERE paper_id = ? AND source_type = 'annotation' AND content LIKE '%new alpha%'
                """,
                (paper_a,),
            ).fetchone()
            assert int(a_annotation["count"] or 0) == 1

        missing = client.post("/knowledge/chunks/rebuild-paper", json={"paperId": 999999})
        assert missing.status_code == 404


def test_paper_knowledge_status_and_single_paper_embedding_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app import main as main_module

    async def fake_embedding_vectors(settings, inputs):
        return [[0.3, 0.4, 0.5] for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embedding_vectors)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_a = _create_paper(conn, "Scoped Paper A")
            paper_b = _create_paper(conn, "Scoped Paper B")
            _add_full_sources(conn, paper_a, "alpha scoped")
            _add_full_sources(conn, paper_b, "beta scoped")

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        saved = client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "mock-scoped-embed",
                "embeddingDimension": 3,
                "embeddingBatchSize": 10,
            },
        )
        assert saved.status_code == 200

        initial = client.get(f"/papers/{paper_a}/knowledge-status")
        assert initial.status_code == 200
        initial_data = initial.json()
        assert initial_data["paperId"] == paper_a
        assert initial_data["ready"] is True
        assert initial_data["canIndex"] is True
        assert initial_data["semanticReady"] is False
        assert initial_data["chunk"]["paperId"] == paper_a
        assert initial_data["chunk"]["chunks"] > 0
        assert initial_data["embedding"]["paperId"] == paper_a
        assert initial_data["embedding"]["pending"] == initial_data["chunk"]["chunks"]

        rebuilt = client.post("/knowledge/embeddings/rebuild", json={"paperId": paper_a, "limit": 500})
        assert rebuilt.status_code == 200
        assert rebuilt.json()["paperId"] == paper_a
        assert rebuilt.json()["generated"] == initial_data["chunk"]["chunks"]

        paper_a_status = client.get(f"/papers/{paper_a}/knowledge-status").json()
        paper_b_status = client.get(f"/papers/{paper_b}/knowledge-status").json()
        assert paper_a_status["semanticReady"] is True
        assert paper_a_status["embedding"]["embedded"] == paper_a_status["chunk"]["chunks"]
        assert paper_a_status["embedding"]["pending"] == 0
        assert paper_b_status["semanticReady"] is False
        assert paper_b_status["embedding"]["embedded"] == 0
        assert paper_b_status["embedding"]["pending"] == paper_b_status["chunk"]["chunks"]

        missing = client.get("/papers/999999/knowledge-status")
        assert missing.status_code == 404


def test_knowledge_chunks_skip_empty_text_and_split_long_text_with_page_estimates(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Long Text Chunk Paper")
            now = now_iso()
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/empty.pdf', 'empty.pdf', 'application/pdf', 'empty-hash', 2, 'local', 'parsed', '   ', ?, ?)
                """,
                (paper_id, now, now),
            )
            long_text = ("retrieval model evidence and chunk boundary. " * 120).strip()
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/long.pdf', 'long.pdf', 'application/pdf', 'long-hash', 6, 'local', 'parsed', ?, ?, ?)
                """,
                (paper_id, long_text, now, now),
            )

        response = client.post("/knowledge/chunks/rebuild")
        assert response.status_code == 200
        data = response.json()
        assert data["byType"]["text"] >= 2

        with connect() as conn:
            empty_chunks = conn.execute(
                "SELECT COUNT(*) AS count FROM knowledge_chunks WHERE source_type = 'text' AND title = 'empty.pdf'"
            ).fetchone()
            assert int(empty_chunks["count"] or 0) == 0
            rows = conn.execute(
                """
                SELECT page_number, metadata_json, LENGTH(content) AS content_length
                FROM knowledge_chunks
                WHERE source_type = 'text' AND title = 'long.pdf'
                ORDER BY chunk_index
                """
            ).fetchall()
            assert len(rows) >= 2
            assert all(1 <= int(row["page_number"]) <= 6 for row in rows)
            first_meta = json.loads(rows[0]["metadata_json"])
            assert first_meta["fileName"] == "long.pdf"
            assert first_meta["startChar"] == 0
            assert all(int(row["content_length"]) > 0 for row in rows)
