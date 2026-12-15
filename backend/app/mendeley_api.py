from __future__ import annotations

import asyncio
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.parse import quote, urljoin

import httpx

from .annotation_positions import normalize_mendeley_positions
from .database import connect, ensure_tags, get_data_dir, get_setting, json_dump, now_iso, upsert_setting
from .mendeley_oauth import TOKEN_URL, build_mendeley_async_client, resolve_system_http_proxy
from .pdf_tools import file_hash, get_pdf_page_size, inspect_pdf, sanitize_pdf_file
from .secrets import load_settings_with_secrets, set_secret


API_BASE = "https://api.mendeley.com"

ACCEPT_DOCUMENT = "application/vnd.mendeley-document.1+json"
ACCEPT_FILE = "application/vnd.mendeley-file.1+json"
ACCEPT_ANNOTATION = "application/vnd.mendeley-annotation.1+json"
ACCEPT_FOLDER = "application/vnd.mendeley-folder.1+json"
ANNOTATION_PAGE_LIMIT = "100"
FILE_DOWNLOAD_TIMEOUT_SECONDS = 300
MAX_FILE_DOWNLOAD_BYTES = 250 * 1024 * 1024
_INFLIGHT_DOWNLOAD_LOCK = threading.Lock()
_INFLIGHT_FILE_DOWNLOADS: dict[str, asyncio.Future[Path]] = {}
_build_mendeley_client = build_mendeley_async_client
_resolve_system_http_proxy = resolve_system_http_proxy


class MendeleyAPIError(RuntimeError):
    def __init__(self, message: str, code: str = "mendeley_api_error", status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


async def sync_library(client: httpx.AsyncClient | None = None, download_files: bool = False) -> dict[str, Any]:
    access_token = await _valid_access_token()
    owns_client = client is None
    if client is None:
        client = _build_mendeley_client(30, follow_redirects=False)
    try:
        documents = await _fetch_collection(client, access_token, "/documents", ACCEPT_DOCUMENT, {"view": "all", "limit": "500"})
        files = await _fetch_collection(client, access_token, "/files", ACCEPT_FILE, {"limit": "500"})
        annotations, annotation_warnings = await _fetch_annotations(client, access_token, documents)
        folders = await _fetch_collection(client, access_token, "/folders", ACCEPT_FOLDER, {"limit": "500"})
        folder_documents = {}
        for folder in folders:
            folder_id = folder.get("id")
            if not folder_id:
                continue
            folder_documents[folder_id] = await _fetch_collection(
                client,
                access_token,
                f"/folders/{quote(str(folder_id), safe='')}/documents",
                ACCEPT_DOCUMENT,
                {"limit": "500"},
            )
        return await _save_sync_result(
            client,
            access_token,
            documents,
            files,
            annotations,
            folders,
            folder_documents,
            download_files,
            annotation_warnings,
        )
    finally:
        if owns_client:
            await client.aclose()


async def _save_sync_result(
    client: httpx.AsyncClient,
    access_token: str,
    documents: list[dict[str, Any]],
    files: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
    folders: list[dict[str, Any]],
    folder_documents: dict[str, list[Any]],
    download_files: bool,
    sync_warnings: list[str] | None = None,
) -> dict[str, Any]:
    file_map: dict[str, list[dict[str, Any]]] = {}
    for item in files:
        document_id = _document_id(item)
        if document_id:
            file_map.setdefault(document_id, []).append(item)

    annotation_map: dict[str, list[dict[str, Any]]] = {}
    for item in annotations:
        document_id = _document_id(item)
        if document_id:
            annotation_map.setdefault(document_id, []).append(item)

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
        "collections": 0,
        "createdCollections": 0,
        "updatedCollections": 0,
        "downloadedFiles": 0,
        "failedDownloads": 0,
        "warnings": list(sync_warnings or []),
    }
    with connect() as conn:
        paper_ids: dict[str, int] = {}
        for document in documents:
            if not document.get("id"):
                continue
            paper_id, paper_status = _upsert_paper(conn, document)
            document_id = str(document["id"])
            paper_ids[document_id] = paper_id
            ensure_tags(conn, paper_id, _string_list(document.get("tags") or document.get("keywords") or []), "mendeley-api")
            counts["papers"] += 1
            _bump_sync_status(counts, paper_status, "createdPapers", "updatedPapers")

            annotation_file_id: int | None = None
            annotation_file_path: Path | None = None
            for file_item in file_map.get(document_id, []):
                path = None
                if download_files and (file_item.get("mime_type") == "application/pdf" or str(file_item.get("file_name") or "").lower().endswith(".pdf")):
                    try:
                        path = await _download_file(client, access_token, file_item)
                        if path:
                            counts["downloadedFiles"] += 1
                    except httpx.HTTPStatusError as exc:
                        counts["failedDownloads"] += 1
                        counts["warnings"].append(_download_error_message(file_item, exc))
                    except (httpx.HTTPError, OSError) as exc:
                        counts["failedDownloads"] += 1
                        counts["warnings"].append(f"{_file_display_name(file_item)} 下载失败：{exc}")
                app_file_id, file_status = _upsert_file(conn, paper_id, file_item, path)
                if annotation_file_id is None and _is_pdf_file_item(file_item):
                    annotation_file_id = app_file_id
                    annotation_file_path = path
                counts["files"] += 1
                _bump_sync_status(counts, file_status, "createdFiles", "updatedFiles")

            for annotation in annotation_map.get(document_id, []):
                annotation_status = _upsert_annotation(conn, paper_id, annotation, annotation_file_id, annotation_file_path)
                counts["annotations"] += 1
                _bump_sync_status(counts, annotation_status, "createdAnnotations", "updatedAnnotations")

        for folder in folders:
            if not folder.get("id"):
                continue
            _, folder_status = _upsert_folder(conn, folder)
            counts["collections"] += 1
            _bump_sync_status(counts, folder_status, "createdCollections", "updatedCollections")
            for item in folder_documents.get(folder["id"], []):
                document_id = _folder_document_id(item)
                paper_id = paper_ids.get(document_id)
                if paper_id:
                    _link_folder(conn, paper_id, folder)

    return counts


