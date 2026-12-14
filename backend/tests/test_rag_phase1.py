from __future__ import annotations

from fastapi.testclient import TestClient


def _insert_paper(conn, title: str, year: str = "2026") -> int:
    from backend.app.database import json_dump, now_iso

    now = now_iso()
    cur = conn.execute(
        """
        INSERT INTO papers(
            title, authors_json, year, doi, arxiv_id, venue, abstract,
            source, external_key, zotero_key, read_status, created_at, updated_at
        ) VALUES(?, ?, ?, NULL, NULL, 'NeurIPS', ?, 'local', NULL, NULL, 'unread', ?, ?)
        """,
        (title, json_dump([{"name": "Grace Hopper", "role": "author"}]), year, f"Abstract of {title}", now, now),
    )
    return int(cur.lastrowid)


def test_page_exact_chunking_contextual_header_and_enhanced_sections(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app import main as main_module

    captured_inputs: list[list[str]] = []

    async def fake_embed(settings, inputs):
        captured_inputs.append(list(inputs))
        return [[0.25] * 8 for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embed)

    parsed_text = (
        "[Page 1]\n"
        + "1. Introduction\n"
        + ("Introductory background sentence on context length. " * 25)
        + "\n\n[Page 2]\n"
        + "3.2 Cross-Modal Alignment\n"
        + "Our alignment module reduces KV cache memory overhead significantly.\n"
        + "\n\n[Page 5]\n"
        + "第5章 实验与结论\n"
        + "我们在显存优化实验上取得了显著提升。\n"
    )

    with TestClient(main_module.app) as client:
        with connect() as conn:
            paper_id = _insert_paper(conn, "Efficient Multimodal Transformers", year="2025")
            now = now_iso()
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/exact-pages.pdf', 'exact-pages.pdf', 'application/pdf', 'h-exact', 5, 'local', 'parsed', ?, ?, ?)
                """,
                (paper_id, parsed_text, now, now),
            )

        sec_resp = client.post(f"/papers/{paper_id}/sections/parse")
        assert sec_resp.status_code == 200
        sections = sec_resp.json()["sections"]
        titles = [s["title"] for s in sections]
        assert "Introduction" in titles
        assert "3.2 Cross-Modal Alignment" in titles
        assert "第5章 实验与结论" in titles
        page_by_title = {s["title"]: s["pageStart"] for s in sections}
        assert page_by_title["3.2 Cross-Modal Alignment"] == 2
        assert page_by_title["第5章 实验与结论"] == 5

        with connect() as conn:
            p5_chunk = conn.execute(
                """
                SELECT page_number, page_end, section_title, content, search_text
                FROM knowledge_chunks
                WHERE paper_id = ? AND source_type = 'text' AND content LIKE '%显存优化实验%'
                """,
                (paper_id,),
            ).fetchone()
            assert p5_chunk is not None
            assert int(p5_chunk["page_number"]) == 5
            assert int(p5_chunk["page_end"]) == 5
            assert p5_chunk["section_title"] == "第5章 实验与结论"
            assert not str(p5_chunk["content"]).startswith("[Paper:")
            assert "[Paper: Efficient Multimodal Transformers (2025)" in str(p5_chunk["search_text"])

        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "qwen3-embedding:0.6b",
                "embeddingDimension": 8,
            },
        ).status_code == 200
        rebuilt = client.post("/knowledge/embeddings/rebuild", json={"limit": 100})
        assert rebuilt.status_code == 200
        assert rebuilt.json()["generated"] > 0
        flat_inputs = [text for batch in captured_inputs for text in batch]
        assert any("Efficient Multimodal Transformers (2025)" in item for item in flat_inputs)


def test_fts5_cjk_bm25_and_qwen3_query_instruction_with_blob_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app import main as main_module

    captured_queries: list[str] = []

    async def fake_embed(settings, inputs):
        captured_queries.extend(inputs)
        return [[1.0, 0.0, 0.0, 0.0] if "Instruct:" in item else [0.5, 0.5, 0.0, 0.0] for item in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embed)

    with TestClient(main_module.app) as client:
        with connect() as conn:
            pid = _insert_paper(conn, "中文长文显存压缩研究", year="2026")
            now = now_iso()
            conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, '/tmp/cjk.pdf', 'cjk.pdf', 'application/pdf', 'h-cjk', 2, 'local', 'parsed', ?, ?, ?)
                """,
                (pid, "[Page 1]\n本文针对大模型推理阶段的显存瓶颈提出了自适应 KV Cache 优化方法。", now, now),
            )

        assert client.post("/knowledge/chunks/rebuild").status_code == 200
        # Chinese query whose exact substring is NOT contiguous in the document ("显存优化" vs "显存瓶颈...优化")
        kw_resp = client.post("/knowledge/chunks/search", json={"query": "显存优化", "limit": 5})
        assert kw_resp.status_code == 200
        assert kw_resp.json()["total"] >= 1
        assert "显存瓶颈" in kw_resp.json()["items"][0]["content"]

        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "ollama",
                "embeddingBaseUrl": "http://127.0.0.1:11434",
                "embeddingModel": "qwen3-embedding:0.6b",
                "embeddingDimension": 1024,
            },
        ).status_code == 200

        emb_rebuild = client.post("/knowledge/embeddings/rebuild", json={"limit": 50})
        assert emb_rebuild.status_code == 200
        with connect() as conn:
            row = conn.execute("SELECT vector_blob, vector_json FROM knowledge_embeddings LIMIT 1").fetchone()
            assert row["vector_blob"] is not None
            assert row["vector_json"] is None

        captured_queries.clear()
        sem_resp = client.post("/knowledge/embeddings/search", json={"query": "显存优化", "limit": 5})
        assert sem_resp.status_code == 200
        assert sem_resp.json()["total"] >= 1
        assert captured_queries
        assert captured_queries[0].startswith("Instruct:")
        assert "Query: 显存优化" in captured_queries[0]


