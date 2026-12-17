from __future__ import annotations

import asyncio
import pytest
from fastapi.testclient import TestClient


def test_discovery_search_returns_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "total": 1,
            "results": [
                {
                    "source": "openalex",
                    "externalId": "https://openalex.org/W1",
                    "title": "Neural Retrieval for Papers",
                    "authors": [{"name": "Ada Lovelace", "role": "author"}],
                    "year": "2026",
                    "doi": "10.1000/demo",
                    "venue": "Demo Venue",
                    "abstract": "A paper discovery candidate.",
                    "citationCount": 12,
                    "isOpenAccess": True,
                }
            ],
            "errors": [{"source": "semantic_scholar", "message": "HTTP 429"}],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        response = client.post("/discovery/search", json={"query": "neural retrieval", "source": "auto", "limit": 5})

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["results"][0]["title"] == "Neural Retrieval for Papers"
    assert data["results"][0]["source"] == "openalex"
    assert data["errors"][0]["source"] == "semantic_scholar"


def test_discovery_search_accepts_arxiv_source(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    captured = {}

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        captured.update({"query": query, "source": source, "limit": limit, "year_from": year_from, "year_to": year_to, "arxiv_category": arxiv_category})
        return {
            "query": query,
            "source": source,
            "total": 1,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2606.00001v1",
                    "title": "Fresh arXiv Paper",
                    "authors": [{"name": "New Author", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2606.00001v1",
                    "venue": "cs.CL",
                    "abstract": "A fresh arXiv candidate.",
                    "url": "https://arxiv.org/abs/2606.00001v1",
                    "pdfUrl": "https://arxiv.org/pdf/2606.00001v1",
                    "isOpenAccess": True,
                    "submittedAt": "2026-06-12T00:00:00Z",
                    "categories": ["cs.CL"],
                }
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        response = client.post("/discovery/search", json={"query": "large language model", "source": "arxiv", "limit": 3, "yearFrom": 2026, "arxivCategory": "cs.CL"})

    assert response.status_code == 200
    data = response.json()
    assert captured["source"] == "arxiv"
    assert captured["year_from"] == 2026
    assert captured["arxiv_category"] == "cs.CL"
    assert data["results"][0]["source"] == "arxiv"
    assert data["results"][0]["arxiv_id"] == "2606.00001v1"
    assert data["results"][0]["pdfUrl"].endswith("2606.00001v1")


def test_discovery_search_accepts_category_only_arxiv_query(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    captured = {}

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        captured.update({"query": query, "source": source, "limit": limit, "arxiv_category": arxiv_category})
        return {
            "query": query,
            "source": source,
            "arxivCategory": arxiv_category,
            "total": 1,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2606.00005v1",
                    "title": "Latest Category Paper",
                    "authors": [],
                    "year": "2026",
                    "arxiv_id": "2606.00005v1",
                    "venue": "cs.CL",
                    "pdfUrl": "https://arxiv.org/pdf/2606.00005v1",
                    "isOpenAccess": True,
                }
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        response = client.post("/discovery/search", json={"query": "", "source": "arxiv", "limit": 3, "arxivCategory": "cs.CL"})

    assert response.status_code == 200
    data = response.json()
    assert captured["query"] == ""
    assert captured["source"] == "arxiv"
    assert captured["arxiv_category"] == "cs.CL"
    assert data["arxivCategory"] == "cs.CL"
    assert data["results"][0]["venue"] == "cs.CL"


def test_arxiv_title_query_uses_relevance_phrase_before_latest(monkeypatch):
    from backend.app import discovery

    urls: list[str] = []

    async def fake_fetch_text(url: str) -> str:
        urls.append(url)
        return """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>https://arxiv.org/abs/2606.18217v1</id>
            <updated>2026-06-16T00:00:00Z</updated>
            <published>2026-06-16T00:00:00Z</published>
            <title>Composed Object Retrieval: Object-level Retrieval via Composed Expressions</title>
            <summary>Object-level retrieval with composed expressions.</summary>
            <arxiv:comment>Accepted by CVPR 2026</arxiv:comment>
            <author><name>Ada Lovelace</name></author>
            <arxiv:primary_category term="cs.CV" />
            <category term="cs.CV" />
            <link href="https://arxiv.org/pdf/2606.18217v1" rel="related" type="application/pdf" title="pdf" />
          </entry>
        </feed>"""

    monkeypatch.setattr(discovery, "_fetch_text", fake_fetch_text)

    result = asyncio.run(
        discovery.search_discovery(
            "Composed Object Retrieval: Object-level Retrieval via Composed Expressions",
            source="arxiv",
            limit=12,
            sort="submitted-desc",
        )
    )

    assert result["results"][0]["title"] == "Composed Object Retrieval: Object-level Retrieval via Composed Expressions"
    assert result["results"][0]["arxiv_id"] == "2606.18217v1"
    assert result["results"][0]["comment"] == "Accepted by CVPR 2026"
    assert urls
    assert "sortBy=relevance" in urls[0]
    assert 'ti:"Composed+Object+Retrieval' in urls[0]
    assert any("sortBy=submittedDate" in url for url in urls)


def test_arxiv_native_query_is_passed_without_plain_title_rewrite(monkeypatch):
    from backend.app import discovery

    urls: list[str] = []

    async def fake_fetch_text(url: str) -> str:
        urls.append(url)
        return """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>https://arxiv.org/abs/2508.04424v2</id>
            <updated>2025-08-07T00:00:00Z</updated>
            <published>2025-08-06T00:00:00Z</published>
            <title>Composed Object Retrieval: Object-level Retrieval via Composed Expressions</title>
            <summary>Object-level retrieval with composed expressions.</summary>
            <author><name>Ada Lovelace</name></author>
            <arxiv:primary_category term="cs.CV" />
            <category term="cs.CV" />
          </entry>
        </feed>"""

    monkeypatch.setattr(discovery, "_fetch_text", fake_fetch_text)

    result = asyncio.run(
        discovery.search_discovery(
            'ti:"Composed Object Retrieval" AND cat:cs.CV',
            source="arxiv",
            limit=12,
            sort="relevance",
        )
    )

    assert result["results"][0]["arxiv_id"] == "2508.04424v2"
    assert len(urls) == 1
    assert 'ti:"Composed+Object+Retrieval"+AND+cat:cs.CV' in urls[0]
    assert "sortBy=relevance" in urls[0]
    assert "ti:%22ti:" not in urls[0]


def test_discovery_search_accepts_crossref_source(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    captured = {}

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        captured.update({"query": query, "source": source, "limit": limit, "year_from": year_from, "year_to": year_to})
        return {
            "query": query,
            "source": source,
            "total": 1,
            "results": [
                {
                    "source": "crossref",
                    "externalId": "10.1000/crossref",
                    "title": "Crossref Candidate",
                    "authors": [{"name": "Cross Ref", "role": "author"}],
                    "year": "2025",
                    "doi": "10.1000/crossref",
                    "venue": "Crossref Venue",
                    "isOpenAccess": False,
                }
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        response = client.post("/discovery/search", json={"query": "retrieval augmented generation", "source": "crossref", "limit": 4, "yearFrom": 2024})

    assert response.status_code == 200
    data = response.json()
    assert captured["source"] == "crossref"
    assert captured["year_from"] == 2024
    assert data["results"][0]["source"] == "crossref"
    assert data["results"][0]["doi"] == "10.1000/crossref"


def test_discovery_profile_crud_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    with TestClient(app) as client:
        created = []
        for index in range(3):
            response = client.post(
                "/discovery/profiles",
                json={
                    "name": f"方向 {index + 1}",
                    "query": "large language model",
                    "source": "arxiv",
                    "arxivCategory": "cs.CL",
                    "onlyOpenAccess": True,
                    "onlyWithPdf": index % 2 == 0,
                    "sort": "submitted-desc",
                },
            )
            assert response.status_code == 200
            created.append(response.json())

        listed = client.get("/discovery/profiles")
        updated = client.patch(
            f"/discovery/profiles/{created[0]['id']}",
            json={**created[0], "name": "LLM Agent", "query": "agentic rag"},
        )
        deleted = client.delete(f"/discovery/profiles/{created[1]['id']}")
        listed_after = client.get("/discovery/profiles")

    assert listed.status_code == 200
    assert len(listed.json()) == 3
    assert updated.status_code == 200
    assert updated.json()["name"] == "LLM Agent"
    assert updated.json()["query"] == "agentic rag"
    assert deleted.status_code == 200
    assert [item["id"] for item in listed_after.json()] == [created[0]["id"], created[2]["id"]]


def test_discovery_profile_falls_back_query_to_name_and_validates_constraints(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, init_db, now_iso
    from backend.app import main
    from backend.app.main import app

    captured_queries: list[str] = []

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        captured_queries.append(query)
        return {"query": query, "source": source, "arxivCategory": arxiv_category, "total": 0, "results": [], "errors": []}

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        fallback_created = client.post(
            "/discovery/profiles",
            json={"name": "Composed image retrieval", "query": "", "source": "arxiv"},
        )
        assert fallback_created.status_code == 200
        assert fallback_created.json()["query"] == "Composed image retrieval"

        too_short = client.post(
            "/discovery/profiles",
            json={"name": "A", "query": "", "source": "arxiv"},
        )
        assert too_short.status_code == 400

        bad_years = client.post(
            "/discovery/profiles",
            json={"name": "CIR", "query": "composed image retrieval", "source": "arxiv", "yearFrom": 2026, "yearTo": 2024},
        )
        assert bad_years.status_code == 400

        # 模拟历史遗留数据库中 query 为空、arxiv_category 为 NULL 的研究方向记录
        init_db()
        now = now_iso()
        with connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO discovery_profiles(
                    name, query, source, arxiv_category, year_from, year_to,
                    only_open_access, only_with_pdf, sort, created_at, updated_at
                ) VALUES(?, '', 'arxiv', NULL, NULL, NULL, 0, 0, 'submitted-desc', ?, ?)
                """,
                ("CIR Legacy", now, now),
            )
            legacy_id = int(cursor.lastrowid)

        refreshed = client.post(f"/discovery/profiles/{legacy_id}/refresh")
        assert refreshed.status_code == 200
        assert captured_queries == ["CIR Legacy"]
        healed = next(item for item in client.get("/discovery/profiles").json() if item["id"] == legacy_id)
        assert healed["query"] == "CIR Legacy"


def test_discovery_profile_counts_seed_clear_and_refresh_all(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "arxivCategory": arxiv_category,
            "total": 2,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": f"{query}-1",
                    "title": f"Paper 1 for {query}",
                    "authors": [],
                    "year": "2026",
                    "isOpenAccess": True,
                },
                {
                    "source": "arxiv",
                    "externalId": f"{query}-2",
                    "title": f"Paper 2 for {query}",
                    "authors": [],
                    "year": "2026",
                    "isOpenAccess": True,
                },
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        # 1. 创建订阅时允许省略 name（自动由 query 推导）并直接写入 seedCandidates
        seeded = client.post(
            "/discovery/profiles",
            json={
                "name": "",
                "query": "composed image retrieve",
                "source": "arxiv",
                "seedCandidates": [
                    {"source": "arxiv", "externalId": "seed-keep", "title": "Saved Seed", "authors": []},
                    {"source": "arxiv", "externalId": "seed-drop", "title": "Unkept Seed", "authors": []},
                ],
            },
        )
        assert seeded.status_code == 200
        seeded_data = seeded.json()
        assert seeded_data["name"] == "composed image retrieve"
        assert seeded_data["counts"] == {"total": 2, "new": 2, "saved": 0, "ignored": 0, "imported": 0}
        pid = seeded_data["id"]

        items = client.get("/discovery/candidates", params={"profileId": pid}).json()
        keep_id = next(item["id"] for item in items if item["title"] == "Saved Seed")
        client.patch(f"/discovery/candidates/{keep_id}", json={"status": "saved"})

        # 2. 更新关键词并开启 clearUnkept，应清理 new/ignored，保留 saved
        updated = client.patch(
            f"/discovery/profiles/{pid}",
            json={
                "name": "CIR",
                "query": "composed image retrieval",
                "source": "arxiv",
                "clearUnkept": True,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["counts"] == {"total": 1, "new": 0, "saved": 1, "ignored": 0, "imported": 0}

        # 3. 再创建一个方向，验证 refresh-all 并发刷新多个方向并汇总统计
        second = client.post("/discovery/profiles", json={"query": "agentic rag", "source": "arxiv"}).json()
        batch_refresh = client.post("/discovery/profiles/refresh-all")
        assert batch_refresh.status_code == 200
        batch_data = batch_refresh.json()
        assert batch_data["refreshedProfiles"] == 2
        assert batch_data["newCount"] == 4

        # 4. clear-candidates 端点清理未保留候选但保留已收藏论文
        cleared = client.post(f"/discovery/profiles/{pid}/clear-candidates", json={"mode": "unkept"})
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == 2
        assert cleared.json()["profile"]["counts"]["saved"] == 1
        assert cleared.json()["profile"]["counts"]["new"] == 0
        assert second["id"] in [p["id"] for p in client.get("/discovery/profiles").json()]


def test_discovery_profile_refresh_upserts_candidates_and_preserves_user_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "arxivCategory": arxiv_category,
            "total": 2,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2606.10001v1",
                    "title": "Fresh Agent Paper",
                    "authors": [{"name": "Agent Author", "role": "author"}],
                    "year": "2026",
                    "arxiv_id": "2606.10001v1",
                    "venue": "cs.CL",
                    "comment": "Accepted by ACL 2026",
                    "pdfUrl": "https://arxiv.org/pdf/2606.10001v1",
                    "isOpenAccess": True,
                    "submittedAt": "2026-06-12T00:00:00Z",
                    "categories": ["cs.CL"],
                },
                {
                    "source": "arxiv",
                    "externalId": "2606.10002v1",
                    "title": "Fresh Vision Paper",
                    "authors": [],
                    "year": "2026",
                    "arxiv_id": "2606.10002v1",
                    "venue": "cs.CV",
                    "isOpenAccess": True,
                    "submittedAt": "2026-06-11T00:00:00Z",
                    "categories": ["cs.CV"],
                },
            ],
            "errors": [{"source": "openalex", "message": "HTTP 429"}],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        profile = client.post(
            "/discovery/profiles",
            json={"name": "Agents", "query": "agent", "source": "arxiv", "arxivCategory": "cs.CL", "onlyWithPdf": False},
        ).json()
        first = client.post(f"/discovery/profiles/{profile['id']}/refresh")
        first_items = first.json()["candidates"]
        ignored = client.patch(f"/discovery/candidates/{first_items[0]['id']}", json={"status": "ignored", "note": "not relevant"})
        second = client.post(f"/discovery/profiles/{profile['id']}/refresh")
        candidates = client.get("/discovery/candidates", params={"profileId": profile["id"], "hideIgnored": True}).json()
        only_pdf = client.get("/discovery/candidates", params={"profileId": profile["id"], "onlyWithPdf": True}).json()

    assert first.status_code == 200
    assert first.json()["newCount"] == 2
    assert first.json()["errors"][0]["source"] == "openalex"
    assert ignored.json()["status"] == "ignored"
    assert ignored.json()["note"] == "not relevant"
    assert second.status_code == 200
    assert second.json()["newCount"] == 0
    assert len(second.json()["candidates"]) == 2
    assert next(item for item in second.json()["candidates"] if item["id"] == first_items[0]["id"])["status"] == "ignored"
    assert len(candidates) == 1
    assert len(only_pdf) == 1
    assert only_pdf[0]["pdfUrl"].endswith("2606.10001v1")
    assert only_pdf[0]["comment"] == "Accepted by ACL 2026"


def test_discovery_candidate_status_batch_update(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "total": 2,
            "results": [
                {"source": "arxiv", "externalId": "2606.20001v1", "title": "Candidate One", "authors": [], "arxiv_id": "2606.20001v1"},
                {"source": "arxiv", "externalId": "2606.20002v1", "title": "Candidate Two", "authors": [], "arxiv_id": "2606.20002v1"},
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        profile = client.post("/discovery/profiles", json={"name": "Batch", "query": "batch", "source": "arxiv"}).json()
        refreshed = client.post(f"/discovery/profiles/{profile['id']}/refresh").json()
        ids = [item["id"] for item in refreshed["candidates"]]
        response = client.patch("/discovery/candidates/batch", json={"candidateIds": ids, "status": "saved"})
        saved = client.get("/discovery/candidates", params={"profileId": profile["id"], "status": "saved"}).json()

    assert response.status_code == 200
    assert response.json()["updated"] == 2
    assert {item["status"] for item in saved} == {"saved"}


def test_discovery_pdf_check_missing_url(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    candidate = {"source": "arxiv", "externalId": "2606.41001v1", "title": "No PDF Candidate", "authors": []}

    with TestClient(app) as client:
        response = client.post("/discovery/pdf-check", json={"candidate": candidate})

    assert response.status_code == 200
    data = response.json()["result"]
    assert data["status"] == "missing"
    assert data["ok"] is False
    assert "没有提供 PDF" in data["message"]


def test_discovery_pdf_check_available_with_head(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    calls = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/pdf", "content-length": "2048"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def head(self, url):
            calls.append(("HEAD", url))
            return FakeResponse()

        def get(self, url, headers=None):
            calls.append(("GET", url, headers))
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "Client", FakeClient)

    candidate = {"source": "arxiv", "externalId": "2606.41002v1", "title": "PDF Candidate", "authors": [], "pdfUrl": "https://example.org/paper.pdf"}

    with TestClient(app) as client:
        response = client.post("/discovery/pdf-check", json={"candidate": candidate})

    assert response.status_code == 200
    data = response.json()["result"]
    assert calls == [("HEAD", "https://example.org/paper.pdf")]
    assert data["status"] == "available"
    assert data["ok"] is True
    assert data["httpStatus"] == 200
    assert data["contentType"] == "application/pdf"
    assert data["contentLength"] == 2048


def test_discovery_pdf_check_unauthorized(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    class FakeResponse:
        status_code = 403
        headers = {"content-type": "text/html"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def head(self, url):
            return FakeResponse()

        def get(self, url, headers=None):
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "Client", FakeClient)

    candidate = {"source": "crossref", "externalId": "locked", "title": "Locked PDF", "authors": [], "pdfUrl": "https://example.org/locked.pdf"}

    with TestClient(app) as client:
        response = client.post("/discovery/pdf-check", json={"candidate": candidate})

    assert response.status_code == 200
    data = response.json()["result"]
    assert data["status"] == "unauthorized"
    assert data["ok"] is False
    assert data["httpStatus"] == 403


def test_discovery_candidate_pdf_check_persists_result(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "total": 1,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2606.41003v1",
                    "title": "Persisted PDF Check",
                    "authors": [],
                    "arxiv_id": "2606.41003v1",
                    "pdfUrl": "https://arxiv.org/pdf/2606.41003v1",
                }
            ],
            "errors": [],
        }

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/pdf", "content-length": "4096"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def head(self, url):
            return FakeResponse()

        def get(self, url, headers=None):
            return FakeResponse()

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)
    monkeypatch.setattr(main.httpx, "Client", FakeClient)

    with TestClient(app) as client:
        profile = client.post("/discovery/profiles", json={"name": "PDF Check", "query": "pdf", "source": "arxiv"}).json()
        refreshed = client.post(f"/discovery/profiles/{profile['id']}/refresh").json()
        candidate_id = refreshed["candidates"][0]["id"]
        checked = client.post(f"/discovery/candidates/{candidate_id}/pdf-check")
        listed = client.get("/discovery/candidates", params={"profileId": profile["id"]}).json()

    assert checked.status_code == 200
    assert checked.json()["result"]["status"] == "available"
    assert checked.json()["candidate"]["pdfCheck"]["contentLength"] == 4096
    assert listed[0]["pdfCheck"]["status"] == "available"
    assert listed[0]["pdfCheck"]["httpStatus"] == 200


def test_discovery_category_only_requires_arxiv_source():
    from backend.app.discovery import DiscoveryError, search_discovery

    with pytest.raises(DiscoveryError):
        asyncio.run(search_discovery("", source="openalex", arxiv_category="cs.CL"))


def test_crossref_candidate_normalization():
    from backend.app.discovery import _crossref_item_to_candidate

    candidate = _crossref_item_to_candidate(
        {
            "DOI": "10.1000/CrossRef",
            "title": ["Crossref Paper"],
            "author": [{"given": "Ada", "family": "Lovelace"}],
            "published-online": {"date-parts": [[2026, 6, 12]]},
            "container-title": ["Journal of Discovery"],
            "abstract": "<jats:p>A useful discovery record.</jats:p>",
            "URL": "https://doi.org/10.1000/CrossRef",
            "is-referenced-by-count": 7,
            "link": [{"content-type": "application/pdf", "URL": "https://example.org/paper.pdf"}],
        }
    )

    assert candidate["source"] == "crossref"
    assert candidate["title"] == "Crossref Paper"
    assert candidate["authors"] == [{"name": "Ada Lovelace", "role": "author"}]
    assert candidate["year"] == "2026"
    assert candidate["doi"] == "10.1000/crossref"
    assert candidate["venue"] == "Journal of Discovery"
    assert candidate["abstract"] == "A useful discovery record."
    assert candidate["pdfUrl"] == "https://example.org/paper.pdf"
    assert candidate["isOpenAccess"] is True


def test_openalex_candidate_exposes_open_pdf_url():
    from backend.app.discovery import _openalex_work_to_candidate

    candidate = _openalex_work_to_candidate(
        {
            "id": "https://openalex.org/W1",
            "display_name": "OpenAlex PDF Paper",
            "publication_year": 2026,
            "doi": "https://doi.org/10.1000/openalex",
            "authorships": [{"author": {"display_name": "Open Author"}}],
            "primary_location": {"source": {"display_name": "Open Venue"}},
            "best_oa_location": {"pdf_url": "https://example.org/openalex.pdf"},
            "open_access": {"is_oa": True},
        }
    )

    assert candidate["source"] == "openalex"
    assert candidate["pdfUrl"] == "https://example.org/openalex.pdf"
    assert candidate["isOpenAccess"] is True


def test_discovery_search_marks_existing_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "total": 1,
            "results": [{"source": "openalex", "externalId": "W1", "title": "Existing Discovery Paper", "authors": [], "doi": "10.1000/existing"}],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        imported = client.post(
            "/papers/import/metadata",
            json={"format": "bibtex", "content": "@article{demo, title={Existing Discovery Paper}, doi={10.1000/existing}}"},
        )
        assert imported.status_code == 200
        response = client.post("/discovery/search", json={"query": "existing", "source": "auto", "limit": 5})

    assert response.status_code == 200
    candidate = response.json()["results"][0]
    assert candidate["existingPaperId"] > 0
    assert candidate["existingPaperTitle"] == "Existing Discovery Paper"


def test_discovery_import_creates_and_deduplicates_by_doi(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    candidate = {
        "source": "semantic_scholar",
        "externalId": "paper-1",
        "title": "Imported Discovery Paper",
        "authors": [{"name": "Grace Hopper", "role": "author"}],
        "year": "2025",
        "doi": "10.1000/imported",
        "venue": "Discovery Conf",
        "abstract": "Imported from an external discovery source.",
        "citationCount": 8,
        "isOpenAccess": False,
    }

    with TestClient(app) as client:
        first = client.post("/discovery/import", json={"candidate": candidate})
        second = client.post("/discovery/import", json={"candidate": {**candidate, "abstract": "New abstract"}})
        papers = client.get("/papers", params={"query": "Imported Discovery Paper", "hasFile": "all"}).json()

    assert first.status_code == 200
    assert first.json()["created"] is True
    assert first.json()["paper"]["doi"] == "10.1000/imported"
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert len(papers) == 1


def test_discovery_import_arxiv_candidate_keeps_arxiv_id(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    candidate = {
        "source": "arxiv",
        "externalId": "2606.00002v1",
        "title": "Imported arXiv Paper",
        "authors": [{"name": "arXiv Author", "role": "author"}],
        "year": "2026",
        "arxiv_id": "2606.00002v1",
        "venue": "cs.AI",
        "abstract": "Imported from arXiv.",
        "url": "https://arxiv.org/abs/2606.00002v1",
        "pdfUrl": "https://arxiv.org/pdf/2606.00002v1",
        "isOpenAccess": True,
    }

    with TestClient(app) as client:
        response = client.post("/discovery/import", json={"candidate": candidate})

    assert response.status_code == 200
    data = response.json()
    assert data["created"] is True
    assert data["paper"]["arxiv_id"] == "2606.00002v1"
    assert data["paper"]["venue"] == "cs.AI"


def test_discovery_import_can_request_pdf_download(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    calls = []

    def fake_download(paper_id, metadata, parse_immediately=True):
        calls.append({"paper_id": paper_id, "pdfUrl": metadata.get("pdfUrl")})
        return {"id": 42, "originalName": "2606.00003v1.pdf", "status": "downloaded", "pageCount": 7}

    monkeypatch.setattr(main, "_download_discovery_pdf", fake_download)

    candidate = {
        "source": "arxiv",
        "externalId": "2606.00003v1",
        "title": "arXiv PDF Paper",
        "authors": [],
        "year": "2026",
        "arxiv_id": "2606.00003v1",
        "pdfUrl": "https://arxiv.org/pdf/2606.00003v1",
        "isOpenAccess": True,
    }

    with TestClient(app) as client:
        response = client.post("/discovery/import", json={"candidate": candidate, "downloadPdf": True})

    assert response.status_code == 200
    data = response.json()
    assert data["downloadedFile"]["status"] == "downloaded"
    assert calls[0]["pdfUrl"].endswith("2606.00003v1")


def test_discovery_pdf_download_parses_sections_without_auto_knowledge(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    parsed_text = """
Abstract
This paper studies automatic discovery parsing.

1 Introduction
Discovery imports should immediately become searchable.

Methods
We parse sections after the PDF is downloaded.
"""

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/pdf"}
        content = b"%PDF-1.4\nfake"

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url):
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "Client", FakeClient)
    monkeypatch.setattr(main, "inspect_pdf", lambda path: (3, parsed_text))
    monkeypatch.setattr(main, "file_hash", lambda path: "auto-section-hash")

    candidate = {
        "source": "arxiv",
        "externalId": "2606.90001v1",
        "title": "Auto Section Discovery Paper",
        "authors": [],
        "year": "2026",
        "arxiv_id": "2606.90001v1",
        "pdfUrl": "https://arxiv.org/pdf/2606.90001v1",
        "isOpenAccess": True,
    }

    with TestClient(app) as client:
        response = client.post("/discovery/import", json={"candidate": candidate, "downloadPdf": True})
        paper_id = response.json()["paper"]["id"]
        sections = client.get(f"/papers/{paper_id}/sections")
        search = client.post("/library/search", json={"query": "Discovery", "scope": "sections"})
        chunks = client.get("/knowledge/chunks", params={"paperId": paper_id, "sourceType": "text"})

    assert response.status_code == 200
    data = response.json()
    assert data["downloadedFile"]["status"] == "downloaded"
    assert data["downloadedFile"]["sectionsCreated"] == 0
    assert data["downloadedFile"]["parseQueued"] is True
    assert data["knowledge"] is None
    assert data["knowledgeQueued"] is False
    assert [section["title"] for section in sections.json()["sections"]] == ["Abstract", "Introduction", "Methods"]
    assert search.status_code == 200
    assert search.json()["results"][0]["paperId"] == paper_id
    assert search.json()["results"][0]["type"] == "section"
    assert chunks.status_code == 200
    assert chunks.json()["total"] == 0


def test_discovery_pdf_download_can_queue_knowledge_build(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    parsed_text = """
Abstract
This paper studies optional knowledge building.

1 Introduction
Users can open the PDF before RAG material is needed.
"""

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/pdf"}
        content = b"%PDF-1.4\nfake"

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url):
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "Client", FakeClient)
    monkeypatch.setattr(main, "inspect_pdf", lambda path: (2, parsed_text))
    monkeypatch.setattr(main, "file_hash", lambda path: "optional-knowledge-hash")

    candidate = {
        "source": "arxiv",
        "externalId": "2606.90002v1",
        "title": "Optional Knowledge Discovery Paper",
        "authors": [],
        "year": "2026",
        "arxiv_id": "2606.90002v1",
        "pdfUrl": "https://arxiv.org/pdf/2606.90002v1",
        "isOpenAccess": True,
    }

    with TestClient(app) as client:
        assert client.put("/settings/workspace", json={"workspaceMode": "knowledge"}).status_code == 200
        response = client.post("/discovery/import", json={"candidate": candidate, "downloadPdf": True, "buildKnowledge": True})
        paper_id = response.json()["paper"]["id"]
        chunks = client.get("/knowledge/chunks", params={"paperId": paper_id, "sourceType": "text"})

    assert response.status_code == 200
    data = response.json()
    assert data["downloadedFile"]["status"] == "downloaded"
    assert data["downloadedFile"]["parseQueued"] is True
    assert data["knowledge"] is None
    assert data["knowledgeQueued"] is True
    assert chunks.status_code == 200
    assert chunks.json()["total"] >= 1


def test_existing_arxiv_paper_can_download_pdf_later(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    calls = []

    def fake_download(paper_id, metadata, parse_immediately=True):
        calls.append({"paper_id": paper_id, "pdfUrl": metadata.get("pdfUrl"), "arxiv_id": metadata.get("arxiv_id")})
        return {"id": 84, "originalName": "2606.00004v1.pdf", "status": "downloaded", "pageCount": 9}

    monkeypatch.setattr(main, "_download_discovery_pdf", fake_download)

    candidate = {
        "source": "arxiv",
        "externalId": "2606.00004v1",
        "title": "Later PDF Paper",
        "authors": [],
        "year": "2026",
        "arxiv_id": "2606.00004v1",
    }

    with TestClient(app) as client:
        imported = client.post("/discovery/import", json={"candidate": candidate})
        paper_id = imported.json()["paper"]["id"]
        response = client.post(f"/papers/{paper_id}/download-arxiv-pdf")

    assert response.status_code == 200
    data = response.json()
    assert data["downloadedFile"]["status"] == "downloaded"
    assert data["paper"]["id"] == paper_id
    assert calls[0]["pdfUrl"] == "https://arxiv.org/pdf/2606.00004v1"


def test_discovery_batch_import_summarizes_created_and_existing(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.main import app

    existing = {
        "source": "openalex",
        "externalId": "existing",
        "title": "Existing Batch Paper",
        "authors": [],
        "doi": "10.1000/batch-existing",
    }
    new_candidate = {
        "source": "semantic_scholar",
        "externalId": "new",
        "title": "New Batch Paper",
        "authors": [{"name": "Ada Lovelace", "role": "author"}],
        "year": "2026",
        "doi": "10.1000/batch-new",
    }

    with TestClient(app) as client:
        created_existing = client.post("/discovery/import", json={"candidate": existing})
        assert created_existing.status_code == 200

        response = client.post("/discovery/import/batch", json={"candidates": [existing, new_candidate]})
        papers = client.get("/papers", params={"query": "Batch Paper", "hasFile": "all"}).json()

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert data["created"] == 1
    assert data["existing"] == 1
    assert data["failed"] == 0
    assert {item["status"] for item in data["items"]} == {"created", "existing"}
    assert len(papers) == 2


def test_discovery_batch_import_can_download_pdfs(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    calls = []

    def fake_download(paper_id, metadata, parse_immediately=True):
        calls.append({"paper_id": paper_id, "pdfUrl": metadata.get("pdfUrl")})
        return {"id": paper_id + 100, "originalName": f"{paper_id}.pdf", "status": "downloaded", "pageCount": 5}

    monkeypatch.setattr(main, "_download_discovery_pdf", fake_download)

    candidates = [
        {
            "source": "arxiv",
            "externalId": "2606.00006v1",
            "title": "Batch PDF One",
            "authors": [],
            "year": "2026",
            "arxiv_id": "2606.00006v1",
            "pdfUrl": "https://arxiv.org/pdf/2606.00006v1",
            "isOpenAccess": True,
        },
        {
            "source": "arxiv",
            "externalId": "2606.00007v1",
            "title": "Batch PDF Two",
            "authors": [],
            "year": "2026",
            "arxiv_id": "2606.00007v1",
            "pdfUrl": "https://arxiv.org/pdf/2606.00007v1",
            "isOpenAccess": True,
        },
    ]

    with TestClient(app) as client:
        response = client.post("/discovery/import/batch", json={"candidates": candidates, "downloadPdf": True})

    assert response.status_code == 200
    data = response.json()
    assert data["created"] == 2
    assert len(calls) == 2
    assert all(item["downloadedFile"]["status"] == "downloaded" for item in data["items"])


def test_discovery_import_marks_candidate_imported(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "total": 1,
            "results": [
                {
                    "source": "arxiv",
                    "externalId": "2606.30001v1",
                    "title": "Import Candidate State",
                    "authors": [],
                    "year": "2026",
                    "arxiv_id": "2606.30001v1",
                }
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        profile = client.post("/discovery/profiles", json={"name": "Import State", "query": "state", "source": "arxiv"}).json()
        refreshed = client.post(f"/discovery/profiles/{profile['id']}/refresh").json()
        candidate = refreshed["candidates"][0]
        imported = client.post("/discovery/import", json={"candidate": candidate, "candidateId": candidate["id"]})
        updated = client.get("/discovery/candidates", params={"profileId": profile["id"], "status": "imported"}).json()

    assert imported.status_code == 200
    assert imported.json()["paper"]["id"] == updated[0]["paperId"]
    assert updated[0]["status"] == "imported"


def test_discovery_batch_import_marks_candidates_imported(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    async def fake_search_discovery(query: str, source: str, limit: int, year_from=None, year_to=None, arxiv_category=None, sort="submitted-desc"):
        return {
            "query": query,
            "source": source,
            "total": 2,
            "results": [
                {"source": "arxiv", "externalId": "2606.30002v1", "title": "Batch Import One", "authors": [], "arxiv_id": "2606.30002v1"},
                {"source": "arxiv", "externalId": "2606.30003v1", "title": "Batch Import Two", "authors": [], "arxiv_id": "2606.30003v1"},
            ],
            "errors": [],
        }

    monkeypatch.setattr(main, "search_discovery", fake_search_discovery)

    with TestClient(app) as client:
        profile = client.post("/discovery/profiles", json={"name": "Batch Import State", "query": "state", "source": "arxiv"}).json()
        refreshed = client.post(f"/discovery/profiles/{profile['id']}/refresh").json()
        candidates = refreshed["candidates"]
        response = client.post(
            "/discovery/import/batch",
            json={"candidates": candidates, "candidateIds": [item["id"] for item in candidates]},
        )
        updated = client.get("/discovery/candidates", params={"profileId": profile["id"], "status": "imported"}).json()

    assert response.status_code == 200
    assert response.json()["created"] == 2
    assert len(updated) == 2
    assert all(item["paperId"] for item in updated)


def test_openalex_candidate_extracts_pdf_from_locations_oa_url_and_ids_arxiv():
    from backend.app.discovery import _openalex_work_to_candidate

    # Case 1: primary_location and best_oa_location have pdf_url=None, but locations has arXiv PDF & oa_url is PMLR PDF
    align_like = _openalex_work_to_candidate(
        {
            "id": "https://openalex.org/W3126337491",
            "display_name": "Scaling Up Visual and Vision-Language Representation Learning With Noisy Text Supervision",
            "publication_year": 2021,
            "doi": "https://doi.org/10.48550/arxiv.2102.05918",
            "ids": {
                "openalex": "https://openalex.org/W3126337491",
                "doi": "https://doi.org/10.48550/arxiv.2102.05918",
                "arxiv": "https://arxiv.org/abs/2102.05918",
            },
            "primary_location": {
                "pdf_url": None,
                "landing_page_url": "http://proceedings.mlr.press/v139/jia21b/jia21b.pdf",
                "source": {"display_name": "International Conference on Machine Learning"},
            },
            "best_oa_location": {
                "pdf_url": None,
                "landing_page_url": "http://proceedings.mlr.press/v139/jia21b/jia21b.pdf",
            },
            "open_access": {
                "is_oa": True,
                "oa_url": "http://proceedings.mlr.press/v139/jia21b/jia21b.pdf",
            },
            "locations": [
                {
                    "pdf_url": None,
                    "landing_page_url": "http://proceedings.mlr.press/v139/jia21b/jia21b.pdf",
                    "is_oa": True,
                },
                {
                    "pdf_url": "https://arxiv.org/pdf/2102.05918",
                    "landing_page_url": "http://arxiv.org/abs/2102.05918",
                    "is_oa": True,
                },
            ],
        }
    )
    assert align_like["arxiv_id"] == "2102.05918"
    assert align_like["pdfUrl"] == "https://arxiv.org/pdf/2102.05918"
    assert align_like["pdfUrls"] == [
        "https://arxiv.org/pdf/2102.05918",
        "http://proceedings.mlr.press/v139/jia21b/jia21b.pdf",
    ]
    assert align_like["isOpenAccess"] is True

    # Case 2: Publisher DOI with ids.arxiv and arXiv PDF only in locations[1]
    acm_like = _openalex_work_to_candidate(
        {
            "id": "https://openalex.org/W4408120198",
            "display_name": "Optimizing and Evaluating Enterprise RAG",
            "publication_year": 2025,
            "doi": "https://doi.org/10.1145/3704137.3704181",
            "ids": {
                "doi": "https://doi.org/10.1145/3704137.3704181",
                "arxiv": "https://arxiv.org/abs/2410.12812",
            },
            "primary_location": {"pdf_url": None, "landing_page_url": "https://doi.org/10.1145/3704137.3704181"},
            "best_oa_location": {"pdf_url": None, "landing_page_url": "https://doi.org/10.1145/3704137.3704181"},
            "open_access": {"is_oa": True, "oa_url": "https://doi.org/10.1145/3704137.3704181"},
            "locations": [
                {"pdf_url": None, "landing_page_url": "https://doi.org/10.1145/3704137.3704181", "is_oa": True},
                {"pdf_url": "https://arxiv.org/pdf/2410.12812", "landing_page_url": "http://arxiv.org/abs/2410.12812", "is_oa": True},
            ],
        }
    )
    assert acm_like["arxiv_id"] == "2410.12812"
    assert acm_like["pdfUrl"] == "https://arxiv.org/pdf/2410.12812"
    assert acm_like["pdfUrls"] == ["https://arxiv.org/pdf/2410.12812"]

    # Case 3: Non-arXiv paper with PDF only in open_access.oa_url
    pmlr_only = _openalex_work_to_candidate(
        {
            "id": "https://openalex.org/W123",
            "display_name": "PMLR Only Paper",
            "publication_year": 2023,
            "primary_location": {"pdf_url": None, "landing_page_url": "https://proceedings.mlr.press/v202/demo.html"},
            "best_oa_location": {"pdf_url": None, "landing_page_url": "https://proceedings.mlr.press/v202/demo.html"},
            "open_access": {"is_oa": True, "oa_url": "https://proceedings.mlr.press/v202/demo/demo.pdf"},
        }
    )
    assert pmlr_only["pdfUrl"] == "https://proceedings.mlr.press/v202/demo/demo.pdf"

    # Case 4: Non-PDF landing page only should NOT fabricate pdfUrl
    closed_like = _openalex_work_to_candidate(
        {
            "id": "https://openalex.org/W456",
            "display_name": "Landing Page Only Paper",
            "publication_year": 2024,
            "doi": "https://doi.org/10.1145/12345.67890",
            "primary_location": {"pdf_url": None, "landing_page_url": "https://doi.org/10.1145/12345.67890"},
            "open_access": {"is_oa": False, "oa_url": "https://doi.org/10.1145/12345.67890"},
        }
    )
    assert closed_like["pdfUrl"] is None
    assert closed_like["pdfUrls"] == []


def test_crossref_semantic_scholar_and_dedupe_merge_pdf_urls():
    from backend.app.discovery import (
        _crossref_item_to_candidate,
        _dedupe_candidates,
        _semantic_paper_to_candidate,
    )

    crossref = _crossref_item_to_candidate(
        {
            "DOI": "10.48550/arXiv.2102.05918",
            "title": ["ALIGN Paper"],
            "author": [],
            "issued": {"date-parts": [[2021]]},
        }
    )
    assert crossref["arxiv_id"] == "2102.05918"
    assert crossref["pdfUrl"] == "https://arxiv.org/pdf/2102.05918"

    s2 = _semantic_paper_to_candidate(
        {
            "paperId": "s2-1",
            "title": "Semantic Scholar ArXiv Paper",
            "authors": [],
            "year": 2024,
            "externalIds": {"ArXiv": "2401.00001"},
            "isOpenAccess": False,
        }
    )
    assert s2["arxiv_id"] == "2401.00001"
    assert s2["pdfUrl"] == "https://arxiv.org/pdf/2401.00001"
    assert s2["isOpenAccess"] is True

    merged = _dedupe_candidates(
        [
            {
                "source": "openalex",
                "title": "Shared Paper",
                "doi": "10.1000/shared",
                "pdfUrl": None,
                "pdfUrls": [],
                "isOpenAccess": True,
            },
            {
                "source": "arxiv",
                "title": "Shared Paper",
                "doi": "10.1000/shared",
                "arxiv_id": "2501.12345",
                "pdfUrl": "https://arxiv.org/pdf/2501.12345",
                "pdfUrls": ["https://arxiv.org/pdf/2501.12345"],
                "isOpenAccess": True,
            },
        ]
    )
    assert len(merged) == 1
    assert merged[0]["arxiv_id"] == "2501.12345"
    assert merged[0]["pdfUrl"] == "https://arxiv.org/pdf/2501.12345"


def test_discovery_import_falls_back_to_secondary_and_arxiv_pdf_urls(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    requested_urls: list[str] = []

    class FakeResponse:
        def __init__(self, status_code: int, content_type: str, content: bytes):
            self.status_code = status_code
            self.headers = {"content-type": content_type}
            self.content = content

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url):
            requested_urls.append(url)
            if "paywall.example" in url:
                return FakeResponse(200, "text/html", b"<html><body>Sign in</body></html>")
            return FakeResponse(200, "application/pdf", b"%PDF-1.4\nvalid-pdf-bytes")

    monkeypatch.setattr(main.httpx, "Client", FakeClient)
    monkeypatch.setattr(main, "inspect_pdf", lambda path: (4, "Abstract\nFallback succeeded."))
    monkeypatch.setattr(main, "file_hash", lambda path: "fallback-hash-1")

    # 1. OpenAlex candidate with pdfUrl=None but arxiv_id present -> falls back to arXiv PDF
    candidate_no_pdf_url = {
        "source": "openalex",
        "externalId": "https://openalex.org/W3126337491",
        "title": "OpenAlex Missing pdfUrl With ArXiv Fallback",
        "authors": [{"name": "Chao Jia", "role": "author"}],
        "year": "2021",
        "doi": "10.48550/arxiv.2102.05918",
        "arxiv_id": "2102.05918",
        "pdfUrl": None,
        "isOpenAccess": True,
    }

    # 2. Candidate whose primary pdfUrl serves HTML paywall -> falls back to arXiv PDF
    candidate_html_primary = {
        "source": "openalex",
        "externalId": "https://openalex.org/W999999",
        "title": "Paywall Primary With ArXiv Fallback",
        "authors": [],
        "year": "2025",
        "doi": "10.1145/999999",
        "arxiv_id": "2501.55555",
        "pdfUrl": "https://paywall.example/paper.pdf",
        "pdfUrls": ["https://paywall.example/paper.pdf", "https://arxiv.org/pdf/2501.55555"],
        "isOpenAccess": True,
    }

    with TestClient(app) as client:
        res1 = client.post("/discovery/import", json={"candidate": candidate_no_pdf_url, "downloadPdf": True})
        res2 = client.post("/discovery/import", json={"candidate": candidate_html_primary, "downloadPdf": True})

    assert res1.status_code == 200
    assert res1.json()["downloadedFile"]["status"] == "downloaded"
    assert res1.json()["downloadedFile"]["sourceUrl"] == "https://arxiv.org/pdf/2102.05918"

    assert res2.status_code == 200
    assert res2.json()["downloadedFile"]["status"] == "downloaded"
    assert res2.json()["downloadedFile"]["sourceUrl"] == "https://arxiv.org/pdf/2501.55555"
    assert requested_urls == [
        "https://arxiv.org/pdf/2102.05918",
        "https://paywall.example/paper.pdf",
        "https://arxiv.org/pdf/2501.55555",
    ]


def test_discovery_import_rolls_back_new_paper_when_pdf_download_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app import main
    from backend.app.main import app

    class FakeResponse:
        status_code = 403
        headers = {"content-type": "text/html"}
        content = b"Forbidden"

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url):
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "Client", FakeClient)

    candidate = {
        "source": "openalex",
        "externalId": "https://openalex.org/W403",
        "title": "Blocked PDF Paper",
        "authors": [],
        "year": "2025",
        "doi": "10.1000/blocked-403",
        "pdfUrl": "https://blocked.example/paper.pdf",
        "isOpenAccess": True,
    }

    with TestClient(app) as client:
        res = client.post("/discovery/import", json={"candidate": candidate, "downloadPdf": True})
        papers = client.get("/papers", params={"query": "Blocked PDF Paper", "hasFile": "all"}).json()

    assert res.status_code == 502
    assert papers == []
