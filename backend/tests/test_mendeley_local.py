from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient


def _make_mendeley_cache(root: Path) -> None:
    db_root = root / "mrm" / "databases"
    userfiles = root / "userfiles"
    db_root.mkdir(parents=True)
    userfiles.mkdir(parents=True)
    db_path = db_root / "test.db"

    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE documents_fts(
            id,
            title,
            authors,
            source,
            year,
            abstract,
            citation_key,
            tags,
            identifiers
        );
        CREATE TABLE files_fts(id, document_id, fulltext);
        """
    )
    conn.execute(
        "INSERT INTO documents_fts VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "doc-1",
            "A Mendeley Paper",
            "Ada Lovelace; Grace Hopper",
            "Demo Conference",
            2025,
            "A cached abstract",
            "mendeley2025",
            "AI; Reading",
            "10.1234/example 2501.01234",
        ),
    )
    conn.execute("INSERT INTO files_fts VALUES(?, ?, ?)", ("file-1", "doc-1", "full text"))
    conn.commit()
    conn.close()

    (userfiles / "file-1.pdf").write_bytes(b"%PDF-1.4\n")


def test_import_mendeley_local_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    root = tmp_path / "Mendeley Reference Manager"
    _make_mendeley_cache(root)

    database = importlib.import_module("backend.app.database")
    mendeley = importlib.import_module("backend.app.mendeley")
    database.init_db()

    detection = mendeley.detect(str(root))
    assert detection["readable"] is True
    assert detection["paperCount"] == 1
    assert detection["fileCount"] == 1

    result = mendeley.import_local(str(root))
    assert result["papers"] == 1
    assert result["createdPapers"] == 1
    assert result["updatedPapers"] == 0
    assert result["files"] == 1
    assert result["createdFiles"] == 1
    assert result["updatedFiles"] == 0

    second_result = mendeley.import_local(str(root))
    assert second_result["papers"] == 1
    assert second_result["createdPapers"] == 0
    assert second_result["updatedPapers"] == 1
    assert second_result["files"] == 1
    assert second_result["createdFiles"] == 0
    assert second_result["updatedFiles"] == 1

    with database.connect() as conn:
        paper = conn.execute("SELECT * FROM papers").fetchone()
        assert paper["title"] == "A Mendeley Paper"
        assert paper["source"] == "mendeley-local"
        assert paper["doi"] == "10.1234/example"
        assert conn.execute("SELECT COUNT(*) AS c FROM paper_files").fetchone()["c"] == 1


def test_mendeley_local_endpoint_records_sync_history(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    root = tmp_path / "Mendeley Reference Manager"
    _make_mendeley_cache(root)

    from backend.app.main import app

    with TestClient(app) as client:
        response = client.post("/mendeley/import-local", json={"path": str(root)})
        assert response.status_code == 200

        history_response = client.get("/sync-history", params={"limit": 5})
        assert history_response.status_code == 200

    history = history_response.json()
    assert len(history) == 1
    run = history[0]
    assert run["source"] == "mendeley-local"
    assert run["action"] == "import-local"
    assert run["status"] == "success"
    assert run["summary"]["papers"] == 1
    assert run["summary"]["createdPapers"] == 1
    assert run["summary"]["files"] == 1
    assert run["created_at"]
