from __future__ import annotations

from io import BytesIO

from fastapi.testclient import TestClient


def test_update_paper_metadata_and_read_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Original Title}, author={Ada Lovelace}, year={2025}, doi={10.1000/original}, journal={Old Journal}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Original"}).json()[0]["id"]

        updated = client.patch(
            f"/papers/{paper_id}",
            json={
                "title": "Updated Title",
                "authors": [{"name": "Grace Hopper"}, "Alan Turing", {"name": "  "}],
                "year": "2026",
                "doi": "",
                "arxivId": "2501.12345",
                "venue": "Updated Venue",
                "abstract": "Updated abstract",
                "readStatus": "reading",
                "tags": ["agent", "reading", "agent", " "],
                "collections": ["Thesis", "Inbox", "thesis"],
            },
        )

        assert updated.status_code == 200
        data = updated.json()
        assert data["title"] == "Updated Title"
        assert data["authors"] == [{"name": "Grace Hopper", "role": "author"}, {"name": "Alan Turing", "role": "author"}]
        assert data["year"] == "2026"
        assert data["doi"] is None
        assert data["arxiv_id"] == "2501.12345"
        assert data["venue"] == "Updated Venue"
        assert data["abstract"] == "Updated abstract"
        assert data["read_status"] == "reading"
        assert data["tags"] == ["agent", "reading"]
        assert data["collections"] == ["Inbox", "Thesis"]

        filtered = client.get("/papers", params={"readStatus": "reading"}).json()
        assert [paper["id"] for paper in filtered] == [paper_id]

        tagged = client.get("/papers", params={"tag": "agent", "collection": "Thesis"}).json()
        assert [paper["id"] for paper in tagged] == [paper_id]


def test_update_paper_rejects_invalid_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Status Target}}"},
        )
        paper_id = client.get("/papers", params={"query": "Status Target"}).json()[0]["id"]
        response = client.patch(f"/papers/{paper_id}", json={"readStatus": "unknown"})

    assert response.status_code == 400


def test_delete_paper_removes_local_record_and_managed_pdf_only(tmp_path, monkeypatch):
    data_dir = tmp_path / "app"
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(data_dir))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Delete Target}}"},
        )
        paper_id = client.get("/papers", params={"query": "Delete Target"}).json()[0]["id"]
        managed_pdf = data_dir / "pdfs" / "managed-delete-target.pdf"
        managed_pdf.parent.mkdir(parents=True, exist_ok=True)
        managed_pdf.write_bytes(b"%PDF-1.4\n")
        external_pdf = tmp_path / "external-delete-target.pdf"
        external_pdf.write_bytes(b"%PDF-1.4\n")
        now = now_iso()
        with connect() as conn:
            for path, name in [(managed_pdf, "managed.pdf"), (external_pdf, "external.pdf")]:
                conn.execute(
                    """
                    INSERT INTO paper_files(
                        paper_id, path, original_name, mime_type, file_hash, page_count,
                        source, parse_status, parsed_text, created_at, updated_at
                    ) VALUES(?, ?, ?, 'application/pdf', ?, 1, 'local', 'pending', '', ?, ?)
                    """,
                    (paper_id, str(path), name, name, now, now),
                )

        deleted = client.delete(f"/papers/{paper_id}")

        assert deleted.status_code == 200
        data = deleted.json()
        assert data["deleted"] is True
        assert data["id"] == paper_id
        assert data["fileRecords"] == 2
        assert data["removedFiles"] == 1
        assert data["skippedFiles"] == 1
        assert not managed_pdf.exists()
        assert external_pdf.exists()
        assert client.get(f"/papers/{paper_id}").status_code == 404
        assert client.get("/papers", params={"query": "Delete Target", "hasFile": "all"}).json() == []


