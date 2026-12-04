from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from .database import connect, ensure_tags, json_dump, now_iso
from .pdf_tools import file_hash, inspect_pdf


def default_mendeley_root() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", str(Path.home()))) / "Mendeley Reference Manager"
    return Path.home() / ".config" / "Mendeley Reference Manager"


def normalize_root_path(path: str | None = None) -> Path:
    if not path:
        return default_mendeley_root()
    return Path(path)


def detect(path: str | None = None) -> dict[str, Any]:
    root = normalize_root_path(path)
    db_paths = _database_paths(root)
    pdf_paths = _pdf_paths(root)
    result: dict[str, Any] = {
        "path": str(root),
        "exists": root.exists(),
        "readable": False,
        "databaseCount": len(db_paths),
        "paperCount": 0,
        "fileCount": len(pdf_paths),
        "message": "",
    }
    if not root.exists():
        result["message"] = "没有找到 Mendeley Reference Manager 数据目录。"
        return result
    if not db_paths:
        result["message"] = "没有找到 Mendeley 本地索引数据库。"
        return result
    try:
        result["paperCount"] = sum(_count_documents(db_path) for db_path in db_paths)
        result["readable"] = True
        result["message"] = "Mendeley 本地缓存可读。"
    except Exception as exc:
        result["message"] = f"无法读取 Mendeley 本地缓存：{exc}"
    return result


def import_local(path: str | None = None) -> dict[str, Any]:
    root = normalize_root_path(path)
    db_paths = _database_paths(root)
    if not root.exists():
        raise FileNotFoundError(f"Mendeley data directory not found: {root}")
    if not db_paths:
        raise FileNotFoundError(f"Mendeley local databases not found under: {root}")

    counts = {
        "papers": 0,
        "createdPapers": 0,
        "updatedPapers": 0,
        "files": 0,
        "createdFiles": 0,
        "updatedFiles": 0,
        "path": str(root),
    }
    pdf_root = root / "userfiles"
    with connect() as app_conn:
        for db_path in db_paths:
            with connect_readonly(db_path) as mconn:
                file_map = _fetch_files(mconn)
                for document in _fetch_documents(mconn):
                    paper_id, paper_status = _upsert_paper(app_conn, document)
                    ensure_tags(app_conn, paper_id, document["tags"], "mendeley-local")
                    counts["papers"] += 1
                    _bump_sync_status(counts, paper_status, "createdPapers", "updatedPapers")
                    for file_row in file_map.get(document["id"], []):
                        pdf_path = pdf_root / f"{file_row['id']}.pdf"
                        if pdf_path.exists():
                            _, file_status = _upsert_file(app_conn, paper_id, file_row, pdf_path)
                            counts["files"] += 1
                            _bump_sync_status(counts, file_status, "createdFiles", "updatedFiles")
    return counts


def connect_readonly(path: Path) -> sqlite3.Connection:
    uri = "file:" + path.resolve().as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _database_paths(root: Path) -> list[Path]:
    db_root = root / "mrm" / "databases"
    if not db_root.exists():
        return []
    return sorted(db_root.glob("*.db"))


def _pdf_paths(root: Path) -> list[Path]:
    userfiles = root / "userfiles"
    if not userfiles.exists():
        return []
    return sorted(userfiles.glob("*.pdf"))


def _count_documents(conn_or_path: sqlite3.Connection | Path) -> int:
    if isinstance(conn_or_path, Path):
        with connect_readonly(conn_or_path) as conn:
            return _count_documents(conn)
    row = conn_or_path.execute("SELECT COUNT(*) AS count FROM documents_fts").fetchone()
    return int(row["count"] if row else 0)


