from __future__ import annotations

from fastapi.testclient import TestClient


def test_annotation_position_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    position = {
        "schema": "pdf-text-selection-v1",
        "pageNumber": 1,
        "pageWidth": 612,
        "pageHeight": 792,
        "rects": [{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.04}],
    }

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Annotation Target}, author={Ada Lovelace}, year={2026}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Annotation Target"}).json()[0]["id"]

        created = client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "selected text",
                "translation": "译文",
                "note": "note",
                "pageNumber": 1,
                "color": "#fde047",
                "position": position,
            },
        )
        assert created.status_code == 200
        assert created.json()["position"] == position

        detail = client.get(f"/papers/{paper_id}").json()
        assert detail["annotations"][0]["position"] == position


def test_annotation_merges_duplicate_text_on_same_page(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    position = {
        "schema": "pdf-text-selection-v1",
        "pageNumber": 2,
        "pageWidth": 612,
        "pageHeight": 792,
        "rects": [{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.04}],
    }

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo2, title={Merge Target}, author={Ada Lovelace}, year={2026}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Merge Target"}).json()[0]["id"]

        first = client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "same  selection   text",
                "translation": "第一次翻译",
                "note": "first note",
                "pageNumber": 2,
                "color": "#ef4444",
                "position": position,
            },
        )
        assert first.status_code == 200
        assert "merged" not in first.json()

        second = client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "same selection text",
                "translation": "第二次翻译",
                "note": "",
                "pageNumber": 2,
                "color": "#3b82f6",
                "position": position,
            },
        )
        assert second.status_code == 200
        body = second.json()
        assert body["merged"] is True
        assert body["id"] == first.json()["id"]
        assert body["color"] == "#3b82f6"
        assert body["translation"] == "第二次翻译"
        # Empty note keeps the existing note instead of clearing it.
        assert body["note"] == "first note"

        detail = client.get(f"/papers/{paper_id}").json()
        matching = [item for item in detail["annotations"] if item["page_number"] == 2]
        assert len(matching) == 1

        # A different page keeps creating a separate annotation.
        third = client.post(
            f"/papers/{paper_id}/annotations",
            json={"text": "same selection text", "translation": "", "color": "#facc15", "pageNumber": 3},
        )
        assert third.status_code == 200
        assert "merged" not in third.json()


def test_annotation_update_and_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={
                "format": "bibtex",
                "content": "@article{demo, title={Editable Annotation Target}, author={Ada Lovelace}, year={2026}}",
            },
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Editable Annotation Target"}).json()[0]["id"]

        created = client.post(
            f"/papers/{paper_id}/annotations",
            json={
                "text": "old selected text",
                "translation": "旧译文",
                "note": "old note",
                "pageNumber": 2,
                "color": "#fde047",
            },
        )
        assert created.status_code == 200
        annotation_id = created.json()["id"]

        updated = client.patch(
            f"/papers/{paper_id}/annotations/{annotation_id}",
            json={
                "text": "new selected text",
                "translation": "新译文",
                "note": "new note",
                "pageNumber": 5,
                "color": "#22c55e",
            },
        )
        assert updated.status_code == 200
        assert updated.json()["text"] == "new selected text"
        assert updated.json()["translation"] == "新译文"
        assert updated.json()["note"] == "new note"
        assert updated.json()["page_number"] == 5
        assert updated.json()["color"] == "#22c55e"

        detail = client.get(f"/papers/{paper_id}").json()
        assert detail["annotations"][0]["text"] == "new selected text"

        deleted = client.delete(f"/papers/{paper_id}/annotations/{annotation_id}")
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "id": annotation_id}

        detail_after_delete = client.get(f"/papers/{paper_id}").json()
        assert detail_after_delete["annotations"] == []


def test_annotation_update_rejects_invalid_values(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Invalid Annotation Target}}"},
        )
        assert imported.status_code == 200
        paper_id = client.get("/papers", params={"query": "Invalid Annotation Target"}).json()[0]["id"]
        created = client.post(f"/papers/{paper_id}/annotations", json={"text": "valid text"})
        assert created.status_code == 200
        annotation_id = created.json()["id"]

        empty_text = client.patch(f"/papers/{paper_id}/annotations/{annotation_id}", json={"text": "   "})
        bad_page = client.patch(f"/papers/{paper_id}/annotations/{annotation_id}", json={"pageNumber": 0})
        bad_color = client.patch(f"/papers/{paper_id}/annotations/{annotation_id}", json={"color": "yellow"})
        missing = client.patch(f"/papers/{paper_id}/annotations/999999", json={"note": "missing"})

    assert empty_text.status_code == 400
    assert bad_page.status_code == 400
    assert bad_color.status_code == 400
    assert missing.status_code == 404
