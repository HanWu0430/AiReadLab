from __future__ import annotations

import asyncio
import importlib
import json
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient


def test_sync_mendeley_api_imports_remote_library(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    database = importlib.import_module("backend.app.database")
    mendeley_api = importlib.import_module("backend.app.mendeley_api")
    database.init_db()

    with database.connect() as conn:
        database.upsert_setting(
            conn,
            "mendeley_oauth",
            {
                "accessToken": "access-token",
                "refreshToken": "refresh-token",
                "tokenType": "bearer",
                "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            },
        )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer access-token"
        path = request.url.path
        if path == "/documents":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "doc-1",
                        "title": "Remote Mendeley Paper",
                        "authors": [{"first_name": "Ada", "last_name": "Lovelace"}],
                        "year": 2026,
                        "identifiers": {"doi": "10.123/mendeley"},
                        "source": "Remote Journal",
                        "abstract": "A remote abstract",
                        "tags": ["reading", {"name": "agent"}],
                    }
                ],
            )
        if path == "/files":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "file-1",
                        "document_id": "doc-1",
                        "file_name": "remote.pdf",
                        "mime_type": "application/pdf",
                        "filehash": "hash-1",
                    }
                ],
            )
        if path == "/annotations":
            assert request.url.params["limit"] == mendeley_api.ANNOTATION_PAGE_LIMIT
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "ann-1",
                        "document_id": "doc-1",
                        "text": "important remote highlight",
                        "note": "follow up",
                        "positions": [{"page": 3, "rectangles": [{"x": 0.2, "y": 0.25, "width": 0.3, "height": 0.05}]}],
                        "color": {"r": 10, "g": 20, "b": 30},
                    }
                ],
            )
        if path == "/folders":
            return httpx.Response(200, json=[{"id": "folder-1", "name": "Remote Folder"}])
        if path == "/folders/folder-1/documents":
            return httpx.Response(200, json=[{"id": "doc-1"}])
        raise AssertionError(f"Unexpected request: {request.url}")

    async def run_sync():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await mendeley_api.sync_library(client=client, download_files=False)

    result = asyncio.run(run_sync())
    assert result == {
        "papers": 1,
        "createdPapers": 1,
        "updatedPapers": 0,
        "files": 1,
        "createdFiles": 1,
        "updatedFiles": 0,
        "annotations": 1,
        "createdAnnotations": 1,
        "updatedAnnotations": 0,
        "collections": 1,
        "createdCollections": 1,
        "updatedCollections": 0,
        "downloadedFiles": 0,
        "failedDownloads": 0,
        "warnings": [],
    }

    second_result = asyncio.run(run_sync())
    assert second_result["papers"] == 1
    assert second_result["createdPapers"] == 0
    assert second_result["updatedPapers"] == 1
    assert second_result["files"] == 1
    assert second_result["createdFiles"] == 0
    assert second_result["updatedFiles"] == 1
    assert second_result["annotations"] == 1
    assert second_result["createdAnnotations"] == 0
    assert second_result["updatedAnnotations"] == 1
    assert second_result["collections"] == 1
    assert second_result["createdCollections"] == 0
    assert second_result["updatedCollections"] == 1

    with database.connect() as conn:
        paper = conn.execute("SELECT * FROM papers WHERE source = 'mendeley-api'").fetchone()
        assert paper["title"] == "Remote Mendeley Paper"
        assert paper["doi"] == "10.123/mendeley"
        assert paper["venue"] == "Remote Journal"
        assert conn.execute("SELECT COUNT(*) AS c FROM paper_files WHERE source = 'mendeley-api'").fetchone()["c"] == 1
        assert conn.execute("SELECT COUNT(*) AS c FROM annotations WHERE source = 'mendeley-api'").fetchone()["c"] == 1
        assert conn.execute("SELECT COUNT(*) AS c FROM collections WHERE source = 'mendeley-api'").fetchone()["c"] == 1
        assert conn.execute("SELECT COUNT(*) AS c FROM paper_collections").fetchone()["c"] == 1
        annotation = conn.execute("SELECT * FROM annotations WHERE source = 'mendeley-api'").fetchone()
        assert annotation["page_number"] == 3
        assert annotation["color"] == "#0a141e"
        position = json.loads(annotation["position_json"])
        assert position["schema"] == "pdf-text-selection-v1"
        assert position["pageNumber"] == 3
        assert position["rects"] == [{"x": 0.2, "y": 0.25, "width": 0.3, "height": 0.05}]
        assert position["source"]["schema"] == "mendeley-annotation-position-v1"
        tags = {row["name"] for row in conn.execute("SELECT name FROM tags").fetchall()}
        assert {"agent", "reading"} <= tags