def _fetch_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, title, authors, source, year, abstract, citation_key, tags, identifiers
        FROM documents_fts
        ORDER BY title
        """
    ).fetchall()
    return [_document(row) for row in rows]


def _fetch_files(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    rows = conn.execute("SELECT id, document_id FROM files_fts").fetchall()
    files: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        files.setdefault(row["document_id"], []).append(dict(row))
    return files


def _document(row: sqlite3.Row) -> dict[str, Any]:
    identifiers = row["identifiers"] or ""
    return {
        "id": row["id"],
        "title": row["title"] or "Untitled Mendeley Item",
        "authors": _parse_authors(row["authors"]),
        "year": _normalize_year(row["year"]),
        "doi": _extract_doi(identifiers),
        "arxiv_id": _extract_arxiv_id(identifiers),
        "venue": row["source"] or None,
        "abstract": row["abstract"] or None,
        "citation_key": row["citation_key"] or None,
        "tags": _parse_tags(row["tags"]),
        "identifiers": identifiers,
    }


def _upsert_paper(conn: sqlite3.Connection, document: dict[str, Any]) -> tuple[int, str]:
    external_key = f"mendeley:{document['id']}"
    now = now_iso()
    existing = conn.execute(
        "SELECT id FROM papers WHERE source = 'mendeley-local' AND external_key = ?",
        (external_key,),
    ).fetchone()
    values = (
        document["title"],
        json_dump(document["authors"]),
        document.get("year"),
        document.get("doi"),
        document.get("arxiv_id"),
        document.get("venue"),
        document.get("abstract"),
        external_key,
        now,
    )
    if existing:
        conn.execute(
            """
            UPDATE papers
            SET title = ?, authors_json = ?, year = ?, doi = ?, arxiv_id = ?,
                venue = ?, abstract = ?, external_key = ?, updated_at = ?
            WHERE id = ?
            """,
            (*values, existing["id"]),
        )
        return int(existing["id"]), "updated"

    cursor = conn.execute(
        """
        INSERT INTO papers(
            title, authors_json, year, doi, arxiv_id, venue, abstract,
            source, external_key, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, 'mendeley-local', ?, ?, ?)
        """,
        (*values[:-1], now, now),
    )
    return int(cursor.lastrowid), "created"


def _upsert_file(conn: sqlite3.Connection, paper_id: int, file_row: dict[str, Any], path: Path) -> tuple[int, str]:
    page_count, parsed_text = inspect_pdf(path)
    now = now_iso()
    existing = conn.execute(
        "SELECT id FROM paper_files WHERE paper_id = ? AND path = ?",
        (paper_id, str(path)),
    ).fetchone()
    values = (
        str(path),
        path.name,
        "application/pdf",
        file_hash(path),
        page_count,
        "parsed" if parsed_text else "pending",
        parsed_text,
        now,
    )
    if existing:
        conn.execute(
            """
            UPDATE paper_files
            SET path = ?, original_name = ?, mime_type = ?, file_hash = ?,
                page_count = ?, parse_status = ?, parsed_text = ?, updated_at = ?
            WHERE id = ?
            """,
            (*values, existing["id"]),
        )
        return int(existing["id"]), "updated"

    cursor = conn.execute(
        """
        INSERT INTO paper_files(
            paper_id, path, original_name, mime_type, file_hash, page_count,
            source, parse_status, parsed_text, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, 'mendeley-local', ?, ?, ?, ?)
        """,
        (paper_id, *values[:-1], now, now),
    )
    return int(cursor.lastrowid), "created"


def _bump_sync_status(counts: dict[str, Any], status: str, created_key: str, updated_key: str) -> None:
    if status == "created":
        counts[created_key] += 1
    elif status == "updated":
        counts[updated_key] += 1


def _parse_authors(value: str | None) -> list[dict[str, str]]:
    if not value:
        return []
    parts = re.split(r"\s*(?:;|\band\b|\|)\s*", value)
    return [{"name": part.strip(), "role": "author"} for part in parts if part.strip()]


def _parse_tags(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in re.split(r"\s*(?:;|,|\|)\s*", value) if part.strip()]


def _normalize_year(value: Any) -> str | None:
    if value in (None, ""):
        return None
    match = re.search(r"(19|20)\d{2}", str(value))
    return match.group(0) if match else None


def _extract_doi(value: str) -> str | None:
    match = re.search(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", value, flags=re.I)
    return match.group(0) if match else None


def _extract_arxiv_id(value: str) -> str | None:
    match = re.search(r"\b\d{4}\.\d{4,5}(?:v\d+)?\b", value)
    return match.group(0) if match else None
