from __future__ import annotations

from fastapi.testclient import TestClient


def _create_paper(conn, title: str, keyword: str) -> int:
    from backend.app.database import json_dump, now_iso

    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO papers(
            title, authors_json, year, doi, arxiv_id, venue, abstract,
            source, external_key, zotero_key, read_status, created_at, updated_at
        ) VALUES(?, ?, '2026', NULL, NULL, 'TopicConf', ?, 'local', NULL, NULL, 'unread', ?, ?)
        """,
        (title, json_dump([{"name": "Ada Lovelace", "role": "author"}]), f"Abstract mentions {keyword}", now, now),
    )
    paper_id = int(cursor.lastrowid)
    file_cursor = conn.execute(
        """
        INSERT INTO paper_files(
            paper_id, path, original_name, mime_type, file_hash, page_count,
            source, parse_status, parsed_text, created_at, updated_at
        ) VALUES(?, ?, ?, 'application/pdf', ?, 3, 'local', 'parsed', ?, ?, ?)
        """,
        (
            paper_id,
            f"/tmp/topic-{paper_id}.pdf",
            f"topic-{paper_id}.pdf",
            f"topic-hash-{paper_id}",
            f"Parsed text contains {keyword} evidence for topic retrieval.",
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO paper_sections(
            paper_id, file_id, title, level, section_order, page_start, page_end,
            text, source, created_at, updated_at
        ) VALUES(?, ?, 'Topic Method', 1, 1, 1, 2, ?, 'heuristic', ?, ?)
        """,
        (paper_id, int(file_cursor.lastrowid), f"Section discusses {keyword} method details.", now, now),
    )
    return paper_id


