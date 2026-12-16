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


def test_fresh_database_supports_library_search_immediately(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        response = client.get("/settings")

    assert response.status_code == 200
    assert response.json()["workspaceMode"] == "knowledge"


def test_existing_reading_setting_and_legacy_clients_use_unified_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect, upsert_setting

    main_module.init_db()
    with connect() as conn:
        _create_paper(conn)
        upsert_setting(conn, "workspace", {"workspaceMode": "reading"})

    with TestClient(main_module.app) as client:
        assert client.get("/settings").json()["workspaceMode"] == "knowledge"
        selected = client.put("/settings/workspace", json={"workspaceMode": "reading"})
        assert selected.json()["workspaceMode"] == "knowledge"
        saved = client.post("/settings/llm", json={"workspaceMode": "reading"})
        assert saved.json()["workspaceMode"] == "knowledge"
        assert client.get("/knowledge/chunks/status").status_code == 200
        assert client.get("/knowledge/embeddings/status").status_code == 200
        assert client.get("/knowledge/chunks").status_code == 200
        skills = client.get("/agent/skills").json()["items"]
        assert any(skill["slash"] == "/compare" and skill["eligibleInCurrentMode"] for skill in skills)

        summary = client.get("/knowledge/data-summary")
        assert summary.status_code == 200
        assert summary.json() == {"chunks": 0, "vectors": 0, "failedVectors": 0, "coveredPapers": 0}
        assert client.delete("/knowledge/index").status_code == 200


def test_pdf_parse_builds_sections_and_local_chunks_after_legacy_mode_request(tmp_path, monkeypatch):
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
        assert response.json()["knowledge"]["enabled"] is True

        sections = client.get(f"/papers/{paper_id}/sections").json()
        assert sections["total"] > 0
        with connect() as conn:
            assert conn.execute("SELECT parsed_text FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchone()["parsed_text"] == parsed_text
            assert conn.execute("SELECT COUNT(*) AS count FROM knowledge_chunks").fetchone()["count"] > 0
            assert conn.execute("SELECT COUNT(*) AS count FROM knowledge_embeddings").fetchone()["count"] == 0


def test_legacy_settings_preserve_index_and_cleanup_only_removes_knowledge_data(tmp_path, monkeypatch):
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


def test_paper_question_can_still_opt_out_of_semantic_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect

    async def fail_semantic_search(*args, **kwargs):
        raise AssertionError("explicit opt-out must not call semantic retrieval")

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
            json={"question": "这篇论文讲了什么？", "useSemanticEvidence": False},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "基础上下文回答"
    assert body["semanticEvidence"] == []
    assert body["semanticWarning"] is None
