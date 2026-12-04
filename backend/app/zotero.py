from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import unquote, urlparse

from .annotation_positions import normalize_zotero_position, normalized_page_number
from .database import connect, ensure_tags, json_dump, now_iso
from .pdf_tools import file_hash, get_pdf_page_size, inspect_pdf


WINDOWS_ABSOLUTE_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")
PERCENT_ENV_VAR_RE = re.compile(r"%([^%]+)%")


def default_zotero_db() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Zotero" / "zotero.sqlite"


def normalize_db_path(path: str | None = None) -> Path:
    if not path:
        return default_zotero_db()
    candidate = Path(path)
    if candidate.is_dir():
        return candidate / "zotero.sqlite"
    return candidate


def connect_readonly(path: Path) -> sqlite3.Connection:
    uri = "file:" + path.resolve().as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def detect(path: str | None = None) -> dict[str, Any]:
    db_path = normalize_db_path(path)
    result: dict[str, Any] = {
        "path": str(db_path),
        "exists": db_path.exists(),
        "readable": False,
        "paperCount": 0,
        "annotationCount": 0,
        "message": "",
    }
    if not db_path.exists():
        result["message"] = "没有找到 Zotero 数据库。"
        return result
    try:
        with connect_readonly(db_path) as conn:
            result["paperCount"] = _count_top_level_items(conn)
            ann = conn.execute("SELECT COUNT(*) AS count FROM itemAnnotations").fetchone()
            result["annotationCount"] = ann["count"] if ann else 0
            result["readable"] = True
            result["message"] = "Zotero 数据库可读。"
    except Exception as exc:
        result["message"] = f"无法读取 Zotero 数据库：{exc}"
    return result


def import_zotero(path: str | None = None) -> dict[str, Any]:
    db_path = normalize_db_path(path)
    if not db_path.exists():
        raise FileNotFoundError(f"Zotero database not found: {db_path}")

    with connect_readonly(db_path) as zconn, connect() as app_conn:
        items = _fetch_items(zconn)
        counts = {
            "papers": 0,
            "createdPapers": 0,
            "updatedPapers": 0,
            "files": 0,
            "createdFiles": 0,
            "updatedFiles": 0,
            "annotations": 0,
            "createdAnnotations": 0,
            "updatedAnnotations": 0,
            "tags": 0,
            "collections": 0,
            "createdCollections": 0,
            "updatedCollections": 0,
        }
        for item in items:
            paper_id, paper_status = _upsert_paper(app_conn, item)
            counts["papers"] += 1
            _bump_sync_status(counts, paper_status, "createdPapers", "updatedPapers")

            ensure_tags(app_conn, paper_id, item["tags"], "zotero")
            counts["tags"] += len(item["tags"])

            for collection in item["collections"]:
                collection_status = _upsert_collection(app_conn, paper_id, collection)
                counts["collections"] += 1
                _bump_sync_status(counts, collection_status, "createdCollections", "updatedCollections")

            linked_base_dir = _linked_attachment_base_dir(zconn, db_path.parent)
            attachment_id_map: dict[int, int] = {}
            for attachment in item["attachments"]:
                app_file_id, file_status = _upsert_file(app_conn, paper_id, attachment, db_path.parent, linked_base_dir)
                attachment_id_map[attachment["itemID"]] = app_file_id
                counts["files"] += 1
                _bump_sync_status(counts, file_status, "createdFiles", "updatedFiles")

            for annotation in item["annotations"]:
                annotation_status = _upsert_annotation(app_conn, paper_id, attachment_id_map.get(annotation["parentItemID"]), annotation)
                if annotation_status != "skipped":
                    counts["annotations"] += 1
                    _bump_sync_status(counts, annotation_status, "createdAnnotations", "updatedAnnotations")

        return {"path": str(db_path), **counts}


