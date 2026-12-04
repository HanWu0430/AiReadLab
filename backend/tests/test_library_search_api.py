from __future__ import annotations

from fastapi.testclient import TestClient


def test_library_search_finds_metadata_text_annotations_and_reports(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "\n\n".join(
                    [
                        "@article{meta, title={Graph Retrieval Paper}, author={Ada Lovelace}, year={2026}, abstract={Graph retrieval metadata hit}}",
                        "@article{text, title={PDF Text Carrier}, author={Grace Hopper}, year={2025}}",
                        "@article{anno, title={Annotation Carrier}, author={Alan Turing}, year={2024}}",
                        "@article{report, title={Report Carrier}, author={Katherine Johnson}, year={2023}}",
                    ]
                ),
            },
        )
        assert imported.status_code == 200

        meta_id = client.get("/papers", params={"query": "Graph Retrieval Paper", "hasFile": "all"}).json()[0]["id"]
        text_id = client.get("/papers", params={"query": "PDF Text Carrier", "hasFile": "all"}).json()[0]["id"]
        anno_id = client.get("/papers", params={"query": "Annotation Carrier", "hasFile": "all"}).json()[0]["id"]
        report_id = client.get("/papers", params={"query": "Report Carrier", "hasFile": "all"}).json()[0]["id"]

        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'retrieval.pdf', 'application/pdf', 'hash-text', 3, 'local', 'parsed', ?, ?, ?)
                """,
                (text_id, str(tmp_path / "retrieval.pdf"), "This parsed PDF text contains neural retrieval evidence.", now, now),
            )
            section_file = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'sections.pdf', 'application/pdf', 'hash-section', 5, 'local', 'parsed', '', ?, ?)
                """,
                (text_id, str(tmp_path / "sections.pdf"), now, now),
            )
            conn.execute(
                """
                INSERT INTO paper_sections(
                    paper_id, file_id, title, level, section_order, page_start, page_end,
                    text, source, created_at, updated_at
                ) VALUES(?, ?, 'Retrieval Architecture', 1, 1, 2, 3, ?, 'heuristic', ?, ?)
                """,
                (text_id, int(section_file.lastrowid), "Section text explains retrieval architecture evidence.", now, now),
            )
            conn.execute(
                """
                INSERT INTO annotations(
                    paper_id, file_id, text, translation, note, page_number, color,
                    source, external_key, created_at, updated_at
                ) VALUES(?, NULL, ?, NULL, ?, 2, '#facc15', 'local', NULL, ?, ?)
                """,
                (anno_id, "Highlighted passage", "my annotation mentions neural retrieval", now, now),
            )
            conn.execute(
                """
                INSERT INTO reading_reports(
                    paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at
                ) VALUES(?, 'reading_report', ?, 'manual', NULL, 'draft', NULL, ?, ?)
                """,
                (report_id, "Reading report says retrieval limitations remain important.", now, now),
            )

        response = client.post("/library/search", json={"query": "retrieval", "scope": "all", "limit": 20})
        assert response.status_code == 200
        data = response.json()
        assert data["query"] == "retrieval"
        assert data["scope"] == "all"

        by_type = {item["type"]: item for item in data["results"]}
        assert by_type["metadata"]["paperId"] == meta_id
        assert by_type["text"]["paperId"] == text_id
        assert by_type["section"]["paperId"] == text_id
        assert by_type["section"]["pageNumber"] == 2
        assert by_type["annotation"]["paperId"] == anno_id
        assert by_type["report"]["paperId"] == report_id
        assert by_type["annotation"]["pageNumber"] == 2
        assert by_type["report"]["reportKind"] == "reading_report"
        assert data["counts"]["metadata"] >= 1
        assert data["counts"]["text"] >= 1
        assert data["counts"]["section"] >= 1
        assert data["counts"]["annotation"] >= 1
        assert data["counts"]["report"] >= 1


def test_library_search_scope_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Scoped Search Paper}, abstract={metadata-only keyword}}"},
        )
        paper_id = client.get("/papers", params={"query": "Scoped Search Paper", "hasFile": "all"}).json()[0]["id"]
        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO reading_reports(
                    paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at
                ) VALUES(?, 'pre_read', 'report-only keyword', 'manual', NULL, 'draft', NULL, ?, ?)
                """,
                (paper_id, now, now),
            )

        report_only = client.post("/library/search", json={"query": "keyword", "scope": "reports", "limit": 10}).json()
        assert report_only["total"] == 1
        assert report_only["results"][0]["type"] == "report"

        empty = client.post("/library/search", json={"query": "   "})
        assert empty.status_code == 400


def test_library_search_builds_and_refreshes_fts_index(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={FTS Index Paper}, abstract={semantic retrieval seed}}"},
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "FTS Index Paper", "hasFile": "all"}).json()[0]["id"]

        response = client.post("/library/search", json={"query": "semantic", "scope": "all", "limit": 10})
        assert response.status_code == 200
        data = response.json()
        assert data["index"]["available"] is True
        assert data["index"]["mode"] == "fts"
        assert data["index"]["documents"] >= 1
        assert any(item.get("index") == "fts" for item in data["results"])

        status = client.get("/library/index/status").json()
        assert status["available"] is True
        assert status["stale"] is False

        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO annotations(
                    paper_id, file_id, text, translation, note, page_number, color,
                    source, external_key, created_at, updated_at
                ) VALUES(?, NULL, ?, NULL, '', 1, '#facc15', 'local', NULL, ?, ?)
                """,
                (paper_id, "fresh index evidence", now, now),
            )

        stale_status = client.get("/library/index/status").json()
        assert stale_status["stale"] is True

        refreshed = client.post("/library/search", json={"query": "fresh", "scope": "annotations", "limit": 10}).json()
        assert refreshed["index"]["rebuilt"] is True
        assert refreshed["index"]["stale"] is False
        assert refreshed["results"][0]["type"] == "annotation"

        rebuild = client.post("/library/index/rebuild").json()
        assert rebuild["available"] is True
        assert rebuild["rebuilt"] is True
        assert rebuild["documents"] >= 2
