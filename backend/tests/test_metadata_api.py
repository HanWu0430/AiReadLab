from __future__ import annotations

from fastapi.testclient import TestClient


def test_metadata_import_and_exports(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        response = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={A Metadata Paper}, author={Ada Lovelace and Grace Hopper}, year={2025}, doi={10.1000/demo}, journal={Demo Journal}}",
            },
        )
        assert response.status_code == 200
        assert response.json()["imported"] == 1

        papers = client.get("/papers", params={"query": "Metadata"}).json()
        assert len(papers) == 1
        assert papers[0]["title"] == "A Metadata Paper"

        assert "A Metadata Paper" in client.get("/export/bibtex").text
        assert "TI  - A Metadata Paper" in client.get("/export/ris").text
        assert client.get("/export/csl-json").json()[0]["title"] == "A Metadata Paper"


def test_single_paper_full_markdown_export(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        response = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Export Archive Paper}, author={Ada Lovelace and Grace Hopper}, year={2026}, doi={10.1000/archive}, journal={Archive Journal}}",
            },
        )
        assert response.status_code == 200
        paper_id = client.get("/papers", params={"query": "Export Archive"}).json()[0]["id"]

        patched = client.patch(
            f"/papers/{paper_id}",
            json={
                "readStatus": "reported",
                "tags": ["RAG", "survey"],
                "collections": ["Thesis/Related Work"],
            },
        )
        assert patched.status_code == 200

        annotation = client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "important evidence",
                "translation": "重要证据",
                "note": "cite this in related work",
                "pageNumber": 4,
                "color": "#22c55e",
            },
        )
        assert annotation.status_code == 200

        pre_read = client.put(f"/papers/{paper_id}/report/pre_read", json={"content": "# 预读卡片\nTL;DR content"})
        report = client.put(f"/papers/{paper_id}/report/reading_report", json={"content": "# 阅读报告\nFinal report content"})
        finalized = client.post(f"/papers/{paper_id}/report/reading_report/finalize")
        assert pre_read.status_code == 200
        assert report.status_code == 200
        assert finalized.status_code == 200

        exported = client.get(f"/papers/{paper_id}/export/full.md")

    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/markdown")
    assert "filename*=UTF-8''" in exported.headers["content-disposition"]
    content = exported.text
    assert "# Export Archive Paper" in content
    assert "Ada Lovelace" in content
    assert "10.1000/archive" in content
    assert "RAG, survey" in content
    assert "Thesis/Related Work" in content
    assert "## 批注与笔记" in content
    assert "### 批注 1 · 第 4 页" in content
    assert "important evidence" in content
    assert "重要证据" in content
    assert "cite this in related work" in content
    assert "## 预读卡片" in content
    assert "TL;DR content" in content
    assert "## 阅读报告" in content
    assert "Final report content" in content
    assert "状态：最终稿" in content


def test_enrich_metadata_fills_missing_fields_without_overwriting(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import backend.app.main as main
    from backend.app.main import app

    async def fake_enrich_metadata_for_paper(paper, source="auto"):
        return {
            "source": "crossref",
            "matchedBy": "title",
            "confidence": 0.94,
            "title": "Fetched Title",
            "authors": [{"name": "Ada Lovelace", "role": "author"}],
            "year": "2026",
            "doi": "10.1000/fetched",
            "venue": "Fetched Journal",
            "abstract": "Fetched abstract",
        }

    monkeypatch.setattr(main, "enrich_metadata_for_paper", fake_enrich_metadata_for_paper)

    with TestClient(app) as client:
        response = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Original Title}, year={2024}}"},
        )
        assert response.status_code == 200
        paper_id = client.get("/papers", params={"query": "Original"}).json()[0]["id"]

        enriched = client.post(f"/papers/{paper_id}/enrich-metadata", json={"source": "auto"})
        assert enriched.status_code == 200

    data = enriched.json()
    assert data["source"] == "crossref"
    assert data["matchedBy"] == "title"
    assert set(data["appliedFields"]) == {"authors", "doi", "venue", "abstract"}
    assert data["paper"]["title"] == "Original Title"
    assert data["paper"]["year"] == "2024"
    assert data["paper"]["authors"] == [{"name": "Ada Lovelace", "role": "author"}]
    assert data["paper"]["doi"] == "10.1000/fetched"


def test_metadata_candidate_previews_without_applying(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import backend.app.main as main
    from backend.app.main import app

    async def fake_enrich_metadata_for_paper(paper, source="auto"):
        return {
            "source": "crossref",
            "matchedBy": "title",
            "confidence": 0.93,
            "title": "Candidate Title",
            "authors": [{"name": "Ada Lovelace", "role": "author"}],
            "year": "2026",
            "abstract": "Candidate abstract",
        }

    monkeypatch.setattr(main, "enrich_metadata_for_paper", fake_enrich_metadata_for_paper)

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Preview Target}, year={2024}}"},
        )
        paper_id = client.get("/papers", params={"query": "Preview Target"}).json()[0]["id"]
        preview = client.post(f"/papers/{paper_id}/metadata-candidate", json={"source": "auto"})
        paper_after = client.get(f"/papers/{paper_id}").json()

    assert preview.status_code == 200
    data = preview.json()
    assert data["candidate"]["title"] == "Candidate Title"
    assert any(item["field"] == "authors" and item["wouldApply"] is True for item in data["diff"])
    assert any(item["field"] == "title" and item["wouldApply"] is False for item in data["diff"])
    assert paper_after["title"] == "Preview Target"
    assert paper_after["authors"] == []