def _count_top_level_items(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS count
        FROM items i
        JOIN itemTypes it ON it.itemTypeID = i.itemTypeID
        WHERE it.typeName NOT IN ('attachment', 'note', 'annotation')
          AND i.itemID NOT IN (SELECT itemID FROM deletedItems)
        """
    ).fetchone()
    return row["count"] if row else 0


def _fetch_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT i.itemID, i.libraryID, i.key, i.dateAdded, i.dateModified, it.typeName
        FROM items i
        JOIN itemTypes it ON it.itemTypeID = i.itemTypeID
        WHERE it.typeName NOT IN ('attachment', 'note', 'annotation')
          AND i.itemID NOT IN (SELECT itemID FROM deletedItems)
        ORDER BY i.dateModified DESC
        """
    ).fetchall()
    return [_hydrate_item(conn, row) for row in rows]


def _hydrate_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    item_id = row["itemID"]
    fields = _fetch_fields(conn, item_id)
    attachments = _fetch_attachments(conn, item_id)
    annotations = _fetch_annotations(conn, [attachment["itemID"] for attachment in attachments])
    return {
        "itemID": item_id,
        "libraryID": row["libraryID"] or 0,
        "key": row["key"],
        "typeName": row["typeName"],
        "fields": fields,
        "title": fields.get("title") or fields.get("shortTitle") or "Untitled Zotero Item",
        "authors": _fetch_creators(conn, item_id),
        "year": _extract_year(fields.get("date")),
        "doi": fields.get("DOI") or fields.get("doi"),
        "arxiv_id": fields.get("archiveID") if "arxiv" in (fields.get("archive") or "").lower() else None,
        "venue": fields.get("publicationTitle") or fields.get("conferenceName") or fields.get("proceedingsTitle"),
        "abstract": fields.get("abstractNote"),
        "tags": _fetch_tags(conn, item_id),
        "collections": _fetch_collections(conn, item_id),
        "notes": _fetch_notes(conn, item_id),
        "attachments": attachments,
        "annotations": annotations,
    }


def _fetch_fields(conn: sqlite3.Connection, item_id: int) -> dict[str, str]:
    rows = conn.execute(
        """
        SELECT f.fieldName, v.value
        FROM itemData d
        JOIN fields f ON f.fieldID = d.fieldID
        JOIN itemDataValues v ON v.valueID = d.valueID
        WHERE d.itemID = ?
        """,
        (item_id,),
    ).fetchall()
    return {row["fieldName"]: row["value"] for row in rows}


def _fetch_creators(conn: sqlite3.Connection, item_id: int) -> list[dict[str, str]]:
    rows = conn.execute(
        """
        SELECT c.firstName, c.lastName, c.fieldMode, ct.creatorType
        FROM itemCreators ic
        JOIN creators c ON c.creatorID = ic.creatorID
        JOIN creatorTypes ct ON ct.creatorTypeID = ic.creatorTypeID
        WHERE ic.itemID = ?
        ORDER BY ic.orderIndex
        """,
        (item_id,),
    ).fetchall()
    creators: list[dict[str, str]] = []
    for row in rows:
        name = row["lastName"] if row["fieldMode"] == 1 else " ".join(part for part in [row["firstName"], row["lastName"]] if part)
        if name:
            creators.append({"name": name, "role": row["creatorType"]})
    return creators


def _fetch_tags(conn: sqlite3.Connection, item_id: int) -> list[str]:
    rows = conn.execute(
        """
        SELECT t.name
        FROM itemTags it
        JOIN tags t ON t.tagID = it.tagID
        WHERE it.itemID = ?
        ORDER BY t.name
        """,
        (item_id,),
    ).fetchall()
    return [row["name"] for row in rows]