def test_paper_facets_and_library_filters(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, ensure_tags
    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Faceted Paper}, author={Ada Lovelace}, year={2024}, journal={Demo Journal}}",
            },
        )
        paper = client.get("/papers", params={"query": "Faceted"}).json()[0]
        paper_id = paper["id"]

        with connect() as conn:
            ensure_tags(conn, paper_id, ["deep learning", "reading-list"], "local")
            conn.execute(
                "INSERT INTO collections(name, source, external_key) VALUES(?, 'local', ?)",
                ("Thesis", "collection:thesis"),
            )
            collection_id = conn.execute("SELECT id FROM collections WHERE name = 'Thesis'").fetchone()["id"]
            conn.execute(
                "INSERT INTO paper_collections(paper_id, collection_id) VALUES(?, ?)",
                (paper_id, collection_id),
            )

        facets = client.get("/papers/facets").json()
        assert {"value": "2024", "count": 1} in facets["years"]
        assert {"value": "deep learning", "count": 1} in facets["tags"]
        assert {"value": "Thesis", "count": 1} in facets["collections"]

        filtered = client.get(
            "/papers",
            params={"year": "2024", "tag": "deep learning", "collection": "Thesis"},
        ).json()
        assert [item["id"] for item in filtered] == [paper_id]

        empty = client.get("/papers", params={"year": "2025", "tag": "deep learning", "collection": "Thesis"}).json()
        assert empty == []


def test_paper_list_prioritizes_and_filters_pdf_files(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "\n".join(
                    [
                        "@article{withpdf, title={Readable Paper}, year={2024}}",
                        "@article{withoutpdf, title={Metadata Only Paper}, year={2026}}",
                    ]
                ),
            },
        )
        with_pdf_id = client.get("/papers", params={"query": "Readable Paper"}).json()[0]["id"]
        without_pdf_id = client.get("/papers", params={"query": "Metadata Only Paper"}).json()[0]["id"]

        now = now_iso()
        fake_pdf = tmp_path / "readable.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4\n")
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'readable.pdf', 'application/pdf', 'hash', 1, 'local', 'pending', '', ?, ?)
                """,
                (with_pdf_id, str(fake_pdf), now, now),
            )

        all_items = client.get("/papers").json()
        assert all_items[0]["id"] == with_pdf_id
        assert all_items[0]["file_count"] == 1

        with_files = client.get("/papers", params={"hasFile": "with"}).json()
        assert [item["id"] for item in with_files] == [with_pdf_id]

        available_files = client.get("/papers", params={"hasFile": "available"}).json()
        assert [item["id"] for item in available_files] == [with_pdf_id]

        without_files = client.get("/papers", params={"hasFile": "without"}).json()
        assert [item["id"] for item in without_files] == [without_pdf_id]


def test_library_health_reports_available_missing_and_metadata_only(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "\n".join(
                    [
                        "@article{available, title={Available File Paper}}",
                        "@article{missing, title={Missing File Paper}}",
                        "@article{remote, title={Remote Cloud File Paper}}",
                        "@article{metadata, title={Metadata Only Health Paper}}",
                    ]
                ),
            },
        )
        available_id = client.get("/papers", params={"query": "Available File Paper"}).json()[0]["id"]
        missing_id = client.get("/papers", params={"query": "Missing File Paper"}).json()[0]["id"]
        remote_id = client.get("/papers", params={"query": "Remote Cloud File Paper"}).json()[0]["id"]
        now = now_iso()
        available_pdf = tmp_path / "available.pdf"
        missing_pdf = tmp_path / "missing.pdf"
        available_pdf.write_bytes(b"%PDF-1.4\n")
        with connect() as conn:
            for paper_id, path in [(available_id, available_pdf), (missing_id, missing_pdf)]:
                conn.execute(
                    """
                    INSERT INTO paper_files(
                        paper_id, path, original_name, mime_type, file_hash, page_count,
                        source, parse_status, parsed_text, created_at, updated_at
                    ) VALUES(?, ?, 'attached.pdf', 'application/pdf', 'hash', 1, 'local', 'pending', '', ?, ?)
                    """,
                    (paper_id, str(path), now, now),
                )
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, 'mendeley-api://files/remote-file', 'remote.pdf', 'application/pdf', 'hash', NULL, 'mendeley-api', 'remote', '', ?, ?)
                """,
                (remote_id, now, now),
            )

        health = client.get("/library-health")
        assert health.status_code == 200
        data = health.json()
        assert data["counts"]["totalPapers"] == 4
        assert data["counts"]["papersWithAvailableFiles"] == 1
        assert data["counts"]["papersWithRemoteFiles"] == 1
        assert data["counts"]["papersWithMissingFiles"] == 1
        assert data["counts"]["papersWithoutFiles"] == 1
        assert data["counts"]["availableFiles"] == 1
        assert data["counts"]["remoteFiles"] == 1
        assert data["counts"]["missingFiles"] == 1

        remote_files = client.get("/papers", params={"hasFile": "remote"}).json()
        assert [item["id"] for item in remote_files] == [remote_id]

        missing_files = client.get("/papers", params={"hasFile": "missing"}).json()
        assert [item["id"] for item in missing_files] == [missing_id]


