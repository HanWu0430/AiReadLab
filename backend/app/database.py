from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


APP_NAME = "PaperReadAgent"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_data_dir() -> Path:
    override = os.environ.get("PAPER_AGENT_DATA_DIR")
    if override:
        root = Path(override)
    elif os.name == "nt":
        root = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
    else:
        root = Path.home() / ".paper_read_agent"
    root.mkdir(parents=True, exist_ok=True)
    (root / "pdfs").mkdir(parents=True, exist_ok=True)
    return root


def get_db_path() -> Path:
    return get_data_dir() / "paper_agent.sqlite"


def get_skills_dir() -> Path:
    skills_dir = get_data_dir() / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    return skills_dir


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            # Skip transient lock contention during journal mode switch; subsequent requests retry.
            pass
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS papers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                authors_json TEXT NOT NULL DEFAULT '[]',
                year TEXT,
                doi TEXT,
                arxiv_id TEXT,
                venue TEXT,
                comment TEXT,
                abstract TEXT,
                source TEXT NOT NULL DEFAULT 'local',
                external_key TEXT,
                zotero_key TEXT,
                read_status TEXT NOT NULL DEFAULT 'unread',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(source, external_key)
            );

            CREATE TABLE IF NOT EXISTS paper_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                original_name TEXT,
                mime_type TEXT,
                file_hash TEXT,
                page_count INTEGER,
                source TEXT NOT NULL DEFAULT 'local',
                parse_status TEXT NOT NULL DEFAULT 'pending',
                parsed_text TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(paper_id, path)
            );

            CREATE TABLE IF NOT EXISTS paper_sections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                file_id INTEGER REFERENCES paper_files(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                level INTEGER NOT NULL DEFAULT 1,
                section_order INTEGER NOT NULL,
                page_start INTEGER,
                page_end INTEGER,
                text TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'heuristic',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_paper_sections_paper_order
            ON paper_sections(paper_id, section_order);

            CREATE TABLE IF NOT EXISTS annotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                file_id INTEGER REFERENCES paper_files(id) ON DELETE SET NULL,
                text TEXT NOT NULL,
                translation TEXT,
                note TEXT,
                page_number INTEGER,
                color TEXT NOT NULL DEFAULT '#facc15',
                position_json TEXT,
                source TEXT NOT NULL DEFAULT 'local',
                external_key TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(source, external_key)
            );

            CREATE TABLE IF NOT EXISTS reading_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                provider TEXT,
                model TEXT,
                status TEXT NOT NULL DEFAULT 'draft',
                finalized_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(paper_id, kind)
            );

            CREATE TABLE IF NOT EXISTS reading_report_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_id INTEGER REFERENCES reading_reports(id) ON DELETE SET NULL,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                provider TEXT,
                model TEXT,
                status TEXT NOT NULL DEFAULT 'draft',
                finalized_at TEXT,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_reading_report_versions_paper_kind
            ON reading_report_versions(paper_id, kind, created_at DESC);

            CREATE TABLE IF NOT EXISTS tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                source TEXT NOT NULL DEFAULT 'local'
            );

            CREATE TABLE IF NOT EXISTS paper_tags (
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                PRIMARY KEY (paper_id, tag_id)
            );

            CREATE TABLE IF NOT EXISTS collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                parent_id INTEGER REFERENCES collections(id) ON DELETE SET NULL,
                source TEXT NOT NULL DEFAULT 'local',
                external_key TEXT,
                UNIQUE(source, external_key)
            );

            CREATE TABLE IF NOT EXISTS paper_collections (
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                PRIMARY KEY (paper_id, collection_id)
            );

            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'success',
                summary_json TEXT NOT NULL DEFAULT '{}',
                message TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_sync_runs_created_at
            ON sync_runs(created_at DESC);

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                source_type TEXT NOT NULL,
                source_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL DEFAULT 0,
                file_id INTEGER REFERENCES paper_files(id) ON DELETE SET NULL,
                page_number INTEGER,
                page_end INTEGER,
                section_title TEXT,
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                search_text TEXT NOT NULL DEFAULT '',
                content_hash TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                source_updated_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(paper_id, source_type, source_id, chunk_index)
            );

            CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_paper_type
            ON knowledge_chunks(paper_id, source_type);

            CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_hash
            ON knowledge_chunks(content_hash);

            CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_updated_at
            ON knowledge_chunks(updated_at);

            CREATE TABLE IF NOT EXISTS knowledge_embeddings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chunk_id INTEGER NOT NULL REFERENCES knowledge_chunks(id) ON DELETE CASCADE,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                dimension INTEGER,
                vector_json TEXT,
                vector_blob BLOB,
                content_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(chunk_id, provider, model)
            );

            CREATE INDEX IF NOT EXISTS idx_knowledge_embeddings_provider_model
            ON knowledge_embeddings(provider, model, status);

            CREATE INDEX IF NOT EXISTS idx_knowledge_embeddings_chunk
            ON knowledge_embeddings(chunk_id);

            CREATE TABLE IF NOT EXISTS discovery_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                query TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'arxiv',
                arxiv_category TEXT,
                year_from INTEGER,
                year_to INTEGER,
                only_open_access INTEGER NOT NULL DEFAULT 0,
                only_with_pdf INTEGER NOT NULL DEFAULT 0,
                sort TEXT NOT NULL DEFAULT 'submitted-desc',
                last_refreshed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS discovery_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id INTEGER NOT NULL REFERENCES discovery_profiles(id) ON DELETE CASCADE,
                candidate_key TEXT NOT NULL,
                source TEXT NOT NULL,
                external_id TEXT,
                title TEXT NOT NULL,
                authors_json TEXT NOT NULL DEFAULT '[]',
                year TEXT,
                doi TEXT,
                arxiv_id TEXT,
                venue TEXT,
                comment TEXT,
                abstract TEXT,
                url TEXT,
                pdf_url TEXT,
                pdf_status TEXT,
                pdf_checked_at TEXT,
                pdf_error TEXT,
                pdf_http_status INTEGER,
                pdf_content_type TEXT,
                pdf_content_length INTEGER,
                citation_count INTEGER,
                is_open_access INTEGER NOT NULL DEFAULT 0,
                submitted_at TEXT,
                candidate_updated_at TEXT,
                categories_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'new',
                note TEXT NOT NULL DEFAULT '',
                paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(profile_id, candidate_key)
            );

            CREATE INDEX IF NOT EXISTS idx_discovery_candidates_profile_status
            ON discovery_candidates(profile_id, status, last_seen_at DESC);

            CREATE TABLE IF NOT EXISTS research_topics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                query TEXT NOT NULL DEFAULT '',
                color TEXT NOT NULL DEFAULT '#287a68',
                summary TEXT NOT NULL DEFAULT '',
                summary_provider TEXT,
                summary_model TEXT,
                summary_updated_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS research_topic_papers (
                topic_id INTEGER NOT NULL REFERENCES research_topics(id) ON DELETE CASCADE,
                paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                note TEXT NOT NULL DEFAULT '',
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (topic_id, paper_id)
            );

            CREATE INDEX IF NOT EXISTS idx_research_topic_papers_paper
            ON research_topic_papers(paper_id, updated_at DESC);

            CREATE TABLE IF NOT EXISTS agent_sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT '新对话',
                scope_type TEXT NOT NULL DEFAULT 'global',
                scope_id INTEGER,
                scope_label TEXT NOT NULL DEFAULT '',
                pinned_skill_id TEXT,
                approval_mode TEXT NOT NULL DEFAULT 'inherit',
                memory_summary TEXT NOT NULL DEFAULT '',
                summary_upto_message_id INTEGER,
                pinned INTEGER NOT NULL DEFAULT 0,
                archived INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_agent_sessions_scope
            ON agent_sessions(scope_type, scope_id, archived, updated_at DESC);

            CREATE TABLE IF NOT EXISTS agent_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
                turn_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                reasoning TEXT NOT NULL DEFAULT '',
                active_skill_id TEXT,
                context_json TEXT NOT NULL DEFAULT '{}',
                citations_json TEXT NOT NULL DEFAULT '[]',
                suggestions_json TEXT NOT NULL DEFAULT '[]',
                provider TEXT,
                model TEXT,
                status TEXT NOT NULL DEFAULT 'completed',
                error TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_agent_messages_session
            ON agent_messages(session_id, id ASC);

            CREATE TABLE IF NOT EXISTS agent_tool_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
                message_id INTEGER REFERENCES agent_messages(id) ON DELETE CASCADE,
                turn_id TEXT NOT NULL,
                call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                arguments_json TEXT NOT NULL DEFAULT '{}',
                result_summary TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'running',
                duration_ms INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_agent_tool_calls_turn
            ON agent_tool_calls(session_id, turn_id, id ASC);

            CREATE TABLE IF NOT EXISTS agent_action_proposals (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
                message_id INTEGER REFERENCES agent_messages(id) ON DELETE CASCADE,
                turn_id TEXT NOT NULL,
                action_type TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                execution_mode TEXT NOT NULL DEFAULT 'confirmed',
                status TEXT NOT NULL DEFAULT 'pending',
                result_json TEXT NOT NULL DEFAULT '{}',
                error TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_agent_actions_session
            ON agent_action_proposals(session_id, status, created_at DESC);

            CREATE TABLE IF NOT EXISTS agent_papertables (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
                message_id INTEGER REFERENCES agent_messages(id) ON DELETE SET NULL,
                turn_id TEXT,
                name TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                query_meta_json TEXT NOT NULL DEFAULT '{}',
                columns_json TEXT NOT NULL DEFAULT '[]',
                rows_json TEXT NOT NULL DEFAULT '[]',
                suggestions_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_agent_papertables_session
            ON agent_papertables(session_id, updated_at DESC);

            CREATE TABLE IF NOT EXISTS agent_skill_trust (
                skill_id TEXT PRIMARY KEY,
                content_sha256 TEXT NOT NULL,
                file_manifest_json TEXT NOT NULL DEFAULT '[]',
                disclaimer_version TEXT NOT NULL DEFAULT 'v1',
                trusted_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS llm_providers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                preset TEXT NOT NULL DEFAULT 'custom',
                protocol TEXT NOT NULL DEFAULT 'openai_compatible',
                base_url TEXT NOT NULL DEFAULT '',
                api_mode TEXT NOT NULL DEFAULT 'chat_completions',
                api_path TEXT NOT NULL DEFAULT '',
                auth_header_name TEXT NOT NULL DEFAULT 'Authorization',
                auth_header_prefix TEXT NOT NULL DEFAULT 'Bearer',
                extra_headers TEXT NOT NULL DEFAULT '',
                extra_body TEXT NOT NULL DEFAULT '',
                default_model TEXT NOT NULL DEFAULT '',
                models_json TEXT NOT NULL DEFAULT '[]',
                enabled INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0,
                last_status TEXT,
                last_latency_ms INTEGER,
                last_checked_at TEXT,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        _ensure_column(conn, "papers", "read_status", "TEXT NOT NULL DEFAULT 'unread'")
        _ensure_column(conn, "annotations", "position_json", "TEXT")
        _ensure_column(conn, "reading_reports", "status", "TEXT NOT NULL DEFAULT 'draft'")
        _ensure_column(conn, "reading_reports", "finalized_at", "TEXT")
        _ensure_column(conn, "reading_report_versions", "status", "TEXT NOT NULL DEFAULT 'draft'")
        _ensure_column(conn, "reading_report_versions", "finalized_at", "TEXT")
        _ensure_column(conn, "discovery_candidates", "candidate_updated_at", "TEXT")
        _ensure_column(conn, "discovery_candidates", "pdf_status", "TEXT")
        _ensure_column(conn, "discovery_candidates", "pdf_checked_at", "TEXT")
        _ensure_column(conn, "discovery_candidates", "pdf_error", "TEXT")
        _ensure_column(conn, "discovery_candidates", "pdf_http_status", "INTEGER")
        _ensure_column(conn, "discovery_candidates", "pdf_content_type", "TEXT")
        _ensure_column(conn, "discovery_candidates", "pdf_content_length", "INTEGER")
        _ensure_column(conn, "discovery_candidates", "comment", "TEXT")
        _ensure_column(conn, "research_topics", "description", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "research_topics", "query", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "research_topics", "color", "TEXT NOT NULL DEFAULT '#287a68'")
        _ensure_column(conn, "research_topics", "summary", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "research_topics", "summary_provider", "TEXT")
        _ensure_column(conn, "research_topics", "summary_model", "TEXT")
        _ensure_column(conn, "research_topics", "summary_updated_at", "TEXT")
        _ensure_column(conn, "research_topic_papers", "note", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "agent_sessions", "model_override", "TEXT NOT NULL DEFAULT 'auto'")
        _ensure_column(conn, "agent_messages", "reasoning", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "agent_messages", "suggestions_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "knowledge_chunks", "page_end", "INTEGER")
        _ensure_column(conn, "knowledge_chunks", "section_title", "TEXT")
        _ensure_column(conn, "knowledge_chunks", "search_text", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "knowledge_embeddings", "vector_blob", "BLOB")
        ensure_library_fts(conn)
        ensure_knowledge_fts(conn)


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def ensure_library_fts(conn: sqlite3.Connection) -> bool:
    """Create the optional FTS5 index table used by library-wide keyword search.

    Some SQLite builds can omit FTS5. The app must keep working in that case, so
    callers treat False as a signal to use the existing LIKE-based fallback.
    """
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS library_fts USING fts5(
                source_type UNINDEXED,
                paper_id UNINDEXED,
                source_id UNINDEXED,
                file_id UNINDEXED,
                page_number UNINDEXED,
                title,
                content,
                file_name,
                report_kind UNINDEXED,
                source UNINDEXED,
                updated_at UNINDEXED,
                tokenize='unicode61'
            )
            """
        )
        return True
    except sqlite3.OperationalError:
        return False


def ensure_knowledge_fts(conn: sqlite3.Connection) -> bool:
    """Create the optional FTS5 index table used by BM25 knowledge chunk search."""
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_chunks_fts USING fts5(
                chunk_id UNINDEXED,
                paper_id UNINDEXED,
                source_type UNINDEXED,
                title,
                paper_title,
                search_terms,
                tokenize='unicode61'
            )
            """
        )
        return True
    except sqlite3.OperationalError:
        return False


def json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def json_load(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def record_sync_run(
    conn: sqlite3.Connection,
    source: str,
    action: str,
    summary: dict[str, Any],
    status: str = "success",
    message: str | None = None,
) -> int:
    cursor = conn.execute(
        """
        INSERT INTO sync_runs(source, action, status, summary_json, message, created_at)
        VALUES(?, ?, ?, ?, ?, ?)
        """,
        (source, action, status, json_dump(summary), message, now_iso()),
    )
    return int(cursor.lastrowid)


def list_sync_runs(conn: sqlite3.Connection, limit: int = 10) -> list[dict[str, Any]]:
    safe_limit = max(1, min(int(limit), 50))
    rows = conn.execute(
        """
        SELECT id, source, action, status, summary_json, message, created_at
        FROM sync_runs
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (safe_limit,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "source": row["source"],
            "action": row["action"],
            "status": row["status"],
            "summary": json_load(row["summary_json"], {}),
            "message": row["message"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def upsert_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        """
        INSERT INTO settings(key, value) VALUES(?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, json_dump(value)),
    )


def get_setting(conn: sqlite3.Connection, key: str, fallback: Any = None) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return fallback
    return json_load(row["value"], fallback)


def ensure_tags(conn: sqlite3.Connection, paper_id: int, tags: Iterable[str], source: str) -> None:
    for tag in sorted({t.strip() for t in tags if t and t.strip()}):
        conn.execute(
            "INSERT OR IGNORE INTO tags(name, source) VALUES(?, ?)",
            (tag, source),
        )
        tag_id = conn.execute("SELECT id FROM tags WHERE name = ?", (tag,)).fetchone()["id"]
        conn.execute(
            "INSERT OR IGNORE INTO paper_tags(paper_id, tag_id) VALUES(?, ?)",
            (paper_id, tag_id),
        )


def replace_tags(conn: sqlite3.Connection, paper_id: int, tags: Iterable[str], source: str = "local") -> None:
    conn.execute("DELETE FROM paper_tags WHERE paper_id = ?", (paper_id,))
    ensure_tags(conn, paper_id, tags, source)


def ensure_collections(conn: sqlite3.Connection, paper_id: int, collections: Iterable[str], source: str) -> None:
    for name in sorted({c.strip() for c in collections if c and c.strip()}):
        external_key = f"{source}:{name.casefold()}"
        row = conn.execute(
            "SELECT id FROM collections WHERE source = ? AND (name = ? OR external_key = ?)",
            (source, name, external_key),
        ).fetchone()
        if row:
            collection_id = row["id"]
        else:
            cursor = conn.execute(
                "INSERT INTO collections(name, parent_id, source, external_key) VALUES(?, NULL, ?, ?)",
                (name, source, external_key),
            )
            collection_id = cursor.lastrowid
        conn.execute(
            "INSERT OR IGNORE INTO paper_collections(paper_id, collection_id) VALUES(?, ?)",
            (paper_id, collection_id),
        )


def replace_collections(
    conn: sqlite3.Connection,
    paper_id: int,
    collections: Iterable[str],
    source: str = "local",
) -> None:
    conn.execute("DELETE FROM paper_collections WHERE paper_id = ?", (paper_id,))
    ensure_collections(conn, paper_id, collections, source)