async def _valid_access_token() -> str:
    with connect() as conn:
        token = load_settings_with_secrets(conn, "mendeley_oauth", {})
    access_token = token.get("accessToken")
    refresh_token = token.get("refreshToken")
    if not refresh_token:
        raise MendeleyAPIError("Mendeley 尚未连接，请先在设置页完成 OAuth 授权。", "oauth_not_connected", 401)
    if access_token and not _token_expiring(token.get("expiresAt")):
        return access_token
    return await _refresh_access_token(refresh_token)


async def _refresh_access_token(refresh_token: str) -> str:
    with connect() as conn:
        integrations = load_settings_with_secrets(conn, "integrations", {})
    client_id = integrations.get("mendeleyClientId")
    client_secret = integrations.get("mendeleyClientSecret")
    if not client_id or not client_secret:
        raise MendeleyAPIError("缺少 Mendeley Client ID 或 Client Secret，无法刷新 token。", "oauth_credentials_missing", 400)
    async with _build_mendeley_client(20) as client:
        response = await client.post(
            TOKEN_URL,
            data={"grant_type": "refresh_token", "refresh_token": refresh_token},
            auth=(client_id, client_secret),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {400, 401, 403}:
                raise MendeleyAPIError("Mendeley 授权已失效或被拒绝，请断开后重新 OAuth 连接。", "oauth_refresh_failed", 401) from exc
            raise MendeleyAPIError(f"Mendeley token 刷新失败：HTTP {exc.response.status_code}", "oauth_refresh_failed", 502) from exc
        payload = response.json()
    expires_in = int(payload.get("expires_in") or 3600)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    token = {
        "accessToken": payload.get("access_token"),
        "refreshToken": payload.get("refresh_token") or refresh_token,
        "tokenType": payload.get("token_type") or "bearer",
        "expiresAt": expires_at.isoformat(),
    }
    with connect() as conn:
        record: dict[str, Any] = {
            "tokenType": token["tokenType"],
            "expiresAt": token["expiresAt"],
        }
        if token.get("accessToken"):
            if not set_secret("mendeleyAccessToken", token["accessToken"]):
                record["accessToken"] = token["accessToken"]
        if token.get("refreshToken"):
            if not set_secret("mendeleyRefreshToken", token["refreshToken"]):
                record["refreshToken"] = token["refreshToken"]
        upsert_setting(conn, "mendeley_oauth", record)
    if not token["accessToken"]:
        raise MendeleyAPIError("Mendeley token 刷新响应缺少 access_token。", "oauth_refresh_invalid_response", 502)
    return token["accessToken"]


async def download_remote_file(file_item: dict[str, Any]) -> Path:
    file_key = str(file_item.get("id") or _download_destination(file_item))
    loop = asyncio.get_running_loop()
    created_future: asyncio.Future[Path] | None = None
    existing_future: asyncio.Future[Path] | None = None
    with _INFLIGHT_DOWNLOAD_LOCK:
        candidate = _INFLIGHT_FILE_DOWNLOADS.get(file_key)
        if candidate is not None and candidate.get_loop() is loop and not candidate.done():
            existing_future = candidate
        else:
            created_future = loop.create_future()
            _INFLIGHT_FILE_DOWNLOADS[file_key] = created_future
    if existing_future is not None:
        return await asyncio.shield(existing_future)

    assert created_future is not None
    try:
        access_token = await _valid_access_token()
        download_timeout = httpx.Timeout(connect=15.0, read=60.0, write=30.0, pool=15.0)
        async with _build_mendeley_client(download_timeout, follow_redirects=False) as client:
            path = await _download_file(client, access_token, file_item)
        if not path:
            raise MendeleyAPIError("Mendeley 文件下载响应缺少文件内容。", "mendeley_file_download_failed", 502)
        if not created_future.done():
            created_future.set_result(path)
        return path
    except BaseException as exc:
        if not created_future.done():
            created_future.set_exception(exc)
        raise
    finally:
        with _INFLIGHT_DOWNLOAD_LOCK:
            if _INFLIGHT_FILE_DOWNLOADS.get(file_key) is created_future:
                _INFLIGHT_FILE_DOWNLOADS.pop(file_key, None)


def _token_expiring(expires_at: str | None) -> bool:
    if not expires_at:
        return True
    try:
        value = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    return value <= datetime.now(timezone.utc) + timedelta(minutes=2)


async def _fetch_collection(
    client: httpx.AsyncClient,
    access_token: str,
    path: str,
    accept: str,
    params: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    url = urljoin(API_BASE, path)
    request_params = params or {}
    while url:
        response = await client.get(url, headers=_headers(access_token, accept), params=request_params)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise _collection_error(path, exc) from exc
        payload = response.json()
        if isinstance(payload, list):
            items.extend(payload)
        elif payload:
            items.append(payload)
        url = _next_link(response.headers.get("Link"))
        request_params = {}
    return items


async def _fetch_annotations(
    client: httpx.AsyncClient,
    access_token: str,
    documents: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        annotations = await _fetch_collection(client, access_token, "/annotations", ACCEPT_ANNOTATION, {"limit": ANNOTATION_PAGE_LIMIT})
        return annotations, []
    except MendeleyAPIError as exc:
        if exc.code != "mendeley_bad_request":
            raise

    annotations: list[dict[str, Any]] = []
    warnings = ["Mendeley 全量批注接口返回 HTTP 400，已改为按文献逐篇同步批注。"]
    for document in documents:
        document_id = document.get("id")
        if not document_id:
            continue
        try:
            annotations.extend(
                await _fetch_collection(
                    client,
                    access_token,
                    "/annotations",
                    ACCEPT_ANNOTATION,
                    {"document_id": str(document_id), "limit": ANNOTATION_PAGE_LIMIT},
                )
            )
        except MendeleyAPIError as exc:
            if exc.code in {"oauth_expired", "mendeley_permission_denied"}:
                raise
            title = document.get("title") or document_id
            warnings.append(f"《{title}》批注同步跳过：{exc}")
    return _dedupe_items_by_id(annotations), warnings


def _dedupe_items_by_id(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        item_id = item.get("id")
        key = str(item_id) if item_id not in (None, "") else ""
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        deduped.append(item)
    return deduped


def _collection_error(path: str, exc: httpx.HTTPStatusError) -> MendeleyAPIError:
    status = exc.response.status_code
    detail = _response_error_detail(exc.response)
    if status == 401:
        return MendeleyAPIError("Mendeley 授权已过期或被拒绝，请重新 OAuth 连接。", "oauth_expired", 401)
    if status == 403:
        return MendeleyAPIError(f"Mendeley 没有权限读取 {path}，请确认授权 scope 和账号权限。", "mendeley_permission_denied", 403)
    if status == 404:
        return MendeleyAPIError(f"Mendeley API 资源不存在：{path}", "mendeley_not_found", 502)
    if status == 400:
        return MendeleyAPIError(f"Mendeley API 请求参数被拒绝：{path} 返回 HTTP 400{detail}", "mendeley_bad_request", 502)
    return MendeleyAPIError(f"Mendeley API 请求失败：{path} 返回 HTTP {status}{detail}", "mendeley_api_http_error", 502)


def _response_error_detail(response: httpx.Response) -> str:
    preview = re.sub(r"\s+", " ", response.text).strip()
    if not preview:
        return ""
    return f"（响应：{preview[:180]}）"


async def _download_file(client: httpx.AsyncClient, access_token: str, file_item: dict[str, Any]) -> Path | None:
    file_id = file_item.get("id")
    if not file_id:
        return None
    request_url = f"{API_BASE}/files/{file_id}"
    response = await client.get(request_url, headers=_headers(access_token, ACCEPT_FILE), follow_redirects=False)
    if response.status_code in {301, 302, 303, 307, 308}:
        location = response.headers.get("Location")
        if not location:
            return None
        resolved_location = urljoin(request_url, location)
        return await _stream_downloaded_file(client, file_item, resolved_location)
    response.raise_for_status()
    return await asyncio.to_thread(_write_downloaded_file, file_item, response.content)


async def _stream_downloaded_file(client: httpx.AsyncClient, file_item: dict[str, Any], url: str) -> Path:
    dest = _download_destination(file_item)
    temp_dest = dest.with_name(f"{dest.name}.part")
    if temp_dest.exists():
        temp_dest.unlink(missing_ok=True)
    started = perf_counter()
    written = 0
    try:
        async with client.stream("GET", url, follow_redirects=True) as response:
            response.raise_for_status()
            content_length = response.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > MAX_FILE_DOWNLOAD_BYTES:
                        raise MendeleyAPIError("Mendeley 文件过大，已取消下载。", "mendeley_file_too_large", 502)
                except ValueError:
                    pass
            with temp_dest.open("wb") as handle:
                async for chunk in response.aiter_bytes(1024 * 128):
                    if perf_counter() - started > FILE_DOWNLOAD_TIMEOUT_SECONDS:
                        raise MendeleyAPIError("Mendeley PDF 下载超时，请稍后重试。", "mendeley_file_download_timeout", 504)
                    written += len(chunk)
                    if written > MAX_FILE_DOWNLOAD_BYTES:
                        raise MendeleyAPIError("Mendeley 文件过大，已取消下载。", "mendeley_file_too_large", 502)
                    handle.write(chunk)
        if _is_pdf_file_item(file_item):
            await asyncio.to_thread(sanitize_pdf_file, temp_dest)
        temp_dest.replace(dest)
    except Exception:
        if temp_dest.exists():
            temp_dest.unlink(missing_ok=True)
        raise
    return dest


def _write_downloaded_file(file_item: dict[str, Any], content: bytes) -> Path:
    dest = _download_destination(file_item)
    dest.write_bytes(content)
    if _is_pdf_file_item(file_item):
        sanitize_pdf_file(dest)
    return dest


def _download_destination(file_item: dict[str, Any]) -> Path:
    filename = _safe_filename(file_item.get("file_name") or file_item.get("id") or "mendeley-file")
    if not Path(filename).suffix:
        filename += ".pdf" if file_item.get("mime_type") == "application/pdf" else ".bin"
    dest = get_data_dir() / "pdfs" / f"mendeley-{file_item.get('id')}-{filename}"
    return dest


def _file_display_name(file_item: dict[str, Any]) -> str:
    return str(file_item.get("file_name") or file_item.get("id") or "Mendeley 文件")


def _download_error_message(file_item: dict[str, Any], exc: httpx.HTTPStatusError) -> str:
    status = exc.response.status_code
    name = _file_display_name(file_item)
    if status == 401:
        return f"{name} 下载失败：授权已过期，请重新 OAuth 连接。"
    if status == 403:
        return f"{name} 下载失败：当前账号没有文件下载权限。"
    if status == 404:
        return f"{name} 下载失败：Mendeley 云端文件不存在。"
    return f"{name} 下载失败：HTTP {status}"


def _document_id(item: dict[str, Any]) -> str | None:
    value = item.get("document_id") or item.get("documentId") or item.get("document")
    if isinstance(value, dict):
        value = value.get("id")
    if value in (None, ""):
        value = item.get("id") if item.get("type") == "document" else None
    return str(value) if value not in (None, "") else None


def _folder_document_id(item: Any) -> str:
    if isinstance(item, dict):
        value = _document_id(item) or item.get("id") or item.get("document_id")
        return str(value) if value not in (None, "") else ""
    return str(item)


def _headers(access_token: str, accept: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}", "Accept": accept}


def _next_link(value: str | None) -> str | None:
    if not value:
        return None
    for part in value.split(","):
        match = re.search(r"<([^>]+)>;\s*rel=\"next\"", part.strip())
        if match:
            return match.group(1)
    return None


def _upsert_paper(conn: Any, document: dict[str, Any]) -> tuple[int, str]:
    external_key = f"mendeley:{document['id']}"
    identifiers = document.get("identifiers") or {}
    now = now_iso()
    existing = conn.execute(
        "SELECT id FROM papers WHERE source = 'mendeley-api' AND external_key = ?",
        (external_key,),
    ).fetchone()
    values = (
        document.get("title") or "Untitled Mendeley Item",
        json_dump(_authors(document.get("authors") or [])),
        _year(document.get("year")),
        identifiers.get("doi"),
        identifiers.get("arxiv"),
        document.get("source"),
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
        ) VALUES(?, ?, ?, ?, ?, ?, ?, 'mendeley-api', ?, ?, ?)
        """,
        (*values[:-1], now, now),
    )
    return int(cursor.lastrowid), "created"


def _upsert_file(conn: Any, paper_id: int, file_item: dict[str, Any], path: Path | None) -> tuple[int, str]:
    stored_path = str(path) if path else f"mendeley-api://files/{file_item.get('id')}"
    page_count, parsed_text = inspect_pdf(path) if path and path.exists() else (None, "")
    hash_value = file_hash(path) if path and path.exists() else file_item.get("filehash")
    now = now_iso()
    existing = conn.execute(
        "SELECT id FROM paper_files WHERE paper_id = ? AND path = ?",
        (paper_id, stored_path),
    ).fetchone()
    values = (
        stored_path,
        file_item.get("file_name") or f"{file_item.get('id')}.pdf",
        file_item.get("mime_type"),
        hash_value,
        page_count,
        "parsed" if parsed_text else "remote",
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
        ) VALUES(?, ?, ?, ?, ?, ?, 'mendeley-api', ?, ?, ?, ?)
        """,
        (paper_id, *values[:-1], now, now),
    )
    return int(cursor.lastrowid), "created"


def _upsert_annotation(
    conn: Any,
    paper_id: int,
    annotation: dict[str, Any],
    file_id: int | None = None,
    file_path: Path | None = None,
) -> str:
    external_key = f"mendeley:{annotation.get('id')}"
    existing = conn.execute(
        "SELECT id FROM annotations WHERE source = 'mendeley-api' AND external_key = ?",
        (external_key,),
    ).fetchone()
    text = annotation.get("text") or annotation.get("note") or ""
    positions = annotation.get("positions") or []
    page_number = _annotation_page(positions)
    page_size = get_pdf_page_size(file_path, page_number) if file_path else None
    now = now_iso()
    conn.execute(
        """
        INSERT INTO annotations(
            paper_id, file_id, text, translation, note, page_number, color,
            position_json, source, external_key, created_at, updated_at
        ) VALUES(?, ?, ?, NULL, ?, ?, ?, ?, 'mendeley-api', ?, ?, ?)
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
            text or "Mendeley annotation",
            annotation.get("note"),
            page_number,
            _annotation_color(annotation.get("color")),
            _position_json(positions, page_number, page_size),
            external_key,
            now,
            now,
        ),
    )
    return "updated" if existing else "created"


def _upsert_folder(conn: Any, folder: dict[str, Any]) -> tuple[int, str]:
    external_key = f"mendeley:{folder.get('id')}"
    existing = conn.execute(
        "SELECT id FROM collections WHERE source = 'mendeley-api' AND external_key = ?",
        (external_key,),
    ).fetchone()
    conn.execute(
        """
        INSERT INTO collections(name, parent_id, source, external_key)
        VALUES(?, NULL, 'mendeley-api', ?)
        ON CONFLICT(source, external_key) DO UPDATE SET name = excluded.name
        """,
        (folder.get("name") or "Mendeley Folder", external_key),
    )
    collection_id = int(conn.execute("SELECT id FROM collections WHERE source = 'mendeley-api' AND external_key = ?", (external_key,)).fetchone()["id"])
    return collection_id, "updated" if existing else "created"


def _link_folder(conn: Any, paper_id: int, folder: dict[str, Any]) -> None:
    collection_id, _ = _upsert_folder(conn, folder)
    conn.execute(
        "INSERT OR IGNORE INTO paper_collections(paper_id, collection_id) VALUES(?, ?)",
        (paper_id, collection_id),
    )


def _authors(values: list[dict[str, Any]]) -> list[dict[str, str]]:
    authors = []
    for author in values:
        if isinstance(author, str):
            name = author.strip()
        else:
            name = " ".join(part for part in [author.get("first_name"), author.get("last_name")] if part).strip()
            if not name:
                name = str(author.get("name") or "").strip()
        if name:
            authors.append({"name": name, "role": "author"})
    return authors


def _string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        if isinstance(value, str):
            item = value.strip()
        elif isinstance(value, dict):
            item = str(value.get("name") or value.get("value") or "").strip()
        else:
            item = str(value).strip()
        if item:
            result.append(item)
    return result


def _year(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return str(value)


def _annotation_page(positions: list[dict[str, Any]]) -> int | None:
    if not positions:
        return None
    page = positions[0].get("page")
    try:
        return int(page)
    except (TypeError, ValueError):
        return None


def _position_json(positions: Any, page_number: int | None, page_size: tuple[float, float] | None = None) -> str | None:
    position = normalize_mendeley_positions(positions, page_number, page_size)
    return json_dump(position) if position else None


def _annotation_color(value: Any) -> str:
    if isinstance(value, str) and value.startswith("#"):
        return value
    if isinstance(value, dict):
        try:
            return "#{:02x}{:02x}{:02x}".format(int(value.get("r", 250)), int(value.get("g", 204)), int(value.get("b", 21)))
        except (TypeError, ValueError):
            return "#facc15"
    return "#facc15"


def _safe_filename(value: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", value).strip(" .") or "mendeley-file"


def _is_pdf_file_item(file_item: dict[str, Any]) -> bool:
    return file_item.get("mime_type") == "application/pdf" or str(file_item.get("file_name") or "").lower().endswith(".pdf")


def _bump_sync_status(counts: dict[str, int], status: str, created_key: str, updated_key: str) -> None:
    if status == "created":
        counts[created_key] += 1
    elif status == "updated":
        counts[updated_key] += 1
