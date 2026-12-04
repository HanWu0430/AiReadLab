from __future__ import annotations

from fastapi.testclient import TestClient


def _create_demo_paper(client: TestClient, title: str) -> int:
    resp = client.post(
        "/papers/import/metadata",
        json={
            "format": "bibtex",
            "content": f"@article{{k_{abs(hash(title)) % 10000}, title={{{title}}}, author={{Ada Lovelace}}, year={{2026}}, abstract={{Abstract for {title}.}}}}",
        },
    )
    assert resp.status_code == 200
    papers = client.get("/papers", params={"query": title}).json()
    return int(papers[0]["id"])


def test_agent_sessions_scope_isolation_and_crud(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        p1 = _create_demo_paper(client, "Paper Alpha Isolation")
        p2 = _create_demo_paper(client, "Paper Beta Isolation")

        s1 = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": p1, "title": "Alpha 精读"})
        assert s1.status_code == 200
        s1_data = s1.json()
        assert s1_data["scopeType"] == "paper"
        assert s1_data["scopeId"] == p1
        assert s1_data["effectiveApprovalMode"] == "confirm"

        s2 = client.post("/agent/sessions", json={"scopeType": "paper", "scopeId": p2, "approvalMode": "auto_write"})
        assert s2.status_code == 200
        s2_data = s2.json()
        assert s2_data["effectiveApprovalMode"] == "auto_write"

        s_global = client.post("/agent/sessions", json={"scopeType": "global", "title": "全局研究"})
        assert s_global.status_code == 200

        # Filtering by scope isolates strictly
        only_p1 = client.get("/agent/sessions", params={"scopeType": "paper", "scopeId": p1}).json()
        assert [item["id"] for item in only_p1["items"]] == [s1_data["id"]]

        only_p2 = client.get("/agent/sessions", params={"scopeType": "paper", "scopeId": p2}).json()
        assert [item["id"] for item in only_p2["items"]] == [s2_data["id"]]

        all_sessions = client.get("/agent/sessions").json()
        assert all_sessions["total"] == 3

        # Patch title & approvalMode
        patched = client.patch(
            f"/agent/sessions/{s1_data['id']}",
            json={"title": "Alpha 复现笔记", "approvalMode": "full_auto", "pinned": True},
        )
        assert patched.status_code == 200
        assert patched.json()["title"] == "Alpha 复现笔记"
        assert patched.json()["effectiveApprovalMode"] == "full_auto"
        assert patched.json()["pinned"] is True

        # Deleting paper marks session orphaned rather than crashing
        del_paper = client.delete(f"/papers/{p1}")
        assert del_paper.status_code == 200
        after_orphan = client.get(f"/agent/sessions/{s1_data['id']}").json()
        assert after_orphan["scopeOrphaned"] is True

        # Delete session
        del_sess = client.delete(f"/agent/sessions/{s2_data['id']}")
        assert del_sess.status_code == 200
        assert client.get(f"/agent/sessions/{s2_data['id']}").status_code == 404


def test_agent_global_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    from backend.app import main as main_module

    with TestClient(main_module.app) as client:
        default_cfg = client.get("/agent/settings").json()
        assert default_cfg["approvalMode"] == "confirm"
        assert default_cfg["toolMode"] == "auto"

        updated = client.put(
            "/agent/settings",
            json={"approvalMode": "auto_write", "toolMode": "prompt", "maxSteps": 8},
        )
        assert updated.status_code == 200
        assert updated.json()["approvalMode"] == "auto_write"
        assert updated.json()["toolMode"] == "prompt"
        assert updated.json()["maxSteps"] == 8

        # Inheriting sessions pick up updated global approvalMode
        s = client.post("/agent/sessions", json={"scopeType": "library"}).json()
        assert s["approvalMode"] == "inherit"
        assert s["effectiveApprovalMode"] == "auto_write"