def test_enrich_metadata_force_can_overwrite_existing_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import backend.app.main as main
    from backend.app.main import app

    async def fake_enrich_metadata_for_paper(paper, source="auto"):
        return {
            "source": "arxiv",
            "matchedBy": "arxiv_id",
            "confidence": 1,
            "title": "Forced Title",
            "authors": [{"name": "Grace Hopper", "role": "author"}],
            "year": "2027",
            "arxiv_id": "2601.12345",
            "abstract": "Forced abstract",
        }

    monkeypatch.setattr(main, "enrich_metadata_for_paper", fake_enrich_metadata_for_paper)

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Original Title}, author={Ada Lovelace}, year={2024}}"},
        )
        paper_id = client.get("/papers", params={"query": "Original"}).json()[0]["id"]
        enriched = client.post(f"/papers/{paper_id}/enrich-metadata", json={"source": "arxiv", "force": True})

    assert enriched.status_code == 200
    data = enriched.json()
    assert "title" in data["appliedFields"]
    assert data["paper"]["title"] == "Forced Title"
    assert data["paper"]["year"] == "2027"


def test_import_link_creates_paper_from_identifier(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import backend.app.main as main
    from backend.app.main import app

    async def fake_enrich_metadata_for_paper(paper, source="auto"):
        assert paper["doi"] == "10.1000/link"
        return {
            "source": "crossref",
            "matchedBy": "doi",
            "confidence": 1,
            "title": "Linked Paper",
            "authors": [{"name": "Ada Lovelace", "role": "author"}],
            "year": "2026",
            "doi": "10.1000/link",
            "venue": "Linked Journal",
            "abstract": "Linked abstract",
        }

    monkeypatch.setattr(main, "enrich_metadata_for_paper", fake_enrich_metadata_for_paper)

    with TestClient(app) as client:
        response = client.post("/papers/import/link", json={"value": "https://doi.org/10.1000/link"})

    assert response.status_code == 200
    data = response.json()
    assert data["created"] is True
    assert data["paper"]["title"] == "Linked Paper"
    assert data["paper"]["doi"] == "10.1000/link"
    assert data["paper"]["authors"] == [{"name": "Ada Lovelace", "role": "author"}]


def test_import_link_reuses_existing_identifier(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import backend.app.main as main
    from backend.app.main import app

    async def fake_enrich_metadata_for_paper(paper, source="auto"):
        return {
            "source": "crossref",
            "matchedBy": "doi",
            "confidence": 1,
            "title": "Fetched Duplicate",
            "authors": [{"name": "Grace Hopper", "role": "author"}],
            "year": "2027",
            "doi": "10.1000/duplicate",
            "abstract": "Added abstract",
        }

    monkeypatch.setattr(main, "enrich_metadata_for_paper", fake_enrich_metadata_for_paper)

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Existing Paper}, year={2024}, doi={10.1000/duplicate}}"},
        )
        first_id = client.get("/papers", params={"query": "Existing Paper"}).json()[0]["id"]
        response = client.post("/papers/import/link", json={"value": "10.1000/duplicate"})

    assert response.status_code == 200
    data = response.json()
    assert data["created"] is False
    assert data["paper"]["id"] == first_id
    assert data["paper"]["title"] == "Existing Paper"
    assert data["paper"]["year"] == "2024"
    assert data["paper"]["abstract"] == "Added abstract"


def test_batch_enrich_metadata_reports_updated_skipped_and_failed(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    import backend.app.main as main
    from backend.app.metadata_enrichment import MetadataEnrichmentError
    from backend.app.main import app

    async def fake_enrich_metadata_for_paper(paper, source="auto"):
        if paper["title"] == "Failure Target":
            raise MetadataEnrichmentError("not found")
        return {
            "source": "crossref",
            "matchedBy": "title",
            "confidence": 0.9,
            "title": "Fetched",
            "authors": [{"name": "Ada Lovelace", "role": "author"}],
            "year": "2026",
            "abstract": "Fetched abstract",
        }

    monkeypatch.setattr(main, "enrich_metadata_for_paper", fake_enrich_metadata_for_paper)

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "\n".join(
                    [
                        "@article{update, title={Update Target}}",
                        "@article{skip, title={Skip Target}, author={Existing Author}, year={2024}, abstract={Existing abstract}}",
                        "@article{fail, title={Failure Target}}",
                    ]
                ),
            },
        )
        ids = [item["id"] for item in client.get("/papers", params={"source": "metadata", "hasFile": "all"}).json()]
        response = client.post("/papers/enrich-metadata/batch", json={"paperIds": ids, "limit": 10})

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 3
    assert data["updated"] == 1
    assert data["skipped"] == 1
    assert data["failed"] == 1
    statuses = {item["title"]: item["status"] for item in data["items"]}
    assert statuses["Update Target"] == "updated"
    assert statuses["Skip Target"] == "skipped"
    assert statuses["Failure Target"] == "failed"