def test_mendeley_remote_file_can_download_later(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.database import connect, now_iso
    from backend.app.main import app

    downloaded_pdf = tmp_path / "downloaded.pdf"

    async def fake_download(file_item):
        assert file_item["id"] == "remote-file"
        downloaded_pdf.write_bytes(b"%PDF-1.4\n")
        return downloaded_pdf

    monkeypatch.setattr(main, "download_mendeley_remote_file", fake_download)
    monkeypatch.setattr(main, "inspect_pdf", lambda path: (5, "Mendeley downloaded text"))

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{remote, title={Mendeley Remote Download Paper}}"},
        )
        paper_id = client.get("/papers", params={"query": "Mendeley Remote Download Paper"}).json()[0]["id"]
        now = now_iso()
        with connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, 'mendeley-api://files/remote-file', 'remote.pdf', 'application/pdf', 'remote-hash', NULL, 'mendeley-api', 'remote', '', ?, ?)
                """,
                (paper_id, now, now),
            )
            remote_file_id = int(cursor.lastrowid)
            conn.execute(
                """
                INSERT INTO annotations(
                    paper_id, file_id, text, color, source, external_key, created_at, updated_at
                ) VALUES(?, ?, 'remote annotation', '#facc15', 'mendeley-api', 'mendeley:ann-remote', ?, ?)
                """,
                (paper_id, remote_file_id, now, now),
            )

        response = client.post(f"/papers/{paper_id}/files/{remote_file_id}/download-mendeley")

        assert response.status_code == 200
        data = response.json()
        downloaded_file = data["downloadedFile"]
        assert downloaded_file["status"] == "downloaded"
        assert downloaded_file["sourceFileId"] == remote_file_id
        assert downloaded_file["pageCount"] is None
        assert downloaded_file["parseQueued"] is True
        assert downloaded_file["id"] != remote_file_id
        assert data["paper"]["available_file_count"] == 1
        assert data["paper"]["remote_file_count"] == 0
        local_file = next(file for file in data["paper"]["files"] if file["id"] == downloaded_file["id"])
        assert local_file["source"] == "mendeley-api-download"
        assert local_file["parse_status"] == "pending"

        with connect() as conn:
            local_file_row = conn.execute("SELECT parse_status, page_count, parsed_text FROM paper_files WHERE id = ?", (downloaded_file["id"],)).fetchone()
            assert local_file_row["parse_status"] == "parsed"
            assert local_file_row["page_count"] == 5
            assert local_file_row["parsed_text"] == "Mendeley downloaded text"
            annotation = conn.execute("SELECT file_id FROM annotations WHERE paper_id = ?", (paper_id,)).fetchone()
            assert annotation["file_id"] == downloaded_file["id"]

        available_files = client.get("/papers", params={"hasFile": "available"}).json()
        assert paper_id in [item["id"] for item in available_files]
        remote_files = client.get("/papers", params={"hasFile": "remote"}).json()
        assert paper_id not in [item["id"] for item in remote_files]
        health_counts = client.get("/library-health").json()["counts"]
        assert health_counts["papersWithRemoteFiles"] == 0
        assert health_counts["remoteFiles"] == 0
        missing_files = client.get("/papers", params={"hasFile": "missing"}).json()
        assert paper_id not in [item["id"] for item in missing_files]


def test_parse_skips_mendeley_remote_files(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{remote, title={Remote Parse Skip Paper}}"},
        )
        paper_id = client.get("/papers", params={"query": "Remote Parse Skip Paper"}).json()[0]["id"]
        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, 'mendeley-api://files/remote-file', 'remote.pdf', 'application/pdf', 'remote-hash', NULL, 'mendeley-api', 'remote', '', ?, ?)
                """,
                (paper_id, now, now),
            )

        parsed = client.post(f"/papers/{paper_id}/parse")
        assert parsed.status_code == 200
        assert parsed.json()["parsedFiles"] == 0
        detail = client.get(f"/papers/{paper_id}").json()
        assert detail["files"][0]["parse_status"] == "remote"
        assert client.get("/library-health").json()["counts"]["papersWithMissingFiles"] == 0