def test_research_topic_crud_and_paper_membership(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_a = _create_paper(conn, "Topic Paper A", "retrieval")
            paper_b = _create_paper(conn, "Topic Paper B", "alignment")

        created = client.post(
            "/research-topics",
            json={"name": "RAG 评估", "description": "跟踪 RAG evaluation", "query": "retrieval evaluation", "color": "#345f9f"},
        )
        assert created.status_code == 200
        topic = created.json()
        assert topic["name"] == "RAG 评估"
        assert topic["paperCount"] == 0

        patched = client.patch(f"/research-topics/{topic['id']}", json={"description": "updated", "color": "#287a68"})
        assert patched.status_code == 200
        assert patched.json()["description"] == "updated"
        assert patched.json()["color"] == "#287a68"

        added = client.post(f"/research-topics/{topic['id']}/papers", json={"paperId": paper_a, "note": "核心论文"})
        assert added.status_code == 200
        assert added.json()["paperCount"] == 1
        assert added.json()["papers"][0]["topicNote"] == "核心论文"

        batch = client.post(f"/research-topics/{topic['id']}/papers/batch", json={"paperIds": [paper_a, paper_b, 9999]})
        assert batch.status_code == 200
        assert batch.json()["added"] == 2
        assert batch.json()["missing"] == [9999]
        assert batch.json()["topic"]["paperCount"] == 2

        listed = client.get("/research-topics")
        assert listed.status_code == 200
        assert listed.json()[0]["paperCount"] == 2
        assert listed.json()[0]["papersWithFiles"] == 2

        note = client.patch(f"/research-topics/{topic['id']}/papers/{paper_b}", json={"note": "补充对比"})
        assert note.status_code == 200
        notes = {paper["id"]: paper["topicNote"] for paper in note.json()["papers"]}
        assert notes[paper_b] == "补充对比"

        removed = client.delete(f"/research-topics/{topic['id']}/papers/{paper_a}")
        assert removed.status_code == 200
        detail = client.get(f"/research-topics/{topic['id']}")
        assert detail.status_code == 200
        assert detail.json()["paperCount"] == 1
        assert detail.json()["papers"][0]["id"] == paper_b


def test_research_topic_knowledge_search_is_scoped_to_topic(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            in_topic = _create_paper(conn, "In Topic Paper", "topicneedle")
            outside = _create_paper(conn, "Outside Paper", "topicneedle")

        created = client.post("/research-topics", json={"name": "Scoped Topic", "query": "topicneedle"})
        topic_id = created.json()["id"]
        assert client.post(f"/research-topics/{topic_id}/papers", json={"paperId": in_topic}).status_code == 200
        assert client.post("/knowledge/chunks/rebuild").status_code == 200

        response = client.post(
            f"/research-topics/{topic_id}/knowledge/search",
            json={"query": "topicneedle", "sourceType": "all", "limit": 20},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["topicId"] == topic_id
        assert data["total"] >= 1
        paper_ids = {item["paperId"] for item in data["items"]}
        assert in_topic in paper_ids
        assert outside not in paper_ids
        assert data["status"]["papers"] == 1


def test_research_topic_delete_cascades_members(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.main import app

    with TestClient(app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Delete Topic Paper", "delete")

        topic = client.post("/research-topics", json={"name": "Temporary Topic"}).json()
        assert client.post(f"/research-topics/{topic['id']}/papers", json={"paperId": paper_id}).status_code == 200
        deleted = client.delete(f"/research-topics/{topic['id']}")
        assert deleted.status_code == 200
        assert client.get(f"/research-topics/{topic['id']}").status_code == 404
        with connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM research_topic_papers WHERE topic_id = ?", (topic["id"],)).fetchone()
            assert int(row["count"] or 0) == 0


def test_research_topic_summary_save_and_generate(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "## 主题概览\n这是 mock 主题摘要。", "test", "topic-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _create_paper(conn, "Summary Topic Paper", "summaryneedle")

        topic = client.post("/research-topics", json={"name": "Summary Topic", "query": "summaryneedle"}).json()
        topic_id = topic["id"]
        assert client.post(f"/research-topics/{topic_id}/papers", json={"paperId": paper_id, "note": "关键材料"}).status_code == 200
        assert client.post("/knowledge/chunks/rebuild").status_code == 200

        saved = client.put(f"/research-topics/{topic_id}/summary", json={"content": "## 手动摘要\n待整理"})
        assert saved.status_code == 200
        assert saved.json()["summary"] == "## 手动摘要\n待整理"
        assert saved.json()["summaryProvider"] == "manual"

        generated = client.post(f"/research-topics/{topic_id}/summary/generate")
        assert generated.status_code == 200
        data = generated.json()
        assert data["summary"] == "## 主题概览\n这是 mock 主题摘要。"
        assert data["summaryProvider"] == "test"
        assert data["summaryModel"] == "topic-model"
        assert data["summaryUpdatedAt"]

    assert captured
    prompt = captured[0][1]["content"]
    assert "Summary Topic" in prompt
    assert "Summary Topic Paper" in prompt
    assert "summaryneedle" in prompt
    assert "关键材料" in prompt


def test_research_topic_question_uses_only_topic_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module
    from backend.app.database import connect

    captured: list[list[dict[str, str]]] = []

    async def fake_chat(settings, messages):
        captured.append(messages)
        return "主题证据显示 topic-answer 只来自主题内论文。", "test", "topic-qa-model"

    monkeypatch.setattr(main_module, "chat", fake_chat)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            in_topic = _create_paper(conn, "Topic QA Paper", "topic-answer")
            outside = _create_paper(conn, "Outside QA Paper", "topic-answer")

        topic = client.post("/research-topics", json={"name": "Topic QA", "description": "只看主题内论文"}).json()
        topic_id = topic["id"]
        assert client.post(f"/research-topics/{topic_id}/papers", json={"paperId": in_topic}).status_code == 200
        assert client.post("/knowledge/chunks/rebuild").status_code == 200

        response = client.post(f"/research-topics/{topic_id}/ask", json={"question": "topic-answer 有哪些证据？"})

    assert response.status_code == 200
    data = response.json()
    assert data["topicId"] == topic_id
    assert data["topicName"] == "Topic QA"
    assert data["answer"] == "主题证据显示 topic-answer 只来自主题内论文。"
    assert data["provider"] == "test"
    assert data["model"] == "topic-qa-model"
    assert data["stats"]["evidence"] >= 1
    paper_ids = {item["paperId"] for item in data["evidence"]}
    assert in_topic in paper_ids
    assert outside not in paper_ids
    assert data["citations"]
    assert captured
    prompt = captured[0][1]["content"]
    assert "研究主题：Topic QA" in prompt
    assert "Topic QA Paper" in prompt
    assert "Outside QA Paper" not in prompt


def test_research_topic_question_empty_topic_returns_local_insufficient_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    async def fail_chat(settings, messages):
        raise AssertionError("chat should not be called without topic evidence")

    monkeypatch.setattr(main_module, "chat", fail_chat)

    with TestClient(main_module.app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        topic = client.post("/research-topics", json={"name": "Empty QA Topic"}).json()
        response = client.post(f"/research-topics/{topic['id']}/ask", json={"question": "有什么结论？"})

    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "local"
    assert data["model"] == "evidence-gate"
    assert data["stats"]["evidence"] == 0
    assert "证据不足" in data["answer"]
