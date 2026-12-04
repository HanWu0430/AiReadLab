from __future__ import annotations

import importlib
import json
import sqlite3
from pathlib import Path


def _make_pdf(path: Path) -> None:
    import fitz  # type: ignore

    doc = fitz.open()
    for _ in range(3):
        doc.new_page(width=612, height=792)
    doc.save(path)
    doc.close()


def _make_zotero_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE itemTypes(itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        CREATE TABLE items(itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, dateAdded TEXT, dateModified TEXT, libraryID INTEGER, key TEXT);
        CREATE TABLE deletedItems(itemID INTEGER, dateDeleted TEXT);
        CREATE TABLE fields(fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE itemData(itemID INTEGER, fieldID INTEGER, valueID INTEGER);
        CREATE TABLE itemDataValues(valueID INTEGER PRIMARY KEY, value TEXT);
        CREATE TABLE creatorTypes(creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT);
        CREATE TABLE creators(creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER);
        CREATE TABLE itemCreators(itemID INTEGER, creatorID INTEGER, creatorTypeID INTEGER, orderIndex INTEGER);
        CREATE TABLE tags(tagID INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE itemTags(itemID INTEGER, tagID INTEGER, type INTEGER);
        CREATE TABLE collections(collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INTEGER, libraryID INTEGER, key TEXT);
        CREATE TABLE collectionItems(collectionID INTEGER, itemID INTEGER, orderIndex INTEGER);
        CREATE TABLE itemNotes(itemID INTEGER, parentItemID INTEGER, note TEXT, title TEXT);
        CREATE TABLE itemAttachments(itemID INTEGER, parentItemID INTEGER, linkMode INTEGER, contentType TEXT, charsetID INTEGER, path TEXT, syncState INTEGER, storageModTime INTEGER, storageHash TEXT, lastProcessedModificationTime INTEGER);
        CREATE TABLE itemAnnotations(itemID INTEGER, parentItemID INTEGER, type TEXT, authorName TEXT, text TEXT, comment TEXT, color TEXT, pageLabel TEXT, sortIndex TEXT, position TEXT, isExternal INTEGER);
        """
    )
    conn.executemany("INSERT INTO itemTypes VALUES(?, ?)", [(1, "journalArticle"), (2, "attachment"), (3, "annotation")])
    conn.executemany("INSERT INTO items VALUES(?, ?, ?, ?, ?, ?)", [(10, 1, "", "", 1, "ABC123"), (20, 2, "", "", 1, "PDFKEY"), (30, 3, "", "", 1, "ANNKEY")])
    conn.executemany("INSERT INTO fields VALUES(?, ?)", [(1, "title"), (2, "date"), (3, "DOI"), (4, "abstractNote"), (5, "publicationTitle")])
    conn.executemany("INSERT INTO itemDataValues VALUES(?, ?)", [(1, "A Test Paper"), (2, "2024"), (3, "10.123/test"), (4, "An abstract"), (5, "Test Journal")])
    conn.executemany("INSERT INTO itemData VALUES(?, ?, ?)", [(10, 1, 1), (10, 2, 2), (10, 3, 3), (10, 4, 4), (10, 5, 5)])
    conn.execute("INSERT INTO creatorTypes VALUES(1, 'author')")
    conn.execute("INSERT INTO creators VALUES(1, 'Ada', 'Lovelace', 0)")
    conn.execute("INSERT INTO itemCreators VALUES(10, 1, 1, 0)")
    conn.execute("INSERT INTO tags VALUES(1, 'AI')")
    conn.execute("INSERT INTO itemTags VALUES(10, 1, 0)")
    conn.execute("INSERT INTO collections VALUES(1, 'Reading', NULL, 1, 'COLL')")
    conn.execute("INSERT INTO collectionItems VALUES(1, 10, 0)")
    conn.execute("INSERT INTO itemAttachments VALUES(20, 10, 1, 'application/pdf', NULL, 'storage:test.pdf', NULL, NULL, 'hash', NULL)")
    conn.execute(
        "INSERT INTO itemAnnotations VALUES(30, 20, 'highlight', '', 'important text', 'note', '#ffd400', '3', '', ?, 0)",
        (json.dumps({"pageIndex": 2, "rects": [[61.2, 601.92, 244.8, 633.6]]}),),
    )
    conn.commit()
    conn.close()


def test_import_zotero_reads_items(tmp_path, monkeypatch):
    monkeypatch.setenv("PAPER_AGENT_DATA_DIR", str(tmp_path / "app"))
    zotero_root = tmp_path / "Zotero"
    (zotero_root / "storage" / "PDFKEY").mkdir(parents=True)
    _make_pdf(zotero_root / "storage" / "PDFKEY" / "test.pdf")
    db_path = zotero_root / "zotero.sqlite"
    _make_zotero_db(db_path)

    database = importlib.import_module("backend.app.database")
    zotero = importlib.import_module("backend.app.zotero")
    database.init_db()

    result = zotero.import_zotero(str(db_path))
    assert result["papers"] == 1
    assert result["createdPapers"] == 1
    assert result["updatedPapers"] == 0
    assert result["files"] == 1
    assert result["createdFiles"] == 1
    assert result["annotations"] == 1
    assert result["createdAnnotations"] == 1
    assert result["createdCollections"] == 1

    second_result = zotero.import_zotero(str(db_path))
    assert second_result["papers"] == 1
    assert second_result["createdPapers"] == 0
    assert second_result["updatedPapers"] == 1
    assert second_result["updatedFiles"] == 1
    assert second_result["updatedAnnotations"] == 1
    assert second_result["updatedCollections"] == 1

    with database.connect() as conn:
        paper = conn.execute("SELECT * FROM papers").fetchone()
        assert paper["title"] == "A Test Paper"
        assert paper["doi"] == "10.123/test"
        assert conn.execute("SELECT COUNT(*) AS c FROM annotations").fetchone()["c"] == 1
        annotation = conn.execute("SELECT * FROM annotations").fetchone()
        assert annotation["page_number"] == 3
        position = json.loads(annotation["position_json"])
        assert position["schema"] == "pdf-text-selection-v1"
        assert position["pageNumber"] == 3
        assert position["pageWidth"] == 612
        assert position["pageHeight"] == 792
        assert position["rects"] == [{"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.04}]
        assert position["source"]["schema"] == "zotero-annotation-position-v1"


def test_zotero_attachment_path_variants(tmp_path, monkeypatch):
    zotero = importlib.import_module("backend.app.zotero")

    zotero_root = tmp_path / "Zotero"
    stored_dir = zotero_root / "storage" / "PDFKEY"
    stored_dir.mkdir(parents=True)
    _make_pdf(stored_dir / "stored.pdf")

    linked_base = tmp_path / "linked library"
    (linked_base / "papers").mkdir(parents=True)
    _make_pdf(linked_base / "papers" / "linked.pdf")

    env_dir = tmp_path / "env-linked"
    env_dir.mkdir()
    _make_pdf(env_dir / "env.pdf")
    monkeypatch.setenv("ZOTERO_TEST_ATTACHMENT_DIR", str(env_dir))

    assert zotero._resolve_attachment_path(zotero_root, {"key": "PDFKEY", "path": "storage:stored.pdf"}) == stored_dir / "stored.pdf"
    assert zotero._resolve_attachment_path(zotero_root, {"key": "LINKKEY", "path": "attachments:papers/linked.pdf"}, linked_base) == linked_base / "papers" / "linked.pdf"
    assert zotero._resolve_attachment_path(zotero_root, {"key": "ENVKEY", "path": "%ZOTERO_TEST_ATTACHMENT_DIR%/env.pdf"}) == env_dir / "env.pdf"

    linked_file_url = (linked_base / "papers" / "linked.pdf").as_uri()
    assert zotero._resolve_attachment_path(zotero_root, {"key": "URLKEY", "path": linked_file_url}) == linked_base / "papers" / "linked.pdf"

    windows_file_url = "file:///Z:/old-drive/project/papers/linked.pdf"
    assert zotero._resolve_attachment_path(zotero_root, {"key": "WINURL", "path": windows_file_url}, linked_base) == linked_base / "papers" / "linked.pdf"

    missing_old_absolute = Path("Z:/old-drive/project/papers/linked.pdf")
    assert zotero._resolve_attachment_path(zotero_root, {"key": "MOVEKEY", "path": str(missing_old_absolute)}, linked_base) == linked_base / "papers" / "linked.pdf"
