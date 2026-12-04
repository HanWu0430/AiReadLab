from __future__ import annotations

from fastapi.testclient import TestClient


def test_demo_platform_smoke_covers_core_api_surfaces(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.demo_data import seed_demo_data
    from backend.app.main import app

    seeded = seed_demo_data(reset=True)
    assert seeded["papers"] == 3
    assert seeded["candidates"] == 4
    assert seeded["knowledgeChunks"] >= 15

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["dataDir"] == str(tmp_path / "app")

        papers = client.get("/papers")
        assert papers.status_code == 200
        paper_items = papers.json()
        assert len(paper_items) == 3
        assert all(item["available_file_count"] == 1 for item in paper_items)
        assert {item["source"] for item in paper_items} == {"demo-fixture"}

        first_paper_id = paper_items[0]["id"]
        detail = client.get(f"/papers/{first_paper_id}")
        assert detail.status_code == 200
        paper_detail = detail.json()
        assert paper_detail["id"] == first_paper_id
        assert len(paper_detail["files"]) >= 1
        assert len(paper_detail["annotations"]) >= 1
        assert len(paper_detail["reports"]) >= 1

        file_id = paper_detail["files"][0]["id"]
        file_response = client.get(f"/files/{file_id}")
        assert file_response.status_code == 200
        assert file_response.headers["content-type"].startswith("application/pdf")
        assert len(file_response.content) > 100

        health_summary = client.get("/library-health")
        assert health_summary.status_code == 200
        assert health_summary.json()["counts"]["totalPapers"] == 3
        assert health_summary.json()["counts"]["availableFiles"] == 3

        facets = client.get("/papers/facets")
        assert facets.status_code == 200
        assert any(item["value"] == "demo-fixture" and item["count"] == 3 for item in facets.json()["sources"])

        library_search = client.post("/library/search", json={"query": "RAG", "scope": "all", "limit": 8})
        assert library_search.status_code == 200
        search_payload = library_search.json()
        assert search_payload["total"] >= 1
        assert any(result["paperTitle"] for result in search_payload["results"])

        chunks_status = client.get("/knowledge/chunks/status")
        assert chunks_status.status_code == 200
        status_payload = chunks_status.json()
        assert status_payload["chunks"] >= 15
        for source_type in ["metadata", "text", "section", "annotation", "report"]:
            assert status_payload["byType"][source_type] >= 1

        chunk_search = client.post("/knowledge/chunks/search", json={"query": "material sufficiency", "sourceType": "all", "limit": 5})
        assert chunk_search.status_code == 200
        chunk_payload = chunk_search.json()
        assert chunk_payload["total"] >= 1
        assert any("material" in item["content"].lower() or "material" in item.get("snippet", "").lower() for item in chunk_payload["items"])

        topics = client.get("/research-topics")
        assert topics.status_code == 200
        topic_items = topics.json()
        assert len(topic_items) == 1
        assert topic_items[0]["paperCount"] == 3
        assert topic_items[0]["knowledge"]["chunks"] >= 15

        topic_id = topic_items[0]["id"]
        topic_detail = client.get(f"/research-topics/{topic_id}")
        assert topic_detail.status_code == 200
        assert len(topic_detail.json()["papers"]) == 3

        topic_search = client.post(
            f"/research-topics/{topic_id}/knowledge/search",
            json={"query": "candidate pool", "sourceType": "all", "limit": 5},
        )
        assert topic_search.status_code == 200
        assert topic_search.json()["total"] >= 1

        profiles = client.get("/discovery/profiles")
        assert profiles.status_code == 200
        assert len(profiles.json()) == 1

        candidates = client.get("/discovery/candidates")
        assert candidates.status_code == 200
        candidate_items = candidates.json()
        assert len(candidate_items) == 4
        assert {item["status"] for item in candidate_items} == {"new", "saved", "ignored", "imported"}

        settings = client.get("/settings")
        assert settings.status_code == 200
        assert settings.json()["provider"] == "openai_compatible"
        assert "apiKey" not in settings.json()

        for export_path in ["/export/bibtex", "/export/ris", "/export/csl-json"]:
            export_response = client.get(export_path)
            assert export_response.status_code == 200
            assert len(export_response.text) > 20

        markdown_export = client.get(f"/papers/{first_paper_id}/export/full.md")
        assert markdown_export.status_code == 200
        assert "#" in markdown_export.text