def _fetch_collections(conn: sqlite3.Connection, item_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT c.collectionID, c.collectionName, c.parentCollectionID, c.libraryID, c.key
        FROM collectionItems ci
        JOIN collections c ON c.collectionID = ci.collectionID
        WHERE ci.itemID = ?
        ORDER BY c.collectionName
        """,
        (item_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _fetch_notes(conn: sqlite3.Connection, item_id: int) -> list[dict[str, str]]:
    rows = conn.execute(
        """
        SELECT n.itemID, n.note, n.title, i.key
        FROM itemNotes n
        JOIN items i ON i.itemID = n.itemID
        WHERE n.parentItemID = ?
        """,
        (item_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _fetch_attachments(conn: sqlite3.Connection, item_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT ia.itemID, ia.parentItemID, ia.linkMode, ia.contentType, ia.path, ia.storageHash, i.key
        FROM itemAttachments ia
        JOIN items i ON i.itemID = ia.itemID
        WHERE ia.parentItemID = ?
          AND (ia.contentType = 'application/pdf' OR lower(ia.path) LIKE '%.pdf%')
        """,
        (item_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _fetch_annotations(conn: sqlite3.Connection, attachment_ids: list[int]) -> list[dict[str, Any]]:
    if not attachment_ids:
        return []
    placeholders = ",".join("?" for _ in attachment_ids)
    rows = conn.execute(
        f"""
        SELECT a.itemID, a.parentItemID, a.type, a.text, a.comment, a.color, a.pageLabel,
               a.sortIndex, a.position, a.isExternal, i.key
        FROM itemAnnotations a
        JOIN items i ON i.itemID = a.itemID
        WHERE a.parentItemID IN ({placeholders})
        """,
        attachment_ids,
    ).fetchall()
    return [dict(row) for row in rows]


def _extract_year(value: str | None) -> str | None:
    if not value:
        return None
    match = re.search(r"(19|20)\d{2}", value)
    return match.group(0) if match else None


def _resolve_attachment_path(zotero_root: Path, attachment: dict[str, Any], linked_base_dir: Path | None = None) -> Path:
    raw = _clean_attachment_path(attachment.get("path"))
    if not raw:
        return zotero_root / "storage" / str(attachment.get("key") or "")

    if raw.startswith("storage:"):
        filename = _trim_prefixed_path(raw, "storage:")
        return zotero_root / "storage" / str(attachment.get("key") or "") / filename

    if raw.startswith("attachments:"):
        relative = _trim_prefixed_path(raw, "attachments:")
        candidates = []
        if linked_base_dir:
            candidates.append(linked_base_dir / relative)
        candidates.extend([zotero_root / relative, zotero_root / "attachments" / relative, zotero_root.parent / relative])
        return _first_existing_path(candidates)

    candidate = _path_from_attachment_value(raw)
    if _is_absolute_attachment_path(candidate):
        if candidate.exists() or not linked_base_dir:
            return candidate
        relocated = _relocate_under_base_dir(candidate, linked_base_dir)
        return relocated or candidate

    return _first_existing_path([zotero_root / candidate, zotero_root.parent / candidate, candidate])


def _clean_attachment_path(value: Any) -> str:
    raw = str(value or "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
        raw = raw[1:-1].strip()
    return _expand_env_vars(raw)


def _trim_prefixed_path(value: str, prefix: str) -> Path:
    return _path_from_attachment_value(value.split(prefix, 1)[1].lstrip("/\\"))


def _path_from_attachment_value(value: str) -> Path:
    if value.lower().startswith("file:"):
        parsed = urlparse(value)
        if parsed.scheme == "file":
            if parsed.netloc and parsed.path:
                return Path(unquote(f"//{parsed.netloc}{parsed.path}"))
            path_text = unquote(parsed.path or parsed.netloc)
            if re.match(r"^/[A-Za-z]:", path_text):
                path_text = path_text[1:]
            return Path(path_text)
    return Path(unquote(value)).expanduser()


def _expand_env_vars(value: str) -> str:
    expanded = os.path.expandvars(value)
    return PERCENT_ENV_VAR_RE.sub(lambda match: os.environ.get(match.group(1), match.group(0)), expanded)


def _is_absolute_attachment_path(path: Path) -> bool:
    text = str(path)
    return path.is_absolute() or WINDOWS_ABSOLUTE_PATH_RE.match(text) is not None or text.startswith("\\\\")


def _first_existing_path(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _relocate_under_base_dir(original: Path, linked_base_dir: Path) -> Path | None:
    parts = _attachment_path_parts(original)
    for index in range(max(len(parts) - 1, 0), 0, -1):
        candidate = linked_base_dir.joinpath(*parts[index:])
        if candidate.exists():
            return candidate
    return None


def _attachment_path_parts(path: Path) -> tuple[str, ...]:
    text = str(path)
    if WINDOWS_ABSOLUTE_PATH_RE.match(text) or text.startswith("\\\\"):
        windows_path = PureWindowsPath(text)
        anchors = {windows_path.anchor, windows_path.drive, windows_path.root}
        return tuple(part for part in windows_path.parts if part not in anchors)
    return path.parts


def _linked_attachment_base_dir(conn: sqlite3.Connection, zotero_root: Path) -> Path | None:
    env_value = os.environ.get("ZOTERO_ATTACHMENT_BASE_DIR") or os.environ.get("ZOTERO_LINKED_ATTACHMENT_BASE_DIR")
    if env_value:
        return Path(_expand_env_vars(env_value)).expanduser()

    table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'settings'",
    ).fetchone()
    if not table:
        return None

    rows = conn.execute(
        """
        SELECT setting, key, value
        FROM settings
        WHERE lower(setting) IN ('baseattachmentpath', 'baseattachmentdirectory', 'linkedattachmentbasedirectory')
           OR lower(key) IN ('baseattachmentpath', 'baseattachmentdirectory', 'linkedattachmentbasedirectory')
           OR lower(key) LIKE '%baseattachment%'
           OR lower(setting) LIKE '%baseattachment%'
        """
    ).fetchall()
    for row in rows:
        path = _setting_path_value(row["value"], zotero_root)
        if path:
            return path
    return None


def _setting_path_value(value: Any, zotero_root: Path) -> Path | None:
    if value is None or isinstance(value, bytes):
        return None
    raw = str(value).strip().strip('"')
    if not raw:
        return None
    candidate = Path(_expand_env_vars(raw)).expanduser()
    return candidate if _is_absolute_attachment_path(candidate) else zotero_root / candidate


def _upsert_paper(conn: sqlite3.Connection, item: dict[str, Any]) -> tuple[int, str]:
    external_key = f"{item['libraryID']}:{item['key']}"
    now = now_iso()
    existing = conn.execute(
        "SELECT id FROM papers WHERE source = 'zotero' AND external_key = ?",
        (external_key,),
    ).fetchone()
    update_values = (
        item["title"],
        json_dump(item["authors"]),
        item.get("year"),
        item.get("doi"),
        item.get("arxiv_id"),
        item.get("venue"),
        item.get("abstract"),
        external_key,
        item["key"],
        now,
    )
    if existing:
        conn.execute(
            """
            UPDATE papers
            SET title = ?, authors_json = ?, year = ?, doi = ?, arxiv_id = ?,
                venue = ?, abstract = ?, external_key = ?, zotero_key = ?, updated_at = ?
            WHERE id = ?
            """,
            (*update_values, existing["id"]),
        )
        return int(existing["id"]), "updated"

    cursor = conn.execute(
        """
        INSERT INTO papers(
            title, authors_json, year, doi, arxiv_id, venue, abstract,
            source, external_key, zotero_key, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, 'zotero', ?, ?, ?, ?)
        """,
        (*update_values[:-1], now, now),
    )
    return int(cursor.lastrowid), "created"


def _upsert_file(
    conn: sqlite3.Connection,
    paper_id: int,
    attachment: dict[str, Any],
    zotero_root: Path,
    linked_base_dir: Path | None = None,
) -> tuple[int, str]:
    path = _resolve_attachment_path(zotero_root, attachment, linked_base_dir)
    page_count, parsed_text = inspect_pdf(path) if path.exists() else (None, "")
    hash_value = file_hash(path) if path.exists() else attachment.get("storageHash")
    now = now_iso()
    existing = conn.execute(
        "SELECT id FROM paper_files WHERE paper_id = ? AND path = ?",
        (paper_id, str(path)),
    ).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE paper_files
            SET original_name = ?, mime_type = ?, file_hash = ?, page_count = ?,
                parse_status = ?, parsed_text = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                path.name,
                attachment.get("contentType"),
                hash_value,
                page_count,
                "parsed" if parsed_text else "pending",
                parsed_text,
                now,
                existing["id"],
            ),
        )
        return int(existing["id"]), "updated"
    cursor = conn.execute(
        """
        INSERT INTO paper_files(
            paper_id, path, original_name, mime_type, file_hash, page_count,
            source, parse_status, parsed_text, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, 'zotero', ?, ?, ?, ?)
        """,
        (
            paper_id,
            str(path),
            path.name,
            attachment.get("contentType"),
            hash_value,
            page_count,
            "parsed" if parsed_text else "pending",
            parsed_text,
            now,
            now,
        ),
    )
    return int(cursor.lastrowid), "created"


def _upsert_collection(conn: sqlite3.Connection, paper_id: int, collection: dict[str, Any]) -> str:
    external_key = f"{collection.get('libraryID') or 0}:{collection.get('key')}"
    existing = conn.execute(
        "SELECT id FROM collections WHERE source = 'zotero' AND external_key = ?",
        (external_key,),
    ).fetchone()
    conn.execute(
        """
        INSERT INTO collections(name, parent_id, source, external_key)
        VALUES(?, NULL, 'zotero', ?)
        ON CONFLICT(source, external_key) DO UPDATE SET name = excluded.name
        """,
        (collection["collectionName"], external_key),
    )
    collection_id = conn.execute(
        "SELECT id FROM collections WHERE source = 'zotero' AND external_key = ?",
        (external_key,),
    ).fetchone()["id"]
    conn.execute(
        "INSERT OR IGNORE INTO paper_collections(paper_id, collection_id) VALUES(?, ?)",
        (paper_id, collection_id),
    )
    return "updated" if existing else "created"


def _upsert_annotation(
    conn: sqlite3.Connection,
    paper_id: int,
    file_id: int | None,
    annotation: dict[str, Any],
) -> str:
    external_key = f"zotero:{annotation['itemID']}:{annotation.get('key')}"
    text = annotation.get("text") or annotation.get("comment") or ""
    if not text.strip():
        return "skipped"
    existing = conn.execute(
        "SELECT id FROM annotations WHERE source = 'zotero' AND external_key = ?",
        (external_key,),
    ).fetchone()
    page_number = normalized_page_number(annotation.get("position")) or _page_label_to_int(annotation.get("pageLabel"))
    page_size = _annotation_page_size(conn, file_id, page_number)
    now = now_iso()
    conn.execute(
        """
        INSERT INTO annotations(
            paper_id, file_id, text, translation, note, page_number, color,
            position_json, source, external_key, created_at, updated_at
        ) VALUES(?, ?, ?, NULL, ?, ?, ?, ?, 'zotero', ?, ?, ?)
        ON CONFLICT(source, external_key) DO UPDATE SET
            text = excluded.text,
            note = excluded.note,
            page_number = excluded.page_number,
            color = excluded.color,
            position_json = excluded.position_json,
            updated_at = excluded.updated_at
        """,
        (
            paper_id,
            file_id,
            text,
            annotation.get("comment"),
            page_number,
            annotation.get("color") or "#facc15",
            _position_json(annotation.get("position"), page_number, page_size),
            external_key,
            now,
            now,
        ),
    )
    return "updated" if existing else "created"


def _bump_sync_status(counts: dict[str, int], status: str, created_key: str, updated_key: str) -> None:
    if status == "created":
        counts[created_key] += 1
    elif status == "updated":
        counts[updated_key] += 1


def _page_label_to_int(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"\d+", value)
    return int(match.group(0)) if match else None


def _annotation_page_size(conn: sqlite3.Connection, file_id: int | None, page_number: int | None) -> tuple[float, float] | None:
    if not file_id:
        return None
    row = conn.execute("SELECT path FROM paper_files WHERE id = ?", (file_id,)).fetchone()
    if not row:
        return None
    return get_pdf_page_size(Path(row["path"]), page_number)


def _position_json(value: str | None, page_number: int | None, page_size: tuple[float, float] | None) -> str | None:
    position = normalize_zotero_position(value, page_number, page_size)
    return json_dump(position) if position else None
