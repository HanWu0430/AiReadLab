from __future__ import annotations

from fastapi.testclient import TestClient


def _create_paper(conn, title: str = "Workspace Mode Paper") -> int:
    from backend.app.database import now_iso

    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO papers(title, authors_json, source, read_status, created_at, updated_at)
        VALUES(?, '[]', 'local', 'unread', ?, ?)
        """,
        (title, now, now),
    )
    return int(cursor.lastrowid)


def test_fresh_database_requires_workspace_mode_selection(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        response = client.get("/settings")

    assert response.status_code == 200
    assert response.json()["workspaceMode"] is None


def test_existing_database_migrates_to_knowledge_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect, get_setting

    main_module.init_db()
    with connect() as conn:
        _create_paper(conn)

    with TestClient(main_module.app) as client:
        response = client.get("/settings")

    assert response.json()["workspaceMode"] == "knowledge"
    with connect() as conn:
        assert get_setting(conn, "workspace")["workspaceMode"] == "knowledge"


def test_workspace_mode_round_trips_through_both_settings_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        selected = client.put("/settings/workspace", json={"workspaceMode": "reading"})
        assert selected.status_code == 200
        assert client.get("/settings").json()["workspaceMode"] == "reading"

        saved = client.post("/settings/llm", json={"workspaceMode": "knowledge"})
        assert saved.status_code == 200
        assert saved.json()["workspaceMode"] == "knowledge"


def test_reading_mode_guards_knowledge_endpoints_but_allows_summary_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "reading"}).status_code == 200

        guarded = [
            client.get("/knowledge/chunks/status"),
            client.get("/knowledge/embeddings/status"),
            client.get("/knowledge/chunks"),
            client.post("/knowledge/chunks/rebuild"),
            client.post("/knowledge/chunks/search", json={"query": "test"}),
            client.post("/knowledge/ask", json={"question": "test"}),
        ]
        assert all(response.status_code == 409 for response in guarded)
        assert all("知识库研究" in response.json()["detail"] for response in guarded)

        summary = client.get("/knowledge/data-summary")
        assert summary.status_code == 200
        assert summary.json() == {"chunks": 0, "vectors": 0, "failedVectors": 0, "coveredPapers": 0}
        assert client.delete("/knowledge/index").status_code == 200


def test_reading_mode_pdf_parse_keeps_sections_without_building_knowledge(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect, now_iso

    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 test")
    parsed_text = "Abstract\nA short abstract.\n1 Introduction\nThe paper introduces a retrieval method.\n2 Method\nMethod details."
    monkeypatch.setattr(main_module, "inspect_pdf", lambda path: (3, parsed_text))

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "reading"}).status_code == 200
        with connect() as conn:
            paper_id = _create_paper(conn)
            now = now_iso()
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, source, parse_status,
                    parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'paper.pdf', 'application/pdf', 'local', 'pending', '', ?, ?)
                """,
                (paper_id, str(pdf_path), now, now),
            )

        response = client.post(f"/papers/{paper_id}/parse")
        assert response.status_code == 200
        assert response.json()["knowledge"]["enabled"] is False

        sections = client.get(f"/papers/{paper_id}/sections").json()
        assert sections["total"] > 0
        with connect() as conn:
            assert conn.execute("SELECT parsed_text FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchone()["parsed_text"] == parsed_text
            assert conn.execute("SELECT COUNT(*) AS count FROM knowledge_chunks").fetchone()["count"] == 0
            assert conn.execute("SELECT COUNT(*) AS count FROM knowledge_embeddings").fetchone()["count"] == 0


def test_mode_switch_preserves_index_and_cleanup_only_removes_knowledge_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect, json_dump, now_iso, upsert_setting

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn)
            now = now_iso()
            conn.execute(
                """
                INSERT INTO paper_sections(paper_id, title, level, section_order, text, source, created_at, updated_at)
                VALUES(?, 'Method', 1, 1, 'section text', 'heuristic', ?, ?)
                """,
                (paper_id, now, now),
            )
            conn.execute(
                """
                INSERT INTO annotations(paper_id, text, source, color, created_at, updated_at)
                VALUES(?, 'note', 'local', '#facc15', ?, ?)
                """,
                (paper_id, now, now),
            )
            conn.execute(
                """
                INSERT INTO reading_reports(paper_id, kind, content, status, created_at, updated_at)
                VALUES(?, 'pre_read', 'report', 'draft', ?, ?)
                """,
                (paper_id, now, now),
            )
            conn.execute(
                """
                INSERT INTO research_topics(name, created_at, updated_at)
                VALUES('Topic', ?, ?)
                """,
                (now, now),
            )
            chunk = conn.execute(
                """
                INSERT INTO knowledge_chunks(
                    paper_id, source_type, source_id, chunk_index, title, content,
                    content_hash, metadata_json, created_at, updated_at
                ) VALUES(?, 'metadata', ?, 0, 'Title', 'content', 'hash', '{}', ?, ?)
                """,
                (paper_id, paper_id, now, now),
            )
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_json, content_hash,
                    status, created_at, updated_at
                ) VALUES(?, 'local', 'test', 2, ?, 'hash', 'ready', ?, ?)
                """,
                (int(chunk.lastrowid), json_dump([0.1, 0.2]), now, now),
            )
            upsert_setting(conn, "knowledge_chunks_signature", "signature")

        assert client.put("/settings/workspace", json={"workspaceMode": "reading"}).status_code == 200
        assert client.get("/knowledge/data-summary").json()["chunks"] == 1
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        assert client.get("/knowledge/data-summary").json()["vectors"] == 1

        cleared = client.delete("/knowledge/index")
        assert cleared.status_code == 200
        assert cleared.json()["summary"]["chunks"] == 0
        with connect() as conn:
            for table in ("paper_sections", "annotations", "reading_reports", "research_topics"):
                assert conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"] == 1
            assert conn.execute("SELECT 1 FROM settings WHERE key = 'knowledge_chunks_signature'").fetchone() is None


def test_reading_mode_paper_question_ignores_semantic_evidence_request(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect

    async def fail_semantic_search(*args, **kwargs):
        raise AssertionError("reading mode must not call semantic retrieval")

    async def fake_chat(settings, messages):
        assert any("Workspace Mode Paper" in message.get("content", "") for message in messages)
        return "基础上下文回答", "test", "mock-model"

    monkeypatch.setattr(main_module, "_semantic_search_knowledge_embeddings", fail_semantic_search)
    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "reading"}).status_code == 200
        with connect() as conn:
            paper_id = _create_paper(conn)

        response = client.post(
            f"/papers/{paper_id}/ask",
            json={"question": "这篇论文讲了什么？", "useSemanticEvidence": True},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "基础上下文回答"
    assert body["semanticEvidence"] == []
    assert body["semanticWarning"] is None