def test_semantic_search_beyond_3000_chunks_and_rrf_dedup_diversity(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))

    from backend.app.database import connect, now_iso
    from backend.app import main as main_module
    from backend.app.rag import encode_vector_blob

    async def fake_embed(settings, inputs):
        return [[1.0, 0.0, 0.0, 0.0] for _ in inputs]

    monkeypatch.setattr(main_module, "_request_embedding_vectors", fake_embed)

    with TestClient(main_module.app) as client:
        assert client.post(
            "/settings/llm",
            json={
                "provider": "openai_compatible",
                "baseUrl": "http://llm.test/v1",
                "model": "chat-model",
                "embeddingProvider": "openai_compatible",
                "embeddingBaseUrl": "http://embed.test/v1",
                "embeddingModel": "mock-rrf",
                "embeddingDimension": 4,
            },
        ).status_code == 200

        with connect() as conn:
            p1 = _insert_paper(conn, "Paper One", year="2025")
            p2 = _insert_paper(conn, "Paper Two", year="2026")
            now = now_iso()

            # Insert 3105 chunks to verify the historical LIMIT 3000 cutoff is gone
            blob_low = encode_vector_blob([0.0, 1.0, 0.0, 0.0])
            blob_high = encode_vector_blob([1.0, 0.0, 0.0, 0.0])

            # Older chunk (#1) with the ONLY high-similarity vector
            cur_old = conn.execute(
                """
                INSERT INTO knowledge_chunks(
                    paper_id, source_type, source_id, chunk_index, page_number,
                    title, content, search_text, content_hash, metadata_json, created_at, updated_at
                ) VALUES(?, 'text', 1, 0, 1, 'old.pdf', 'unique needle target passage', 'unique needle target passage', 'hash-old-target', '{}', '2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z')
                """,
                (p1,),
            )
            old_chunk_id = int(cur_old.lastrowid)
            conn.execute(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_blob, content_hash, status, created_at, updated_at
                ) VALUES(?, 'openai_compatible', 'mock-rrf', 4, ?, 'hash-old-target', 'ready', ?, ?)
                """,
                (old_chunk_id, blob_high, now, now),
            )

            # Insert 3050 newer chunks on paper 1 with orthogonal vectors
            chunk_rows = [
                (p1, "text", 2, i, 2, "filler.pdf", f"filler content {i}", f"filler content {i}", f"h-{i}", "{}", now, now)
                for i in range(1, 3051)
            ]
            conn.executemany(
                """
                INSERT INTO knowledge_chunks(
                    paper_id, source_type, source_id, chunk_index, page_number,
                    title, content, search_text, content_hash, metadata_json, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                chunk_rows,
            )
            inserted = conn.execute(
                "SELECT id, content_hash FROM knowledge_chunks WHERE paper_id = ? AND source_id = 2",
                (p1,),
            ).fetchall()
            conn.executemany(
                """
                INSERT INTO knowledge_embeddings(
                    chunk_id, provider, model, dimension, vector_blob, content_hash, status, created_at, updated_at
                ) VALUES(?, 'openai_compatible', 'mock-rrf', 4, ?, ?, 'ready', ?, ?)
                """,
                [(r["id"], blob_low, r["content_hash"], now, now) for r in inserted],
            )

            # Also add a duplicate section chunk on p1 matching text chunk, plus 1 chunk on p2
            for idx, (pid, stype, sid, content_val, vec_blob) in enumerate(
                [
                    (p1, "section", 10, "unique needle target passage", blob_high),
                    (p2, "text", 20, "second paper needle passage", blob_high),
                ]
            ):
                ch_cur = conn.execute(
                    """
                    INSERT INTO knowledge_chunks(
                        paper_id, source_type, source_id, chunk_index, page_number,
                        title, content, search_text, content_hash, metadata_json, created_at, updated_at
                    ) VALUES(?, ?, ?, 0, 1, 'doc', ?, ?, ?, '{}', ?, ?)
                    """,
                    (pid, stype, sid, content_val, content_val, f"h-dup-{idx}", now, now),
                )
                conn.execute(
                    """
                    INSERT INTO knowledge_embeddings(
                        chunk_id, provider, model, dimension, vector_blob, content_hash, status, created_at, updated_at
                    ) VALUES(?, 'openai_compatible', 'mock-rrf', 4, ?, ?, 'ready', ?, ?)
                    """,
                    (int(ch_cur.lastrowid), vec_blob, f"h-dup-{idx}", now, now),
                )

        sem = client.post("/knowledge/embeddings/search", json={"query": "needle", "limit": 5})
        assert sem.status_code == 200
        hit_ids = {item["id"] for item in sem.json()["items"]}
        assert old_chunk_id in hit_ids

        hybrid = client.post("/knowledge/hybrid-search", json={"query": "needle passage", "limit": 5})
        assert hybrid.status_code == 200
        items = hybrid.json()["items"]
        # Duplicate text vs section of "unique needle target passage" on p1 should be suppressed to 1 copy
        p1_exact = [it for it in items if it["paperId"] == p1 and "unique needle target passage" in it["content"]]
        assert len(p1_exact) == 1
        # Paper Two should also appear cleanly
        assert any(it["paperId"] == p2 for it in items)


def test_ollama_embedding_payload_passes_dimensions_for_qwen3(monkeypatch):
    import httpx
    from backend.app import main as main_module

    captured: dict[str, object] = {}

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"embeddings": [[0.1] * 1024]}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    import asyncio

    vectors = asyncio.run(
        main_module._request_embedding_vectors(
            {
                "embeddingProvider": "ollama",
                "embeddingBaseUrl": "http://127.0.0.1:11434",
                "embeddingModel": "qwen3-embedding:0.6b",
                "embeddingDimension": 1024,
            },
            ["hello"],
        )
    )
    assert len(vectors) == 1
    assert len(vectors[0]) == 1024
    assert captured["url"] == "http://127.0.0.1:11434/api/embed"
    assert captured["json"]["dimensions"] == 1024
