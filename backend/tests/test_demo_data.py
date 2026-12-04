from __future__ import annotations


def test_seed_demo_data_creates_acceptance_fixture_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect
    from backend.app.demo_data import seed_demo_data

    first = seed_demo_data(reset=True)
    second = seed_demo_data()

    assert first["papers"] == 3
    assert second["papers"] == 3
    assert first["candidates"] == 4
    assert second["candidates"] == 4
    assert second["knowledgeChunks"] >= 15

    with connect() as conn:
        papers = conn.execute("SELECT COUNT(*) AS count FROM papers WHERE source = 'demo-fixture'").fetchone()
        files = conn.execute("SELECT COUNT(*) AS count FROM paper_files WHERE source = 'demo-fixture'").fetchone()
        annotations = conn.execute("SELECT COUNT(*) AS count FROM annotations WHERE source = 'demo-fixture'").fetchone()
        chunks = conn.execute(
            """
            SELECT source_type, COUNT(*) AS count
            FROM knowledge_chunks kc
            JOIN papers p ON p.id = kc.paper_id
            WHERE p.source = 'demo-fixture'
            GROUP BY source_type
            """
        ).fetchall()
        topic = conn.execute("SELECT COUNT(*) AS count FROM research_topics WHERE name = 'Demo RAG 与论文发现验收主题'").fetchone()
        candidates = conn.execute("SELECT status, COUNT(*) AS count FROM discovery_candidates GROUP BY status").fetchall()

    assert int(papers["count"]) == 3
    assert int(files["count"]) == 3
    assert int(annotations["count"]) >= 5
    assert int(topic["count"]) == 1
    by_type = {row["source_type"]: int(row["count"]) for row in chunks}
    for source_type in ["metadata", "text", "section", "annotation", "report"]:
        assert by_type[source_type] >= 1
    by_status = {row["status"]: int(row["count"]) for row in candidates}
    assert by_status["new"] == 1
    assert by_status["saved"] == 1
    assert by_status["ignored"] == 1
    assert by_status["imported"] == 1