def test_mendeley_annotations_fall_back_to_document_filter(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    database = importlib.import_module("backend.app.database")
    mendeley_api = importlib.import_module("backend.app.mendeley_api")
    database.init_db()

    with database.connect() as conn:
        database.upsert_setting(
            conn,
            "mendeley_oauth",
            {
                "accessToken": "access-token",
                "refreshToken": "refresh-token",
                "tokenType": "bearer",
                "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            },
        )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/documents":
            return httpx.Response(200, json=[{"id": "doc-1", "title": "Paper With Fallback Annotation"}])
        if path == "/files":
            return httpx.Response(200, json=[])
        if path == "/annotations":
            if "document_id" not in request.url.params:
                return httpx.Response(400, json={"message": "document_id is required"})
            assert request.url.params["document_id"] == "doc-1"
            assert request.url.params["limit"] == mendeley_api.ANNOTATION_PAGE_LIMIT
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "ann-fallback",
                        "document_id": "doc-1",
                        "text": "annotation from document fallback",
                        "positions": [{"page": 1}],
                    }
                ],
            )
        if path == "/folders":
            return httpx.Response(200, json=[])
        raise AssertionError(f"Unexpected request: {request.url}")

    async def run_sync():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await mendeley_api.sync_library(client=client, download_files=False)

    result = asyncio.run(run_sync())

    assert result["papers"] == 1
    assert result["annotations"] == 1
    assert result["createdAnnotations"] == 1
    assert "逐篇同步批注" in result["warnings"][0]
    with database.connect() as conn:
        annotation = conn.execute("SELECT * FROM annotations WHERE source = 'mendeley-api'").fetchone()
        assert annotation["text"] == "annotation from document fallback"


def test_mendeley_sync_failure_is_recorded_and_diagnosed(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        response = client.post("/mendeley/sync", json={"downloadFiles": False})
        assert response.status_code == 401
        assert "OAuth" in response.json()["detail"]

        history_response = client.get("/sync-history")
        assert history_response.status_code == 200
        history = history_response.json()
        assert history[0]["source"] == "mendeley-api"
        assert history[0]["status"] == "failed"
        assert history[0]["summary"]["errorCode"] == "oauth_not_connected"

        diagnostics_response = client.get("/sync-diagnostics")
        assert diagnostics_response.status_code == 200
        diagnostics = diagnostics_response.json()
        assert diagnostics["backend"]["status"] == "ok"
        assert diagnostics["latestMendeleySync"]["status"] == "failed"
        assert diagnostics["fileHealth"]["counts"]["totalPapers"] == 0
        assert any(check["key"] == "mendeley_authorization" and check["status"] == "warning" for check in diagnostics["checks"])
        assert any(check["key"] == "library_readiness" and check["status"] == "warning" for check in diagnostics["checks"])
        assert any(check["key"] == "missing_pdf_files" and check["status"] == "ok" for check in diagnostics["checks"])


def test_mendeley_download_unwraps_multipart_pdf_envelope(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    import fitz

    mendeley_api = importlib.import_module("backend.app.mendeley_api")
    pdf_tools = importlib.import_module("backend.app.pdf_tools")

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 80), "BLIP-2 multipart download verification text.", fontsize=12)
    raw_pdf_bytes = doc.tobytes()
    doc.close()

    boundary = b"--MendeleyBoundaryTest12345"
    wrapped = (
        boundary
        + b'\r\nContent-Disposition: form-data; name="file"\r\n'
        + b"Content-Type: application/octet-stream\r\n\r\n"
        + raw_pdf_bytes
        + b"\r\n"
        + boundary
        + b"--\r\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/files/file-wrapped":
            return httpx.Response(303, headers={"Location": "https://cdn.mendeley.test/blob/full_text.pdf"})
        if str(request.url) == "https://cdn.mendeley.test/blob/full_text.pdf":
            return httpx.Response(200, content=wrapped, headers={"Content-Type": "application/pdf"})
        raise AssertionError(f"Unexpected request: {request.url}")

    async def run_download():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await mendeley_api._download_file(
                client,
                "access-token",
                {"id": "file-wrapped", "file_name": "full_text.pdf", "mime_type": "application/pdf"},
            )

    saved_path = asyncio.run(run_download())
    assert saved_path is not None and saved_path.exists()
    assert saved_path.read_bytes().startswith(b"%PDF-")
    page_count, parsed_text = pdf_tools.inspect_pdf(saved_path)
    assert page_count == 1
    assert "BLIP-2 multipart download verification text" in parsed_text


def test_mendeley_download_coalesces_concurrent_requests_and_respects_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    for key in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(key, raising=False)

    mendeley_oauth = importlib.import_module("backend.app.mendeley_oauth")
    mendeley_api = importlib.import_module("backend.app.mendeley_api")

    monkeypatch.setattr(mendeley_oauth.urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:12450"})
    assert mendeley_oauth.resolve_system_http_proxy() == "http://127.0.0.1:12450"

    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:12450")
    assert mendeley_oauth.resolve_system_http_proxy() is None

    calls = 0
    target_path = tmp_path / "coalesced.pdf"

    async def fake_access_token():
        return "token"

    async def slow_download_file(_client, _access_token, _file_item):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        target_path.write_bytes(b"%PDF-1.4\n")
        return target_path

    monkeypatch.setattr(mendeley_api, "_valid_access_token", fake_access_token)
    monkeypatch.setattr(mendeley_api, "_download_file", slow_download_file)

    async def run_concurrent():
        item = {"id": "same-file-id", "file_name": "cirr.pdf", "mime_type": "application/pdf"}
        return await asyncio.gather(
            mendeley_api.download_remote_file(item),
            mendeley_api.download_remote_file(item),
        )

    first, second = asyncio.run(run_concurrent())
    assert first == target_path
    assert second == target_path
    assert calls == 1