def test_mendeley_redownload_reuses_same_path_without_deleting_file(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.database import connect, now_iso
    from backend.app.main import app

    downloaded_pdf = tmp_path / "same-path.pdf"

    async def fake_download(file_item):
        downloaded_pdf.write_bytes(b"%PDF-1.4\nsame")
        return downloaded_pdf

    monkeypatch.setattr(main, "download_mendeley_remote_file", fake_download)
    monkeypatch.setattr(main, "inspect_pdf", lambda path: (2, "same path text"))
    downloaded_pdf.write_bytes(b"%PDF-1.4\nsame")

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{remote, title={Mendeley Same Path Paper}}"},
        )
        paper_id = client.get("/papers", params={"query": "Mendeley Same Path Paper"}).json()[0]["id"]
        now = now_iso()
        with connect() as conn:
            remote_cursor = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, 'mendeley-api://files/remote-file', 'same.pdf', 'application/pdf', 'remote-hash', NULL, 'mendeley-api', 'remote', '', ?, ?)
                """,
                (paper_id, now, now),
            )
            remote_file_id = int(remote_cursor.lastrowid)
            existing_cursor = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'same.pdf', 'application/pdf', ?, 2, 'mendeley-api-download', 'parsed', 'old text', ?, ?)
                """,
                (paper_id, str(downloaded_pdf), main.file_hash(downloaded_pdf), now, now),
            )
            existing_file_id = int(existing_cursor.lastrowid)

        first = client.post(f"/papers/{paper_id}/files/{remote_file_id}/download-mendeley")
        assert first.status_code == 200
        assert downloaded_pdf.exists()

        second = client.post(f"/papers/{paper_id}/files/{remote_file_id}/download-mendeley")
        assert second.status_code == 200
        assert downloaded_pdf.exists()
        assert second.json()["downloadedFile"]["id"] == existing_file_id


def test_attach_pdf_to_existing_metadata_paper(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Needs PDF}, year={2025}}"},
        )
        paper_id = client.get("/papers", params={"query": "Needs PDF", "hasFile": "without"}).json()[0]["id"]

        attached = client.post(
            f"/papers/{paper_id}/files",
            files={"file": ("attached.pdf", b"%PDF-1.4\n", "application/pdf")},
        )
        assert attached.status_code == 200

        data = attached.json()
        assert data["id"] == paper_id
        assert len(data["files"]) == 1
        assert data["files"][0]["original_name"] == "attached.pdf"

        with_files = client.get("/papers", params={"hasFile": "with"}).json()
        assert [item["id"] for item in with_files] == [paper_id]

        file_response = client.get(f"/files/{data['files'][0]['id']}")
        assert file_response.status_code == 200
        assert file_response.content.startswith(b"%PDF")


