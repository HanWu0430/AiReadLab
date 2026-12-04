from __future__ import annotations

from fastapi.testclient import TestClient


def _create_paper(client: TestClient) -> int:
    imported = client.post(
        "/papers/import/metadata",
        json={"format": "bibtex", "content": "@article{demo, title={Report Version Target}}"},
    )
    assert imported.status_code == 200
    return client.get("/papers", params={"query": "Report Version Target"}).json()[0]["id"]


def test_manual_report_save_snapshots_previous_version(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        paper_id = _create_paper(client)

        first = client.put(f"/papers/{paper_id}/report/pre_read", json={"content": "first draft"})
        assert first.status_code == 200
        assert client.get(f"/papers/{paper_id}/report/pre_read/versions").json() == []

        second = client.put(f"/papers/{paper_id}/report/pre_read", json={"content": "second draft"})
        assert second.status_code == 200

        versions = client.get(f"/papers/{paper_id}/report/pre_read/versions").json()
        assert len(versions) == 1
        assert versions[0]["content"] == "first draft"
        assert versions[0]["provider"] == "manual"
        assert versions[0]["reason"] == "manual_save"
        assert second.json()["reports"]["pre_read"]["content"] == "second draft"


def test_restore_report_version_keeps_current_as_version(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        paper_id = _create_paper(client)
        client.put(f"/papers/{paper_id}/report/reading_report", json={"content": "original report"})
        client.put(f"/papers/{paper_id}/report/reading_report", json={"content": "edited report"})
        version_id = client.get(f"/papers/{paper_id}/report/reading_report/versions").json()[0]["id"]

        restored = client.post(f"/papers/{paper_id}/report/reading_report/versions/{version_id}/restore")

        assert restored.status_code == 200
        assert restored.json()["reports"]["reading_report"]["content"] == "original report"
        versions = client.get(f"/papers/{paper_id}/report/reading_report/versions").json()
        assert versions[0]["content"] == "edited report"
        assert versions[0]["reason"] == "restore"
        assert any(version["content"] == "original report" for version in versions)


def test_finalize_report_and_snapshot_final_before_next_save(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        paper_id = _create_paper(client)
        client.put(f"/papers/{paper_id}/report/reading_report", json={"content": "final candidate"})

        finalized = client.post(f"/papers/{paper_id}/report/reading_report/finalize")

        assert finalized.status_code == 200
        report = finalized.json()["reports"]["reading_report"]
        assert report["status"] == "final"
        assert report["finalized_at"]
        assert finalized.json()["read_status"] == "reported"

        saved = client.put(f"/papers/{paper_id}/report/reading_report", json={"content": "new draft"})
        assert saved.status_code == 200
        assert saved.json()["reports"]["reading_report"]["status"] == "draft"
        assert saved.json()["reports"]["reading_report"]["finalized_at"] is None

        versions = client.get(f"/papers/{paper_id}/report/reading_report/versions").json()
        assert versions[0]["content"] == "final candidate"
        assert versions[0]["status"] == "final"
        assert versions[0]["finalized_at"]
        assert versions[0]["reason"] == "manual_save"


def test_saving_unchanged_final_report_still_snapshots_status_change(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        paper_id = _create_paper(client)
        client.put(f"/papers/{paper_id}/report/pre_read", json={"content": "ready"})
        client.post(f"/papers/{paper_id}/report/pre_read/finalize")

        saved = client.put(f"/papers/{paper_id}/report/pre_read", json={"content": "ready"})

        assert saved.status_code == 200
        assert saved.json()["reports"]["pre_read"]["status"] == "draft"
        versions = client.get(f"/papers/{paper_id}/report/pre_read/versions").json()
        assert len(versions) == 1
        assert versions[0]["content"] == "ready"
        assert versions[0]["status"] == "final"