def test_import_pdf_uses_inferred_title(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    monkeypatch.setattr(main_module, "_infer_pdf_import_title", lambda file, fallback: "Inferred Paper Title")

    with TestClient(main_module.app) as client:
        response = client.post(
            "/papers/import/pdf",
            files={"file": ("mysterious-export-name.pdf", b"%PDF-1.4\n", "application/pdf")},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Inferred Paper Title"
    assert data["files"][0]["original_name"] == "mysterious-export-name.pdf"


def test_infer_paper_title_from_existing_pdf_can_apply(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    monkeypatch.setattr(
        main_module,
        "_infer_title_from_paper_files",
        lambda file_rows: {
            "title": "Recovered Paper Title",
            "source": "pdf",
            "fileId": file_rows[0]["id"],
            "originalName": file_rows[0]["original_name"],
        },
    )

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/pdf",
            files={"file": ("main.pdf", b"%PDF-1.4\n", "application/pdf")},
        )
        paper_id = imported.json()["id"]

        preview = client.post(f"/papers/{paper_id}/infer-title")
        applied = client.post(f"/papers/{paper_id}/infer-title", params={"apply": "true"})
        detail = client.get(f"/papers/{paper_id}")

    assert preview.status_code == 200
    assert preview.json()["title"] == "Recovered Paper Title"
    assert preview.json()["applied"] is False
    assert applied.status_code == 200
    assert applied.json()["applied"] is True
    assert applied.json()["paper"]["title"] == "Recovered Paper Title"
    assert detail.json()["title"] == "Recovered Paper Title"


def test_batch_update_papers_adds_status_tags_and_collections(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "\n\n".join(
                    [
                        "@article{one, title={Batch One}, year={2025}}",
                        "@article{two, title={Batch Two}, year={2026}}",
                    ]
                ),
            },
        )
        assert imported.status_code == 200
        paper_ids = [item["id"] for item in client.get("/papers", params={"query": "Batch"}).json()]

        response = client.patch(
            "/papers/batch",
            json={
                "paperIds": paper_ids,
                "readStatus": "reading",
                "addTags": ["important", "important"],
                "addCollections": ["Thesis"],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["updated"] == 2
        assert data["addedTags"] == ["important"]
        assert data["addedCollections"] == ["Thesis"]
        detail = [client.get(f"/papers/{paper_id}").json() for paper_id in paper_ids]
        assert all(item["read_status"] == "reading" for item in detail)
        assert all("important" in item["tags"] for item in detail)
        assert all("Thesis" in item["collections"] for item in detail)

        invalid = client.patch("/papers/batch", json={"paperIds": paper_ids, "readStatus": "bad"})
        assert invalid.status_code == 400


def test_parse_paper_sections_from_parsed_text(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app.main import app

    parsed_text = """
Abstract
This paper studies reading agents.

1 Introduction
Reading papers requires structure-aware tools.

Methods
We segment parsed PDF text with lightweight rules.

Conclusion
The workflow becomes easier to inspect.
"""

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Structured Paper}}"},
        )
        paper_id = client.get("/papers", params={"query": "Structured Paper"}).json()[0]["id"]
        now = now_iso()
        fake_pdf = tmp_path / "structured.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4\n")
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'structured.pdf', 'application/pdf', 'hash-structured', 4, 'local', 'parsed', ?, ?, ?)
                """,
                (paper_id, str(fake_pdf), parsed_text, now, now),
            )

        parsed = client.post(f"/papers/{paper_id}/sections/parse")
        listed = client.get(f"/papers/{paper_id}/sections")

    assert parsed.status_code == 200
    data = parsed.json()
    assert data["created"] == 4
    assert [section["title"] for section in data["sections"]] == ["Abstract", "Introduction", "Methods", "Conclusion"]
    assert data["sections"][1]["fileName"] == "structured.pdf"
    assert "Reading papers requires" in data["sections"][1]["text"]
    assert data["knowledge"]["paperId"] == paper_id
    assert data["knowledge"]["sections"] == 4
    assert data["knowledge"]["chunks"] >= 5
    assert data["knowledge"]["status"]["paperId"] == paper_id
    assert data["knowledge"]["status"]["paperChunks"] == data["knowledge"]["chunks"]
    assert listed.status_code == 200
    assert listed.json()["total"] == 4


def test_parse_paper_refreshes_knowledge_chunks(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.database import connect, now_iso
    from backend.app.main import app

    parsed_text = """
Abstract
Automatic knowledge refresh should make parsed PDFs searchable.

Methods
The parser rebuilds sections and knowledge chunks after parsing.
"""

    monkeypatch.setattr(main, "inspect_pdf", lambda path: (2, parsed_text))

    with TestClient(app) as client:
        client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Auto Knowledge Parse}}"},
        )
        paper_id = client.get("/papers", params={"query": "Auto Knowledge Parse"}).json()[0]["id"]
        fake_pdf = tmp_path / "auto-knowledge.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4\n")
        now = now_iso()
        with connect() as conn:
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, 'auto-knowledge.pdf', 'application/pdf', 'hash-auto-knowledge', 0, 'local', 'pending', '', ?, ?)
                """,
                (paper_id, str(fake_pdf), now, now),
            )

        parsed = client.post(f"/papers/{paper_id}/parse")
        chunks = client.get("/knowledge/chunks", params={"paperId": paper_id, "query": "knowledge chunks"})

    assert parsed.status_code == 200
    data = parsed.json()
    assert data["parsedFiles"] == 1
    assert data["knowledge"]["sections"] == 2
    assert data["knowledge"]["chunks"] >= 3
    assert data["knowledge"]["status"]["stale"] is False
    assert chunks.status_code == 200
    assert chunks.json()["total"] >= 1
