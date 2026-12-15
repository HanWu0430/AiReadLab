from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import sqlite3
from contextlib import asynccontextmanager
from time import perf_counter
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from .database import (
    connect,
    ensure_library_fts,
    ensure_tags,
    get_data_dir,
    get_setting,
    init_db,
    json_dump,
    json_load,
    list_sync_runs,
    now_iso,
    record_sync_run,
    replace_collections,
    replace_tags,
    row_to_dict,
    upsert_setting,
)
from .secrets import (
    delete_secret,
    load_settings_with_secrets,
    migrate_all_secrets,
    persist_secret_fields,
    secrets_backend_label,
)
from .discovery import DiscoveryError
from .discovery import search_discovery
from .llm import DEFAULT_LLM_SETTINGS, LLMError, _safe_error_preview, chat, chat_stream, list_models
from .metadata_enrichment import MetadataEnrichmentError
from .metadata_enrichment import enrich_metadata_for_paper
from .metadata_enrichment import metadata_seed_from_identifier
from .mendeley import detect as detect_mendeley
from .mendeley import import_local as import_mendeley_local
from .mendeley_api import MendeleyAPIError
from .mendeley_api import download_remote_file as download_mendeley_remote_file
from .mendeley_api import sync_library as sync_mendeley_library
from .mendeley_oauth import build_authorization_url
from .mendeley_oauth import disconnect as disconnect_mendeley
from .mendeley_oauth import handle_callback as handle_mendeley_callback
from .mendeley_oauth import status as mendeley_oauth_status
from .pdf_tools import file_hash, infer_pdf_title, inspect_pdf, sanitize_pdf_file
from .rag import (
    KNOWLEDGE_CHUNK_OVERLAP,
    KNOWLEDGE_CHUNK_SIZE,
    apply_rerank_scores,
    build_contextual_header,
    build_rerank_document_text,
    compose_search_text,
    cosine_similarity_with_norm,
    decode_vector_any,
    encode_vector_blob,
    ensure_knowledge_fts_synced,
    estimate_chunk_page,
    extract_sections_enhanced,
    format_embedding_query,
    knowledge_fts_available,
    l2_norm,
    normalize_chunk_content,
    parse_rerank_response,
    rrf_fuse_and_rank,
    search_knowledge_fts_rows,
    split_knowledge_text,
    split_knowledge_text_page_aware,
    sync_knowledge_fts_paper,
)
from .zotero import detect as detect_zotero
from .zotero import import_zotero


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    init_db()
    with connect() as conn:
        _get_workspace_mode(conn)
        migrate_all_secrets(conn)
    yield


app = FastAPI(title="AiReadLab API", lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ],
    allow_origin_regex=r"^http://(127\.0\.0\.1|localhost):\d+$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


READ_STATUSES = {"unread", "skimming", "reading", "read", "reported"}
REPORT_KINDS = {"pre_read", "reading_report"}
PROMPT_LENGTH_WARNING_CHARS = 24_000
PROMPT_LENGTH_DANGER_CHARS = 48_000
TEMPLATE_LENGTH_WARNING_CHARS = 12_000

DEFAULT_PRE_READ_SYSTEM = (
    "你是研究生论文预读助手。请用中文输出结构稳定的 Markdown 预读卡片。"
    "只根据提供的论文资料作答；材料不足时明确写“材料不足”，不要补编细节。"
)

DEFAULT_PRE_READ_TEMPLATE = (
    "请基于下面资料生成预读卡片，严格使用这些一级标题，标题不要改名：\n\n"
    "# 预读卡片\n"
    "## 1. TL;DR\n"
    "- 用 2-3 句话说明这篇论文解决什么问题、用什么办法、最值得先看的点。\n"
    "## 2. 研究问题\n"
    "- 列出论文要解决的核心问题；如果只能从标题/摘要推断，请标注“推断”。\n"
    "## 3. 背景和动机\n"
    "- 说明为什么这个问题重要，以及前人方法可能存在什么缺口。\n"
    "## 4. 核心贡献\n"
    "- 用项目符号列出 2-5 条贡献，每条尽量对应论文中的证据。\n"
    "## 5. 方法速览\n"
    "- 概括模型/算法/实验设计/理论框架；材料不足时写“材料不足”。\n"
    "## 6. 实验与数据\n"
    "- 提取数据集、指标、对比方法、主要结果；缺失则明确缺失。\n"
    "## 7. 预读路线\n"
    "- 给出建议阅读顺序：先看哪些图表/章节，再看哪些细节。\n"
    "## 8. 精读问题清单\n"
    "- 给出 5-8 个精读时要验证的问题。\n\n"
    "{paper_context}"
)

DEFAULT_READING_REPORT_SYSTEM = (
    "你是严谨的论文阅读报告助手。请用中文写作，输出可长期保存的 Markdown 阅读报告。"
    "必须区分论文原文证据、用户批注和你的推断；没有证据时明确标注“不确定”。"
)

DEFAULT_READING_REPORT_TEMPLATE = (
    "请基于下面资料生成阅读报告，严格使用这些一级标题，标题不要改名：\n\n"
    "# 阅读报告\n"
    "## 1. 基础信息\n"
    "- 标题、作者、年份、发表 venue、DOI/arXiv。\n"
    "## 2. 一句话结论\n"
    "- 用一句话说明这篇论文的核心价值。\n"
    "## 3. 研究动机与问题定义\n"
    "- 说明问题背景、研究缺口、本文试图回答的问题。\n"
    "## 4. 方法与技术路线\n"
    "- 按步骤解释方法。优先使用论文资料中的术语，不确定处标注“不确定”。\n"
    "## 5. 实验设计与结果\n"
    "- 总结数据集、指标、对比基线、消融实验和主要结论；资料不足就列为待补。\n"
    "## 6. 主要贡献\n"
    "- 列出贡献，并说明每条贡献依赖哪些证据。\n"
    "## 7. 局限与风险\n"
    "- 至少列出 3 条局限或适用边界；不能确认时写“可能”。\n"
    "## 8. 我的批注证据\n"
    "- 整理用户批注、笔记、翻译，保留页码信息。\n"
    "## 9. 可引用点\n"
    "- 给出适合写进开题/综述/论文的中文表述，每条说明证据来源。\n"
    "## 10. 后续行动\n"
    "- 给出复现、延伸阅读、对比实验或写作引用上的下一步。\n\n"
    "{paper_context}\n\n"
    "{annotation_evidence}"
)

DEFAULT_REPORT_TEMPLATES = {
    "preReadSystem": DEFAULT_PRE_READ_SYSTEM,
    "preReadTemplate": DEFAULT_PRE_READ_TEMPLATE,
    "readingReportSystem": DEFAULT_READING_REPORT_SYSTEM,
    "readingReportTemplate": DEFAULT_READING_REPORT_TEMPLATE,
}

DEFAULT_UI_SETTINGS = {
    "uiFontFamily": "system",
    "uiFontScale": "small",
    "uiDensity": "compact",
    "uiTheme": "jade",
}

DEFAULT_EMBEDDING_SETTINGS = {
    "embeddingProvider": "openai_compatible",
    "embeddingBaseUrl": "",
    "embeddingApiKey": "",
    "embeddingModel": "text-embedding-3-small",
    "embeddingDimension": 1536,
    "embeddingPath": "/embeddings",
    "embeddingBatchSize": 32,
    "embeddingQueryInstruction": "",
    "embeddingAutoIndex": "local_only",
    "rerankerEnabled": False,
    "rerankerBaseUrl": "",
    "rerankerApiKey": "",
    "rerankerModel": "",
    "rerankerPath": "/rerank",
    "rerankerTopN": 8,
}

WorkspaceMode = Literal["reading", "knowledge"]
KNOWLEDGE_MODE_REQUIRED_MESSAGE = "当前处于基础阅读模式，请在设置中切换到“知识库研究”后再使用此功能。"


class ZoteroPathPayload(BaseModel):
    path: str | None = None


class LibraryPathPayload(BaseModel):
    path: str | None = None


class MendeleySyncPayload(BaseModel):
    downloadFiles: bool = False


class PaperUpdatePayload(BaseModel):
    title: str | None = None
    authors: list[Any] | None = None
    year: str | None = None
    doi: str | None = None
    arxivId: str | None = None
    venue: str | None = None
    abstract: str | None = None
    readStatus: str | None = None
    tags: list[str] | None = None
    collections: list[str] | None = None


class MetadataEnrichmentPayload(BaseModel):
    source: str = "auto"
    force: bool = False


class BatchMetadataEnrichmentPayload(BaseModel):
    paperIds: list[int] | None = None
    source: str = "auto"
    force: bool = False
    limit: int = 20


class BatchPaperUpdatePayload(BaseModel):
    paperIds: list[int]
    readStatus: str | None = None
    addTags: list[str] | None = None
    addCollections: list[str] | None = None


class AnnotationPayload(BaseModel):
    fileId: int | None = None
    text: str
    translation: str | None = None
    note: str | None = None
    pageNumber: int | None = None
    color: str = "#facc15"
    position: dict[str, Any] | None = None


class AnnotationUpdatePayload(BaseModel):
    fileId: int | None = None
    text: str | None = None
    translation: str | None = None
    note: str | None = None
    pageNumber: int | None = None
    color: str | None = None
    position: dict[str, Any] | None = None


class TranslatePayload(BaseModel):
    text: str
    targetLanguage: str | None = None


class PaperQuestionPayload(BaseModel):
    question: str
    useSemanticEvidence: bool = False


class PaperContextSearchPayload(BaseModel):
    query: str
    scope: str = "all"
    limit: int = 8


class LibrarySearchPayload(BaseModel):
    query: str
    scope: str = "all"
    limit: int = 30


class KnowledgePaperRebuildPayload(BaseModel):
    paperId: int


class KnowledgeChunkSearchPayload(BaseModel):
    query: str
    sourceType: str = "all"
    paperId: int | None = None
    limit: int = 20


class KnowledgeEmbeddingRebuildPayload(BaseModel):
    paperId: int | None = None
    limit: int = 50
    force: bool = False


class KnowledgeSemanticSearchPayload(BaseModel):
    query: str
    sourceType: str = "all"
    paperId: int | None = None
    limit: int = 20


class KnowledgeHybridSearchPayload(BaseModel):
    query: str
    sourceType: str = "all"
    paperId: int | None = None
    limit: int = 20


class KnowledgeQuestionPayload(BaseModel):
    question: str
    sourceType: str = "all"
    limit: int = 8


class ResearchTopicPayload(BaseModel):
    name: str | None = None
    description: str | None = None
    query: str | None = None
    color: str | None = None


class ResearchTopicPaperPayload(BaseModel):
    paperId: int
    note: str | None = None


class ResearchTopicBatchPapersPayload(BaseModel):
    paperIds: list[int]
    note: str | None = None


class ResearchTopicPaperNotePayload(BaseModel):
    note: str | None = None


class ResearchTopicKnowledgeSearchPayload(BaseModel):
    query: str
    sourceType: str = "all"
    limit: int = 20


class ResearchTopicQuestionPayload(BaseModel):
    question: str
    sourceType: str = "all"
    limit: int = 8


class ResearchTopicSummaryPayload(BaseModel):
    content: str


class DiscoverySearchPayload(BaseModel):
    query: str
    source: str = "auto"
    limit: int = 10
    yearFrom: int | None = None
    yearTo: int | None = None
    arxivCategory: str | None = None
    sort: str = "submitted-desc"


class DiscoveryProfilePayload(BaseModel):
    name: str = ""
    query: str = ""
    source: str = "arxiv"
    arxivCategory: str | None = None
    yearFrom: int | None = None
    yearTo: int | None = None
    onlyOpenAccess: bool = False
    onlyWithPdf: bool = False
    sort: str = "submitted-desc"
    clearUnkept: bool = False
    seedCandidates: list[dict[str, Any]] | None = None


class DiscoveryClearCandidatesPayload(BaseModel):
    mode: str = "unkept"


class DiscoveryCandidateUpdatePayload(BaseModel):
    status: str | None = None
    note: str | None = None


class DiscoveryCandidateBatchUpdatePayload(BaseModel):
    candidateIds: list[int]
    status: str


class DiscoveryImportPayload(BaseModel):
    candidate: dict[str, Any]
    downloadPdf: bool = False
    buildKnowledge: bool = False
    candidateId: int | None = None


class DiscoveryBatchImportPayload(BaseModel):
    candidates: list[dict[str, Any]]
    downloadPdf: bool = False
    buildKnowledge: bool = False
    candidateIds: list[int] | None = None


class DiscoveryPdfCheckPayload(BaseModel):
    candidate: dict[str, Any] | None = None
    candidateId: int | None = None


class ReportPayload(BaseModel):
    content: str


class LLMSettingsPayload(BaseModel):
    provider: str | None = None
    llmPreset: str | None = None
    baseUrl: str | None = None
    apiKey: str | None = None
    model: str | None = None
    apiMode: str | None = None
    apiPath: str | None = None
    authHeaderName: str | None = None
    authHeaderPrefix: str | None = None
    extraHeaders: str | None = None
    extraBody: str | None = None
    ollamaUrl: str | None = None
    ollamaModel: str | None = None
    defaultLanguage: str | None = None
    zoteroPath: str | None = None
    mendeleyPath: str | None = None
    mendeleyClientId: str | None = None
    mendeleyClientSecret: str | None = None
    mendeleyRedirectUri: str | None = None
    uiFontFamily: str | None = None
    uiFontScale: str | None = None
    uiDensity: str | None = None
    uiTheme: str | None = None
    embeddingProvider: str | None = None
    embeddingBaseUrl: str | None = None
    embeddingApiKey: str | None = None
    embeddingModel: str | None = None
    embeddingDimension: int | None = None
    embeddingPath: str | None = None
    embeddingBatchSize: int | None = None
    embeddingQueryInstruction: str | None = None
    embeddingAutoIndex: str | None = None
    rerankerEnabled: bool | None = None
    rerankerBaseUrl: str | None = None
    rerankerApiKey: str | None = None
    rerankerModel: str | None = None
    rerankerPath: str | None = None
    rerankerTopN: int | None = None
    workspaceMode: WorkspaceMode | None = None


class WorkspaceSettingsPayload(BaseModel):
    workspaceMode: WorkspaceMode


class LLMTestPayload(LLMSettingsPayload):
    pass


class EmbeddingTestPayload(BaseModel):
    embeddingProvider: str | None = None
    embeddingBaseUrl: str | None = None
    embeddingApiKey: str | None = None
    embeddingModel: str | None = None
    embeddingDimension: int | None = None
    embeddingPath: str | None = None
    embeddingBatchSize: int | None = None
    embeddingQueryInstruction: str | None = None
    embeddingAutoIndex: str | None = None


class RerankerTestPayload(BaseModel):
    rerankerEnabled: bool | None = None
    rerankerBaseUrl: str | None = None
    rerankerApiKey: str | None = None
    rerankerModel: str | None = None
    rerankerPath: str | None = None
    rerankerTopN: int | None = None
    embeddingBaseUrl: str | None = None
    embeddingApiKey: str | None = None


class ReportTemplateSettingsPayload(BaseModel):
    preReadSystem: str | None = None
    preReadTemplate: str | None = None
    readingReportSystem: str | None = None
    readingReportTemplate: str | None = None


class MetadataImportPayload(BaseModel):
    format: str
    content: str


class LinkImportPayload(BaseModel):
    value: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "dataDir": str(get_data_dir())}


@app.post("/zotero/detect")
def zotero_detect(payload: ZoteroPathPayload | None = None) -> dict[str, Any]:
    return detect_zotero(payload.path if payload else None)


@app.post("/zotero/import")
def zotero_import(payload: ZoteroPathPayload | None = None) -> dict[str, Any]:
    try:
        result = import_zotero(payload.path if payload else None)
        with connect() as conn:
            record_sync_run(conn, "zotero", "import", result)
        return result
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/mendeley/detect")
def mendeley_detect(payload: LibraryPathPayload | None = None) -> dict[str, Any]:
    return detect_mendeley(payload.path if payload else None)


@app.post("/mendeley/import-local")
def mendeley_import_local(payload: LibraryPathPayload | None = None) -> dict[str, Any]:
    try:
        result = import_mendeley_local(payload.path if payload else None)
        with connect() as conn:
            record_sync_run(conn, "mendeley-local", "import-local", result)
        return result
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/mendeley/oauth/status")
def get_mendeley_oauth_status() -> dict[str, Any]:
    return mendeley_oauth_status()


@app.post("/mendeley/oauth/connect")
def connect_mendeley_oauth() -> dict[str, str]:
    try:
        return build_authorization_url()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/mendeley/oauth/callback")
async def mendeley_oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    return await handle_mendeley_callback(code, state, error)


@app.post("/mendeley/oauth/disconnect")
def disconnect_mendeley_oauth() -> dict[str, bool]:
    return disconnect_mendeley()


@app.post("/mendeley/sync")
async def mendeley_sync(payload: MendeleySyncPayload | None = None) -> dict[str, Any]:
    try:
        result = await sync_mendeley_library(download_files=payload.downloadFiles if payload else False)
        with connect() as conn:
            record_sync_run(conn, "mendeley-api", "sync", result)
        return result
    except MendeleyAPIError as exc:
        _record_failed_sync("mendeley-api", "sync", str(exc), getattr(exc, "code", "mendeley_api_error"))
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        message = f"Mendeley API 请求失败：{exc}"
        _record_failed_sync("mendeley-api", "sync", message, "mendeley_http_error")
        raise HTTPException(status_code=502, detail=message) from exc


@app.get("/sync-history")
def sync_history(limit: int = 10) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        return list_sync_runs(conn, limit)


@app.get("/sync-diagnostics")
def sync_diagnostics() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        history = list_sync_runs(conn, 20)
        latest_sync = history[0] if history else None
        latest_mendeley = next((run for run in history if run["source"] == "mendeley-api"), None)
        library_counts = {
            "papers": _count_rows(conn, "papers"),
            "files": _count_rows(conn, "paper_files"),
            "annotations": _count_rows(conn, "annotations"),
            "collections": _count_rows(conn, "collections"),
            "mendeleyApiPapers": _count_rows(conn, "papers", "source = 'mendeley-api'"),
            "mendeleyApiFiles": _count_rows(conn, "paper_files", "source = 'mendeley-api'"),
            "mendeleyApiAnnotations": _count_rows(conn, "annotations", "source = 'mendeley-api'"),
        }
        file_health = _library_health_data(conn)
    oauth = mendeley_oauth_status()
    return {
        "generatedAt": now_iso(),
        "dataDir": str(get_data_dir()),
        "backend": {"status": "ok", "message": "本地 FastAPI 后端运行正常。"},
        "mendeleyOAuth": oauth,
        "latestSync": latest_sync,
        "latestMendeleySync": latest_mendeley,
        "libraryCounts": library_counts,
        "fileHealth": file_health,
        "checks": _sync_diagnostic_checks(oauth, latest_mendeley, library_counts, file_health["counts"]),
    }


@app.get("/library-health")
def library_health() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        health = _library_health_data(conn)
    return {"generatedAt": now_iso(), **health}


@app.post("/library/search")
def search_library(payload: LibrarySearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Search query cannot be empty.")
    scope = payload.scope if payload.scope in {"all", "metadata", "text", "sections", "annotations", "reports"} else "all"
    limit = max(1, min(int(payload.limit or 30), 100))
    init_db()
    with connect() as conn:
        index_status = _ensure_library_search_index(conn)
        results = _search_library(conn, query, scope, limit)
    counts: dict[str, int] = {}
    for item in results:
        result_type = str(item.get("type") or "unknown")
        counts[result_type] = counts.get(result_type, 0) + 1
    return {
        "query": query,
        "scope": scope,
        "total": len(results),
        "counts": counts,
        "index": index_status,
        "results": results,
    }


@app.get("/library/index/status")
def get_library_index_status() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return _library_index_status(conn)


@app.post("/library/index/rebuild")
def rebuild_library_index() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        if not ensure_library_fts(conn):
            return {
                "available": False,
                "rebuilt": False,
                "documents": 0,
                "message": "SQLite FTS5 is not available in this Python build; keyword search will use LIKE fallback.",
            }
        documents = _rebuild_library_fts(conn)
        signature = _library_fts_source_signature(conn)
        _set_library_fts_signature(conn, signature)
        status = _library_index_status(conn)
        status.update({"rebuilt": True, "documents": documents})
        return status


@app.get("/knowledge/chunks/status")
def get_knowledge_chunks_status() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        return _knowledge_chunk_status(conn)


@app.get("/knowledge/embeddings/status")
def get_knowledge_embeddings_status() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        return _knowledge_embedding_status(conn)


@app.get("/knowledge/data-summary")
def get_knowledge_data_summary() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        return _knowledge_data_summary(conn)


@app.delete("/knowledge/index")
def clear_knowledge_index() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        before = _knowledge_data_summary(conn)
        conn.execute("DELETE FROM knowledge_embeddings")
        conn.execute("DELETE FROM knowledge_chunks")
        if knowledge_fts_available(conn):
            conn.execute("DELETE FROM knowledge_chunks_fts")
        conn.execute("DELETE FROM settings WHERE key = 'knowledge_chunks_signature'")
        after = _knowledge_data_summary(conn)
    return {"cleared": True, "deleted": before, "summary": after}


@app.post("/knowledge/embeddings/rebuild")
async def rebuild_knowledge_embeddings(payload: KnowledgeEmbeddingRebuildPayload, request: Request) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        _ensure_fresh_knowledge_chunks(conn)
        return await _rebuild_knowledge_embeddings(
            conn,
            paper_id=payload.paperId,
            limit=payload.limit,
            force=payload.force,
            is_disconnected=request.is_disconnected,
        )


@app.post("/knowledge/embeddings/search")
async def search_knowledge_embeddings(payload: KnowledgeSemanticSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        return await _semantic_search_knowledge_embeddings(
            conn,
            query=query,
            paper_id=payload.paperId,
            source_type=payload.sourceType,
            limit=payload.limit,
        )


@app.post("/knowledge/hybrid-search")
async def hybrid_search_knowledge(payload: KnowledgeHybridSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        return await _hybrid_search_knowledge_chunks(
            conn,
            query=query,
            paper_id=payload.paperId,
            source_type=payload.sourceType,
            limit=payload.limit,
        )


@app.post("/knowledge/ask")
async def ask_knowledge_base(payload: KnowledgeQuestionPayload) -> dict[str, Any]:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        settings = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
        evidence_result = await _hybrid_search_knowledge_chunks(
            conn,
            query=question,
            source_type=payload.sourceType,
            limit=max(1, min(int(payload.limit or 8), 20)),
        )
    evidence = evidence_result.get("items", [])
    material_status = _knowledge_question_material_status(evidence, evidence_result.get("semanticWarning"))
    citations = _knowledge_question_citations(evidence)
    if not evidence:
        answer = (
            "证据不足：当前知识库没有召回可用于回答该问题的片段。\n\n"
            "建议先检查以下事项：\n"
            "1. 是否已经导入或关联相关论文 PDF。\n"
            "2. 是否已经完成 PDF 正文解析和知识块重建。\n"
            "3. 是否需要放宽问题关键词、切换知识块来源范围，或生成语义索引后再提问。"
        )
        return {
            "question": question,
            "answer": answer,
            "provider": "local",
            "model": "evidence-gate",
            "evidence": [],
            "citations": citations,
            "semanticWarning": evidence_result.get("semanticWarning"),
            "materialStatus": material_status,
            "stats": {
                "promptChars": len(question),
                "evidence": 0,
                "sourceType": payload.sourceType,
                "papers": 0,
                "sourceTypes": material_status["sourceTypes"],
            },
        }
    messages = _build_knowledge_question_messages(question, evidence, evidence_result.get("semanticWarning"), material_status)
    try:
        content, provider, model = await chat(settings, messages)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "question": question,
        "answer": content.strip(),
        "provider": provider,
        "model": model,
        "evidence": evidence,
        "citations": citations,
        "semanticWarning": evidence_result.get("semanticWarning"),
        "materialStatus": material_status,
        "stats": {
            "promptChars": sum(len(message.get("content") or "") for message in messages),
            "evidence": len(evidence),
            "sourceType": payload.sourceType,
            "papers": material_status["paperCount"],
            "sourceTypes": material_status["sourceTypes"],
        },
    }


@app.get("/knowledge/chunks")
def list_knowledge_chunks(
    paperId: int | None = None,
    sourceType: str | None = None,
    query: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        return _list_knowledge_chunks(conn, paper_id=paperId, source_type=sourceType, query=query, limit=limit)


@app.post("/knowledge/chunks/search")
def search_knowledge_chunks(payload: KnowledgeChunkSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        return _search_knowledge_chunks(
            conn,
            query=query,
            paper_id=payload.paperId,
            source_type=payload.sourceType,
            limit=payload.limit,
        )


@app.post("/knowledge/chunks/rebuild")
def rebuild_knowledge_chunks() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        chunks = _rebuild_knowledge_chunks(conn)
        signature = _knowledge_source_signature(conn)
        _set_knowledge_chunks_signature(conn, signature)
        status = _knowledge_chunk_status(conn)
        status.update({"rebuilt": True, "chunks": chunks})
        return status


@app.post("/knowledge/chunks/rebuild-paper")
def rebuild_paper_knowledge_chunks(payload: KnowledgePaperRebuildPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        row = conn.execute("SELECT id FROM papers WHERE id = ?", (payload.paperId,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found.")
        paper_chunks = _rebuild_knowledge_chunks(conn, paper_id=payload.paperId)
        status = _knowledge_chunk_status(conn)
        status.update({"rebuilt": True, "paperId": payload.paperId, "paperChunks": paper_chunks})
        return status


@app.get("/research-topics")
def list_research_topics() -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT rt.*,
                   COUNT(rtp.paper_id) AS paper_count,
                   COALESCE(SUM(CASE WHEN pf_counts.file_count > 0 THEN 1 ELSE 0 END), 0) AS papers_with_files,
                   COALESCE(SUM(CASE WHEN ann_counts.annotation_count > 0 THEN 1 ELSE 0 END), 0) AS annotated_papers
            FROM research_topics rt
            LEFT JOIN research_topic_papers rtp ON rtp.topic_id = rt.id
            LEFT JOIN (
                SELECT paper_id, COUNT(*) AS file_count
                FROM paper_files
                GROUP BY paper_id
            ) pf_counts ON pf_counts.paper_id = rtp.paper_id
            LEFT JOIN (
                SELECT paper_id, COUNT(*) AS annotation_count
                FROM annotations
                GROUP BY paper_id
            ) ann_counts ON ann_counts.paper_id = rtp.paper_id
            GROUP BY rt.id
            ORDER BY rt.updated_at DESC, rt.id DESC
            """
        ).fetchall()
        return [_research_topic_summary(conn, row) for row in rows]


@app.post("/research-topics")
def create_research_topic(payload: ResearchTopicPayload) -> dict[str, Any]:
    init_db()
    data = _normalize_research_topic_payload(payload)
    now = now_iso()
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO research_topics(name, description, query, color, created_at, updated_at)
            VALUES(?, ?, ?, ?, ?, ?)
            """,
            (data["name"], data["description"], data["query"], data["color"], now, now),
        )
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (int(cursor.lastrowid),)).fetchone()
        return _research_topic_detail(conn, row)


@app.get("/research-topics/{topic_id}")
def get_research_topic(topic_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Research topic not found.")
        return _research_topic_detail(conn, row)


@app.patch("/research-topics/{topic_id}")
def update_research_topic(topic_id: int, payload: ResearchTopicPayload) -> dict[str, Any]:
    init_db()
    provided = payload.model_fields_set
    updates: list[str] = []
    values: list[Any] = []
    if "name" in provided:
        name = (payload.name or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="主题名称不能为空。")
        updates.append("name = ?")
        values.append(name)
    if "description" in provided:
        updates.append("description = ?")
        values.append(_clean_optional_string(payload.description) or "")
    if "query" in provided:
        updates.append("query = ?")
        values.append(_clean_optional_string(payload.query) or "")
    if "color" in provided:
        updates.append("color = ?")
        values.append(_normalize_topic_color(payload.color))
    if not updates:
        raise HTTPException(status_code=400, detail="没有需要更新的主题字段。")
    values.extend([now_iso(), topic_id])
    with connect() as conn:
        if not conn.execute("SELECT id FROM research_topics WHERE id = ?", (topic_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Research topic not found.")
        conn.execute(f"UPDATE research_topics SET {', '.join(updates)}, updated_at = ? WHERE id = ?", values)
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        return _research_topic_detail(conn, row)


@app.delete("/research-topics/{topic_id}")
def delete_research_topic(topic_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT id FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Research topic not found.")
        conn.execute("DELETE FROM research_topics WHERE id = ?", (topic_id,))
    return {"deleted": True, "id": topic_id}


@app.post("/research-topics/{topic_id}/papers")
def add_research_topic_paper(topic_id: int, payload: ResearchTopicPaperPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_research_topic(conn, topic_id)
        _require_paper(conn, payload.paperId)
        _add_paper_to_research_topic(conn, topic_id, payload.paperId, payload.note)
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        return _research_topic_detail(conn, row)


@app.post("/research-topics/{topic_id}/papers/batch")
def add_research_topic_papers_batch(topic_id: int, payload: ResearchTopicBatchPapersPayload) -> dict[str, Any]:
    init_db()
    paper_ids = _unique_int_ids(payload.paperIds)
    if not paper_ids:
        raise HTTPException(status_code=400, detail="请选择至少一篇论文。")
    with connect() as conn:
        _require_research_topic(conn, topic_id)
        existing_rows = conn.execute(
            f"SELECT id FROM papers WHERE id IN ({','.join('?' for _ in paper_ids)})",
            paper_ids,
        ).fetchall()
        existing_ids = {int(row["id"]) for row in existing_rows}
        missing = [paper_id for paper_id in paper_ids if paper_id not in existing_ids]
        added = 0
        for paper_id in paper_ids:
            if paper_id in existing_ids:
                _add_paper_to_research_topic(conn, topic_id, paper_id, payload.note)
                added += 1
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        detail = _research_topic_detail(conn, row)
    return {"added": added, "missing": missing, "topic": detail}


@app.patch("/research-topics/{topic_id}/papers/{paper_id}")
def update_research_topic_paper_note(topic_id: int, paper_id: int, payload: ResearchTopicPaperNotePayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_research_topic(conn, topic_id)
        row = conn.execute(
            "SELECT topic_id FROM research_topic_papers WHERE topic_id = ? AND paper_id = ?",
            (topic_id, paper_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Topic paper not found.")
        now = now_iso()
        conn.execute(
            "UPDATE research_topic_papers SET note = ?, updated_at = ? WHERE topic_id = ? AND paper_id = ?",
            (_clean_optional_string(payload.note) or "", now, topic_id, paper_id),
        )
        conn.execute("UPDATE research_topics SET updated_at = ? WHERE id = ?", (now, topic_id))
        topic = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        return _research_topic_detail(conn, topic)


@app.delete("/research-topics/{topic_id}/papers/{paper_id}")
def remove_research_topic_paper(topic_id: int, paper_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_research_topic(conn, topic_id)
        cursor = conn.execute("DELETE FROM research_topic_papers WHERE topic_id = ? AND paper_id = ?", (topic_id, paper_id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Topic paper not found.")
        conn.execute("UPDATE research_topics SET updated_at = ? WHERE id = ?", (now_iso(), topic_id))
    return {"deleted": True, "topicId": topic_id, "paperId": paper_id}


@app.post("/research-topics/{topic_id}/knowledge/search")
def search_research_topic_knowledge(topic_id: int, payload: ResearchTopicKnowledgeSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        paper_ids = _research_topic_paper_ids(conn, topic_id)
        if not paper_ids:
            result = _empty_topic_knowledge_result(conn, topic_id, query, payload.limit)
        else:
            result = _search_knowledge_chunks(conn, query=query, paper_ids=paper_ids, source_type=payload.sourceType, limit=payload.limit)
            result["topicId"] = topic_id
    return result


@app.post("/research-topics/{topic_id}/knowledge/semantic-search")
async def semantic_search_research_topic_knowledge(topic_id: int, payload: ResearchTopicKnowledgeSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        paper_ids = _research_topic_paper_ids(conn, topic_id)
        if not paper_ids:
            return _empty_topic_knowledge_result(conn, topic_id, query, payload.limit)
        result = await _semantic_search_knowledge_embeddings(conn, query=query, paper_ids=paper_ids, source_type=payload.sourceType, limit=payload.limit)
        result["topicId"] = topic_id
        return result


@app.post("/research-topics/{topic_id}/knowledge/hybrid-search")
async def hybrid_search_research_topic_knowledge(topic_id: int, payload: ResearchTopicKnowledgeSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        paper_ids = _research_topic_paper_ids(conn, topic_id)
        if not paper_ids:
            return _empty_topic_knowledge_result(conn, topic_id, query, payload.limit)
        result = await _hybrid_search_knowledge_chunks(conn, query=query, paper_ids=paper_ids, source_type=payload.sourceType, limit=payload.limit)
        result["topicId"] = topic_id
        return result


@app.post("/research-topics/{topic_id}/ask")
async def ask_research_topic(topic_id: int, payload: ResearchTopicQuestionPayload) -> dict[str, Any]:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question is required.")
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        topic = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        if not topic:
            raise HTTPException(status_code=404, detail="Research topic not found.")
        paper_ids = _research_topic_paper_ids(conn, topic_id)
        settings = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
        if paper_ids:
            evidence_result = await _hybrid_search_knowledge_chunks(
                conn,
                query=question,
                paper_ids=paper_ids,
                source_type=payload.sourceType,
                limit=max(1, min(int(payload.limit or 8), 20)),
            )
        else:
            evidence_result = _empty_topic_knowledge_result(conn, topic_id, question, payload.limit)
        topic_detail = _research_topic_detail(conn, topic)
    evidence = evidence_result.get("items", [])
    material_status = _knowledge_question_material_status(evidence, evidence_result.get("semanticWarning"))
    citations = _knowledge_question_citations(evidence)
    if not evidence:
        answer = (
            "证据不足：当前研究主题没有召回可用于回答该问题的片段。\n\n"
            "建议先检查以下事项：\n"
            "1. 是否已经把相关论文加入该研究主题。\n"
            "2. 是否已经为主题内论文关联并解析 PDF。\n"
            "3. 是否已经重建知识块，或需要放宽问题关键词后再提问。"
        )
        return {
            "topicId": topic_id,
            "topicName": topic_detail.get("name"),
            "question": question,
            "answer": answer,
            "provider": "local",
            "model": "evidence-gate",
            "evidence": [],
            "citations": citations,
            "semanticWarning": evidence_result.get("semanticWarning"),
            "materialStatus": material_status,
            "stats": {
                "promptChars": len(question),
                "evidence": 0,
                "sourceType": payload.sourceType,
                "papers": 0,
                "sourceTypes": material_status["sourceTypes"],
            },
        }
    messages = _build_knowledge_question_messages(
        f"研究主题：{topic_detail.get('name')}\n主题说明：{topic_detail.get('description') or '无'}\n问题：{question}",
        evidence,
        evidence_result.get("semanticWarning"),
        material_status,
    )
    try:
        content, provider, model = await chat(settings, messages)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "topicId": topic_id,
        "topicName": topic_detail.get("name"),
        "question": question,
        "answer": content.strip(),
        "provider": provider,
        "model": model,
        "evidence": evidence,
        "citations": citations,
        "semanticWarning": evidence_result.get("semanticWarning"),
        "materialStatus": material_status,
        "stats": {
            "promptChars": sum(len(message.get("content") or "") for message in messages),
            "evidence": len(evidence),
            "sourceType": payload.sourceType,
            "papers": material_status["paperCount"],
            "sourceTypes": material_status["sourceTypes"],
        },
    }


@app.put("/research-topics/{topic_id}/summary")
def save_research_topic_summary(topic_id: int, payload: ResearchTopicSummaryPayload) -> dict[str, Any]:
    init_db()
    now = now_iso()
    with connect() as conn:
        _require_research_topic(conn, topic_id)
        conn.execute(
            """
            UPDATE research_topics
            SET summary = ?, summary_provider = 'manual', summary_model = NULL, summary_updated_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (payload.content.strip(), now, now, topic_id),
        )
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        return _research_topic_detail(conn, row)


@app.post("/research-topics/{topic_id}/summary/generate")
async def generate_research_topic_summary(topic_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        row = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Research topic not found.")
        settings = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
        detail = _research_topic_detail(conn, row)
        messages = _build_research_topic_summary_messages(conn, detail)
    try:
        content, provider, model = await chat(settings, messages)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    now = now_iso()
    with connect() as conn:
        conn.execute(
            """
            UPDATE research_topics
            SET summary = ?, summary_provider = ?, summary_model = ?, summary_updated_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (content.strip(), provider, model, now, now, topic_id),
        )
        updated = conn.execute("SELECT * FROM research_topics WHERE id = ?", (topic_id,)).fetchone()
        return _research_topic_detail(conn, updated)


@app.post("/discovery/search")
async def discover_papers(payload: DiscoverySearchPayload) -> dict[str, Any]:
    try:
        result = await search_discovery(
            payload.query,
            source=payload.source,
            limit=payload.limit,
            year_from=payload.yearFrom,
            year_to=payload.yearTo,
            arxiv_category=payload.arxivCategory,
            sort=payload.sort,
        )
        with connect() as conn:
            result["results"] = [_attach_discovery_existing_state(conn, candidate) for candidate in result.get("results") or []]
        return result
    except DiscoveryError as exc:
        raise HTTPException(status_code=502 if "不可用" in str(exc) else 400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"外部论文检索暂时不可用：{exc}") from exc


@app.get("/discovery/profiles")
def list_discovery_profiles() -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM discovery_profiles
            ORDER BY updated_at DESC, id DESC
            """
        ).fetchall()
        counts_map = _discovery_profile_counts_map(conn)
        return [_discovery_profile_to_api(row, counts_map.get(int(row["id"]))) for row in rows]


@app.post("/discovery/profiles")
def create_discovery_profile(payload: DiscoveryProfilePayload) -> dict[str, Any]:
    init_db()
    data = _normalize_discovery_profile_payload(payload)
    now = now_iso()
    seed_candidates = [item for item in (payload.seedCandidates or []) if isinstance(item, dict)]
    last_refreshed_at = now if seed_candidates else None
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO discovery_profiles(
                name, query, source, arxiv_category, year_from, year_to,
                only_open_access, only_with_pdf, sort, last_refreshed_at, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"],
                data["query"],
                data["source"],
                data["arxivCategory"],
                data["yearFrom"],
                data["yearTo"],
                int(data["onlyOpenAccess"]),
                int(data["onlyWithPdf"]),
                data["sort"],
                last_refreshed_at,
                now,
                now,
            ),
        )
        profile_id = int(cursor.lastrowid)
        for candidate in seed_candidates:
            _upsert_discovery_candidate(conn, profile_id, candidate, now)
        row = conn.execute("SELECT * FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        counts_map = _discovery_profile_counts_map(conn, [profile_id])
    return _discovery_profile_to_api(row, counts_map.get(profile_id))


@app.patch("/discovery/profiles/{profile_id}")
def update_discovery_profile(profile_id: int, payload: DiscoveryProfilePayload) -> dict[str, Any]:
    init_db()
    data = _normalize_discovery_profile_payload(payload)
    now = now_iso()
    with connect() as conn:
        row = conn.execute("SELECT id FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovery profile not found")
        if payload.clearUnkept:
            conn.execute(
                "DELETE FROM discovery_candidates WHERE profile_id = ? AND status IN ('new', 'ignored')",
                (profile_id,),
            )
        conn.execute(
            """
            UPDATE discovery_profiles
            SET name = ?, query = ?, source = ?, arxiv_category = ?, year_from = ?, year_to = ?,
                only_open_access = ?, only_with_pdf = ?, sort = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                data["name"],
                data["query"],
                data["source"],
                data["arxivCategory"],
                data["yearFrom"],
                data["yearTo"],
                int(data["onlyOpenAccess"]),
                int(data["onlyWithPdf"]),
                data["sort"],
                now,
                profile_id,
            ),
        )
        updated = conn.execute("SELECT * FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        counts_map = _discovery_profile_counts_map(conn, [profile_id])
    return _discovery_profile_to_api(updated, counts_map.get(profile_id))


@app.delete("/discovery/profiles/{profile_id}")
def delete_discovery_profile(profile_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT id FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovery profile not found")
        conn.execute("DELETE FROM discovery_profiles WHERE id = ?", (profile_id,))
    return {"deleted": True, "id": profile_id}


@app.post("/discovery/profiles/refresh-all")
async def refresh_all_discovery_profiles() -> dict[str, Any]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM discovery_profiles ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        profiles_data = [_discovery_profile_to_api(row) for row in rows]

    if not profiles_data:
        return {
            "refreshedProfiles": 0,
            "failedProfiles": 0,
            "newCount": 0,
            "seenCount": 0,
            "updatedCount": 0,
            "profiles": [],
            "errors": [],
            "refreshedAt": now_iso(),
        }

    semaphore = asyncio.Semaphore(3)

    async def _fetch_one(p_data: dict[str, Any]) -> tuple[dict[str, Any], str, dict[str, Any] | None, str | None]:
        effective_query = (p_data["query"] or "").strip()
        if not effective_query and not p_data["arxivCategory"]:
            effective_query = (p_data["name"] or "").strip()
        async with semaphore:
            try:
                res = await search_discovery(
                    effective_query,
                    source=p_data["source"],
                    limit=25,
                    year_from=p_data["yearFrom"],
                    year_to=p_data["yearTo"],
                    arxiv_category=p_data["arxivCategory"],
                    sort=p_data["sort"],
                )
                return p_data, effective_query, res, None
            except Exception as exc:
                return p_data, effective_query, None, str(exc)

    fetched = await asyncio.gather(*(_fetch_one(item) for item in profiles_data))
    refreshed_at = now_iso()
    total_new = 0
    total_seen = 0
    total_updated = 0
    refreshed_profiles = 0
    failed_profiles = 0
    all_errors: list[dict[str, Any]] = []

    with connect() as conn:
        for p_data, effective_query, res, err in fetched:
            pid = int(p_data["id"])
            if err is not None or res is None:
                failed_profiles += 1
                all_errors.append({"profileId": pid, "profileName": p_data["name"], "message": err or "检索失败"})
                continue
            refreshed_profiles += 1
            for candidate in res.get("results") or []:
                outcome = _upsert_discovery_candidate(conn, pid, candidate, refreshed_at)
                if outcome == "new":
                    total_new += 1
                elif outcome == "updated":
                    total_updated += 1
                else:
                    total_seen += 1
            conn.execute(
                "UPDATE discovery_profiles SET query = ?, last_refreshed_at = ?, updated_at = ? WHERE id = ?",
                (effective_query, refreshed_at, refreshed_at, pid),
            )
            for src_err in res.get("errors") or []:
                all_errors.append({
                    "profileId": pid,
                    "profileName": p_data["name"],
                    "source": src_err.get("source"),
                    "message": src_err.get("message"),
                })
        updated_rows = conn.execute(
            "SELECT * FROM discovery_profiles ORDER BY updated_at DESC, id DESC"
        ).fetchall()
        counts_map = _discovery_profile_counts_map(conn)
        updated_profiles = [_discovery_profile_to_api(row, counts_map.get(int(row["id"]))) for row in updated_rows]

    return {
        "refreshedProfiles": refreshed_profiles,
        "failedProfiles": failed_profiles,
        "newCount": total_new,
        "seenCount": total_seen,
        "updatedCount": total_updated,
        "profiles": updated_profiles,
        "errors": all_errors,
        "refreshedAt": refreshed_at,
    }


@app.post("/discovery/profiles/{profile_id}/clear-candidates")
def clear_discovery_profile_candidates(
    profile_id: int,
    payload: DiscoveryClearCandidatesPayload | None = None,
) -> dict[str, Any]:
    init_db()
    mode = (payload.mode if payload else "unkept") or "unkept"
    if mode not in {"unkept", "ignored", "all"}:
        raise HTTPException(status_code=400, detail="不支持的候选清理模式。")
    with connect() as conn:
        row = conn.execute("SELECT * FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovery profile not found")
        if mode == "ignored":
            cursor = conn.execute(
                "DELETE FROM discovery_candidates WHERE profile_id = ? AND status = 'ignored'",
                (profile_id,),
            )
        elif mode == "unkept":
            cursor = conn.execute(
                "DELETE FROM discovery_candidates WHERE profile_id = ? AND status IN ('new', 'ignored')",
                (profile_id,),
            )
        else:
            cursor = conn.execute(
                "DELETE FROM discovery_candidates WHERE profile_id = ?",
                (profile_id,),
            )
        deleted = int(cursor.rowcount or 0)
        counts_map = _discovery_profile_counts_map(conn, [profile_id])
        profile_api = _discovery_profile_to_api(row, counts_map.get(profile_id))
    return {
        "profileId": profile_id,
        "mode": mode,
        "deleted": deleted,
        "profile": profile_api,
    }


@app.post("/discovery/profiles/{profile_id}/refresh")
async def refresh_discovery_profile(profile_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        profile = conn.execute("SELECT * FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        if not profile:
            raise HTTPException(status_code=404, detail="Discovery profile not found")
        profile_data = _discovery_profile_to_api(profile)
    effective_query = (profile_data["query"] or "").strip()
    if not effective_query and not profile_data["arxivCategory"]:
        effective_query = (profile_data["name"] or "").strip()
    try:
        result = await search_discovery(
            effective_query,
            source=profile_data["source"],
            limit=25,
            year_from=profile_data["yearFrom"],
            year_to=profile_data["yearTo"],
            arxiv_category=profile_data["arxivCategory"],
            sort=profile_data["sort"],
        )
    except DiscoveryError as exc:
        raise HTTPException(status_code=502 if "不可用" in str(exc) else 400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"外部论文检索暂时不可用：{exc}") from exc

    refreshed_at = now_iso()
    candidates = result.get("results") or []
    with connect() as conn:
        new_count = 0
        seen_count = 0
        updated_count = 0
        for candidate in candidates:
            outcome = _upsert_discovery_candidate(conn, profile_id, candidate, refreshed_at)
            if outcome == "new":
                new_count += 1
            elif outcome == "updated":
                updated_count += 1
            else:
                seen_count += 1
        conn.execute(
            "UPDATE discovery_profiles SET query = ?, last_refreshed_at = ?, updated_at = ? WHERE id = ?",
            (effective_query, refreshed_at, refreshed_at, profile_id),
        )
        updated_row = conn.execute("SELECT * FROM discovery_profiles WHERE id = ?", (profile_id,)).fetchone()
        counts_map = _discovery_profile_counts_map(conn, [profile_id])
        updated_profile = _discovery_profile_to_api(updated_row, counts_map.get(profile_id))
        stored = _list_discovery_candidates(
            conn,
            profile_id=profile_id,
            status=None,
            query=None,
            hide_ignored=False,
            only_open_access=profile_data["onlyOpenAccess"],
            only_with_pdf=profile_data["onlyWithPdf"],
            sort=profile_data["sort"],
            limit=100,
        )
    return {
        "profileId": profile_id,
        "profile": updated_profile,
        "total": len(stored),
        "newCount": new_count,
        "seenCount": seen_count,
        "updatedCount": updated_count,
        "candidates": stored,
        "errors": result.get("errors") or [],
        "refreshedAt": refreshed_at,
    }


@app.get("/discovery/candidates")
def list_discovery_candidates(
    profileId: int | None = None,
    status: str | None = None,
    query: str | None = None,
    hideIgnored: bool = False,
    onlyOpenAccess: bool = False,
    onlyWithPdf: bool = False,
    sort: str = "submitted-desc",
    limit: int = 50,
) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        return _list_discovery_candidates(
            conn,
            profile_id=profileId,
            status=status,
            query=query,
            hide_ignored=hideIgnored,
            only_open_access=onlyOpenAccess,
            only_with_pdf=onlyWithPdf,
            sort=sort,
            limit=limit,
        )


@app.post("/discovery/pdf-check")
def check_discovery_pdf(payload: DiscoveryPdfCheckPayload) -> dict[str, Any]:
    init_db()
    candidate = payload.candidate
    if payload.candidateId:
        with connect() as conn:
            row = conn.execute("SELECT * FROM discovery_candidates WHERE id = ?", (payload.candidateId,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Discovery candidate not found")
            candidate = _discovery_candidate_row_to_api(row)
    if not candidate:
        raise HTTPException(status_code=400, detail="No discovery candidate provided.")
    result = _check_discovery_pdf_availability(candidate)
    if payload.candidateId:
        with connect() as conn:
            _store_discovery_pdf_check(conn, payload.candidateId, result)
            row = conn.execute("SELECT * FROM discovery_candidates WHERE id = ?", (payload.candidateId,)).fetchone()
            stored = _discovery_candidate_row_to_api(row)
        return {"result": result, "candidate": stored}
    return {"result": result, "candidate": None}


@app.post("/discovery/candidates/{candidate_id}/pdf-check")
def check_discovery_candidate_pdf(candidate_id: int) -> dict[str, Any]:
    return check_discovery_pdf(DiscoveryPdfCheckPayload(candidateId=candidate_id))


@app.patch("/discovery/candidates/batch")
def batch_update_discovery_candidates(payload: DiscoveryCandidateBatchUpdatePayload) -> dict[str, Any]:
    init_db()
    status = _normalize_discovery_candidate_status(payload.status)
    ids = [int(item) for item in payload.candidateIds if int(item) > 0][:100]
    if not ids:
        raise HTTPException(status_code=400, detail="No discovery candidates selected.")
    now = now_iso()
    with connect() as conn:
        placeholders = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE discovery_candidates SET status = ?, updated_at = ? WHERE id IN ({placeholders})",
            [status, now, *ids],
        )
        rows = conn.execute(
            f"SELECT * FROM discovery_candidates WHERE id IN ({placeholders}) ORDER BY last_seen_at DESC, id DESC",
            ids,
        ).fetchall()
    return {"updated": len(rows), "status": status, "candidates": [_discovery_candidate_row_to_api(row) for row in rows]}


@app.patch("/discovery/candidates/{candidate_id}")
def update_discovery_candidate(candidate_id: int, payload: DiscoveryCandidateUpdatePayload) -> dict[str, Any]:
    init_db()
    status = _normalize_discovery_candidate_status(payload.status) if payload.status is not None else None
    note = payload.note if payload.note is not None else None
    now = now_iso()
    with connect() as conn:
        row = conn.execute("SELECT * FROM discovery_candidates WHERE id = ?", (candidate_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Discovery candidate not found")
        updates: list[str] = []
        values: list[Any] = []
        if status is not None:
            updates.append("status = ?")
            values.append(status)
        if note is not None:
            updates.append("note = ?")
            values.append(note)
        if updates:
            updates.append("updated_at = ?")
            values.append(now)
            values.append(candidate_id)
            conn.execute(f"UPDATE discovery_candidates SET {', '.join(updates)} WHERE id = ?", values)
        updated = conn.execute("SELECT * FROM discovery_candidates WHERE id = ?", (candidate_id,)).fetchone()
    return _discovery_candidate_row_to_api(updated)


@app.post("/discovery/import")
def import_discovered_paper(payload: DiscoveryImportPayload, background_tasks: BackgroundTasks) -> dict[str, Any]:
    init_db()
    metadata = _discovery_candidate_to_metadata(payload.candidate)
    if not metadata.get("title"):
        raise HTTPException(status_code=400, detail="候选论文缺少标题，无法导入。")

    now = now_iso()
    doi = _clean_optional_string(metadata.get("doi"))
    arxiv_id = _clean_optional_string(metadata.get("arxiv_id"))
    source = _clean_optional_string(metadata.get("source")) or "discovery"
    external_id = _clean_optional_string(metadata.get("externalId"))
    external_key = f"discovery:{source}:{doi or arxiv_id or external_id or metadata['title']}"
    with connect() as conn:
        effective_build_knowledge = bool(payload.buildKnowledge and _knowledge_mode_enabled(conn))
        existing = _find_existing_by_identifier(conn, doi, arxiv_id)
        if not existing:
            existing = conn.execute("SELECT * FROM papers WHERE source = 'metadata' AND external_key = ?", (external_key,)).fetchone()
        if existing:
            paper = _paper_detail(conn, existing)
            applied = _apply_enriched_metadata(paper["id"], paper, metadata, force=False)
            downloaded_file = _download_discovery_pdf(paper["id"], metadata, parse_immediately=False) if payload.downloadPdf else None
            knowledge_queued = False
            if downloaded_file and downloaded_file.get("status") == "downloaded":
                background_tasks.add_task(_parse_downloaded_paper_file, int(paper["id"]), int(downloaded_file["id"]), effective_build_knowledge)
                knowledge_queued = effective_build_knowledge
                downloaded_file["parseQueued"] = True
            elif downloaded_file and effective_build_knowledge:
                background_tasks.add_task(_refresh_paper_after_pdf_id, int(paper["id"]))
                knowledge_queued = True
            if payload.candidateId:
                _mark_discovery_candidate_imported(conn, payload.candidateId, int(paper["id"]))
            return {
                "paper": get_paper(paper["id"]),
                "created": False,
                "source": source,
                "matchedBy": "discovery",
                "confidence": metadata.get("confidence"),
                "appliedFields": applied,
                "downloadedFile": downloaded_file,
                "knowledge": None,
                "knowledgeQueued": knowledge_queued,
            }

        cursor = conn.execute(
            """
            INSERT INTO papers(
                title, authors_json, year, doi, arxiv_id, venue, abstract,
                source, external_key, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, 'metadata', ?, ?, ?)
            """,
            (
                metadata["title"],
                json_dump(_normalize_authors(metadata.get("authors") or [])),
                _clean_optional_string(metadata.get("year")),
                doi,
                arxiv_id,
                _clean_optional_string(metadata.get("venue")),
                _clean_optional_string(metadata.get("abstract")),
                external_key,
                now,
                now,
            ),
        )
        paper_id = int(cursor.lastrowid)
        if payload.candidateId:
            _mark_discovery_candidate_imported(conn, payload.candidateId, paper_id)
    downloaded_file = _download_discovery_pdf(paper_id, metadata, parse_immediately=False) if payload.downloadPdf else None
    knowledge_queued = False
    if downloaded_file and downloaded_file.get("status") == "downloaded":
        background_tasks.add_task(_parse_downloaded_paper_file, paper_id, int(downloaded_file["id"]), effective_build_knowledge)
        knowledge_queued = effective_build_knowledge
        downloaded_file["parseQueued"] = True
    elif downloaded_file and effective_build_knowledge:
        background_tasks.add_task(_refresh_paper_after_pdf_id, paper_id)
        knowledge_queued = True
    return {
        "paper": get_paper(paper_id),
        "created": True,
        "source": source,
        "matchedBy": "discovery",
        "confidence": metadata.get("confidence"),
        "appliedFields": ["title", "authors", "year", "doi", "arxiv_id", "venue", "abstract"],
        "downloadedFile": downloaded_file,
        "knowledge": None,
        "knowledgeQueued": knowledge_queued,
    }


@app.post("/discovery/import/batch")
def import_discovered_papers_batch(payload: DiscoveryBatchImportPayload, background_tasks: BackgroundTasks) -> dict[str, Any]:
    candidates = payload.candidates[:25]
    if not candidates:
        raise HTTPException(status_code=400, detail="No discovery candidates selected.")
    items: list[dict[str, Any]] = []
    created = 0
    existing = 0
    failed = 0
    candidate_ids = payload.candidateIds or []
    for index, candidate in enumerate(candidates):
        try:
            result = import_discovered_paper(
                DiscoveryImportPayload(
                    candidate=candidate,
                    downloadPdf=payload.downloadPdf,
                    buildKnowledge=payload.buildKnowledge,
                    candidateId=candidate_ids[index] if index < len(candidate_ids) else None,
                ),
                background_tasks=background_tasks,
            )
            if result.get("created"):
                created += 1
                status = "created"
            else:
                existing += 1
                status = "existing"
            items.append(
                {
                    "status": status,
                    "paperId": result["paper"]["id"],
                    "title": result["paper"]["title"],
                    "source": result.get("source"),
                    "appliedFields": result.get("appliedFields") or [],
                    "downloadedFile": result.get("downloadedFile"),
                    "knowledge": result.get("knowledge"),
                    "knowledgeQueued": result.get("knowledgeQueued", False),
                }
            )
        except Exception as exc:
            failed += 1
            items.append(
                {
                    "status": "failed",
                    "title": str(candidate.get("title") or "Untitled candidate"),
                    "source": candidate.get("source"),
                    "error": str(exc),
                    "appliedFields": [],
                }
            )
    return {"total": len(candidates), "created": created, "existing": existing, "failed": failed, "items": items}


def _record_failed_sync(source: str, action: str, message: str, error_code: str) -> None:
    init_db()
    summary = {
        "papers": 0,
        "files": 0,
        "annotations": 0,
        "collections": 0,
        "downloadedFiles": 0,
        "failedDownloads": 0,
        "errorCode": error_code,
    }
    with connect() as conn:
        record_sync_run(conn, source, action, summary, status="failed", message=message)


def _count_rows(conn: Any, table: str, where: str | None = None) -> int:
    query = f"SELECT COUNT(*) AS c FROM {table}"
    if where:
        query = f"{query} WHERE {where}"
    return int(conn.execute(query).fetchone()["c"])


def _sync_diagnostic_checks(
    oauth: dict[str, Any],
    latest_mendeley: dict[str, Any] | None,
    counts: dict[str, int],
    file_counts: dict[str, int],
) -> list[dict[str, str]]:
    checks = [
        {
            "key": "backend",
            "label": "本地后端",
            "status": "ok",
            "detail": "FastAPI 已响应，桌面端可以调用本地接口。",
        },
        {
            "key": "mendeley_credentials",
            "label": "Mendeley 凭据",
            "status": "ok" if oauth.get("hasClientId") and oauth.get("hasClientSecret") else "warning",
            "detail": "Client ID / Secret 已配置。" if oauth.get("hasClientId") and oauth.get("hasClientSecret") else "请先填写 Mendeley OAuth Client ID 和 Client Secret。",
        },
        {
            "key": "mendeley_authorization",
            "label": "Mendeley 授权",
            "status": "ok" if oauth.get("connected") else "warning",
            "detail": "OAuth token 已保存，可以同步官方库。" if oauth.get("connected") else "尚未完成 OAuth 登录授权。",
        },
    ]
    if latest_mendeley:
        success = latest_mendeley.get("status") == "success"
        summary = latest_mendeley.get("summary") or {}
        checks.append(
            {
                "key": "mendeley_latest_sync",
                "label": "官方库同步",
                "status": "ok" if success else "error",
                "detail": (
                    f"最近一次同步处理 {summary.get('papers', 0)} 篇论文、{summary.get('files', 0)} 个文件、{summary.get('annotations', 0)} 条批注。"
                    if success
                    else latest_mendeley.get("message") or "最近一次 Mendeley 官方库同步失败。"
                ),
            }
        )
    else:
        checks.append(
            {
                "key": "mendeley_latest_sync",
                "label": "官方库同步",
                "status": "warning",
                "detail": "还没有完成过 Mendeley 官方库同步。",
            }
        )
    checks.append(
        {
            "key": "mendeley_local_data",
            "label": "云端入库结果",
            "status": "ok" if counts.get("mendeleyApiPapers", 0) > 0 else "warning",
            "detail": f"当前本地库中有 {counts.get('mendeleyApiPapers', 0)} 篇 Mendeley 云端论文、{counts.get('mendeleyApiAnnotations', 0)} 条云端批注。",
        }
    )
    readable = file_counts.get("papersWithAvailableFiles", 0)
    remote = file_counts.get("papersWithRemoteFiles", 0)
    missing = file_counts.get("papersWithMissingFiles", 0)
    without = file_counts.get("papersWithoutFiles", 0)
    checks.append(
        {
            "key": "library_readiness",
            "label": "可阅读文献",
            "status": "ok" if readable > 0 else "warning",
            "detail": f"当前有 {readable} 篇文献的 PDF 文件真实存在，可直接进入阅读；{remote} 篇为云端文件待下载；{without} 篇只有元数据。",
        }
    )
    checks.append(
        {
            "key": "missing_pdf_files",
            "label": "文件丢失",
            "status": "ok" if missing == 0 else "error",
            "detail": "没有发现丢失的 PDF 文件记录。" if missing == 0 else f"发现 {missing} 篇文献存在文件记录但本地路径不可访问，需要重新关联 PDF。",
        }
    )
    return checks


@app.get("/papers")
def list_papers(
    query: str | None = None,
    collection: str | None = None,
    tag: str | None = None,
    source: str | None = None,
    readStatus: str | None = None,
    year: str | None = None,
    hasFile: str | None = None,
) -> list[dict[str, Any]]:
    init_db()
    clauses: list[str] = []
    params: list[Any] = []
    if query:
        clauses.append(
            """
            (p.title LIKE ? OR p.abstract LIKE ? OR p.authors_json LIKE ? OR p.venue LIKE ?
             OR EXISTS (SELECT 1 FROM paper_files pf WHERE pf.paper_id = p.id AND pf.parsed_text LIKE ?)
             OR EXISTS (SELECT 1 FROM annotations a WHERE a.paper_id = p.id AND (a.text LIKE ? OR a.note LIKE ? OR a.translation LIKE ?)))
            """
        )
        like = f"%{query}%"
        params.extend([like, like, like, like, like, like, like, like])
    if collection:
        clauses.append("EXISTS (SELECT 1 FROM paper_collections pc JOIN collections c ON c.id = pc.collection_id WHERE pc.paper_id = p.id AND c.name = ?)")
        params.append(collection)
    if tag:
        clauses.append("EXISTS (SELECT 1 FROM paper_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.paper_id = p.id AND t.name = ?)")
        params.append(tag)
    if source:
        clauses.append("p.source = ?")
        params.append(source)
    if readStatus:
        clauses.append("p.read_status = ?")
        params.append(readStatus)
    if year:
        clauses.append("p.year = ?")
        params.append(year)
    if hasFile in {"with", "available", "remote", "missing"}:
        clauses.append("EXISTS (SELECT 1 FROM paper_files pf WHERE pf.paper_id = p.id)")
    elif hasFile == "without":
        clauses.append("NOT EXISTS (SELECT 1 FROM paper_files pf WHERE pf.paper_id = p.id)")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT p.*, 
                   (SELECT COUNT(*) FROM annotations a WHERE a.paper_id = p.id) AS annotation_count,
                   (SELECT COUNT(*) FROM paper_files pf WHERE pf.paper_id = p.id) AS file_count
            FROM papers p
            {where}
            ORDER BY file_count DESC, p.updated_at DESC, p.id DESC
            LIMIT 300
            """,
            params,
        ).fetchall()
        summaries = [_paper_summary(conn, row) for row in rows]
        if hasFile == "available":
            summaries = [paper for paper in summaries if _paper_has_available_file(conn, paper["id"])]
        elif hasFile == "remote":
            summaries = [paper for paper in summaries if _paper_has_remote_file(conn, paper["id"])]
        elif hasFile == "missing":
            summaries = [paper for paper in summaries if _paper_has_missing_file(conn, paper["id"])]
        return summaries


@app.get("/papers/facets")
def paper_facets() -> dict[str, list[dict[str, Any]]]:
    init_db()
    with connect() as conn:
        return {
            "sources": _facet_rows(conn, "SELECT source AS value, COUNT(*) AS count FROM papers WHERE source IS NOT NULL AND TRIM(source) != '' GROUP BY source ORDER BY count DESC, value"),
            "readStatuses": _facet_rows(conn, "SELECT read_status AS value, COUNT(*) AS count FROM papers WHERE read_status IS NOT NULL AND TRIM(read_status) != '' GROUP BY read_status ORDER BY count DESC, value"),
            "years": _facet_rows(conn, "SELECT year AS value, COUNT(*) AS count FROM papers WHERE year IS NOT NULL AND TRIM(year) != '' GROUP BY year ORDER BY year DESC"),
            "tags": _facet_rows(
                conn,
                """
                SELECT t.name AS value, COUNT(DISTINCT pt.paper_id) AS count
                FROM tags t
                JOIN paper_tags pt ON pt.tag_id = t.id
                GROUP BY t.name
                ORDER BY count DESC, value
                """,
            ),
            "collections": _facet_rows(
                conn,
                """
                SELECT c.name AS value, COUNT(DISTINCT pc.paper_id) AS count
                FROM collections c
                JOIN paper_collections pc ON pc.collection_id = c.id
                GROUP BY c.name
                ORDER BY count DESC, value
                """,
            ),
        }


@app.patch("/papers/batch")
def batch_update_papers(payload: BatchPaperUpdatePayload) -> dict[str, Any]:
    init_db()
    paper_ids = _unique_int_ids(payload.paperIds)
    if not paper_ids:
        raise HTTPException(status_code=400, detail="请选择至少一篇文献。")
    if len(paper_ids) > 200:
        raise HTTPException(status_code=400, detail="单次最多批量处理 200 篇文献。")
    if payload.readStatus and payload.readStatus not in READ_STATUSES:
        raise HTTPException(status_code=400, detail="不支持的阅读状态。")
    add_tags = _normalize_name_list(payload.addTags or [])
    add_collections = _normalize_name_list(payload.addCollections or [])
    if not payload.readStatus and not add_tags and not add_collections:
        raise HTTPException(status_code=400, detail="没有需要批量应用的更新。")

    now = now_iso()
    updated = 0
    missing: list[int] = []
    with connect() as conn:
        for paper_id in paper_ids:
            row = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
            if not row:
                missing.append(paper_id)
                continue
            if payload.readStatus:
                conn.execute("UPDATE papers SET read_status = ?, updated_at = ? WHERE id = ?", (payload.readStatus, now, paper_id))
            if add_tags:
                existing_tags = [
                    item["name"]
                    for item in conn.execute(
                        """
                        SELECT t.name
                        FROM tags t
                        JOIN paper_tags pt ON pt.tag_id = t.id
                        WHERE pt.paper_id = ?
                        """,
                        (paper_id,),
                    ).fetchall()
                ]
                replace_tags(conn, paper_id, _merge_names(existing_tags, add_tags), "local")
            if add_collections:
                existing_collections = [
                    item["name"]
                    for item in conn.execute(
                        """
                        SELECT c.name
                        FROM collections c
                        JOIN paper_collections pc ON pc.collection_id = c.id
                        WHERE pc.paper_id = ?
                        """,
                        (paper_id,),
                    ).fetchall()
                ]
                replace_collections(conn, paper_id, _merge_names(existing_collections, add_collections), "local")
            if add_tags or add_collections:
                conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            updated += 1
    return {
        "requested": len(paper_ids),
        "updated": updated,
        "missing": missing,
        "readStatus": payload.readStatus,
        "addedTags": add_tags,
        "addedCollections": add_collections,
    }


@app.get("/papers/{paper_id}")
def get_paper(paper_id: int) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        return _paper_detail(conn, row)


@app.delete("/papers/{paper_id}")
def delete_paper(paper_id: int) -> dict[str, Any]:
    init_db()
    data_dir = get_data_dir().resolve()
    managed_pdf_dir = (data_dir / "pdfs").resolve()
    with connect() as conn:
        row = conn.execute("SELECT id, title FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        file_rows = conn.execute("SELECT path FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchall()
        file_paths = [Path(item["path"]) for item in file_rows if item["path"]]
        conn.execute("DELETE FROM papers WHERE id = ?", (paper_id,))

    removed_files = 0
    skipped_files = 0
    for file_path in file_paths:
        try:
            resolved = file_path.resolve()
        except OSError:
            skipped_files += 1
            continue
        try:
            if resolved.is_file() and resolved.is_relative_to(managed_pdf_dir):
                resolved.unlink()
                removed_files += 1
            elif resolved.exists():
                skipped_files += 1
        except OSError:
            skipped_files += 1

    return {
        "deleted": True,
        "id": paper_id,
        "title": row["title"],
        "fileRecords": len(file_rows),
        "removedFiles": removed_files,
        "skippedFiles": skipped_files,
    }


@app.get("/papers/{paper_id}/knowledge-status")
def get_paper_knowledge_status(paper_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _require_knowledge_mode(conn)
        row = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        chunk_status = _knowledge_chunk_status(conn, paper_id=paper_id)
        embedding_status = _knowledge_embedding_status(conn, paper_id=paper_id)
    return {
        "paperId": paper_id,
        "chunk": chunk_status,
        "embedding": embedding_status,
        "ready": int(chunk_status.get("chunks") or 0) > 0,
        "canIndex": bool(embedding_status.get("configured")) and int(chunk_status.get("chunks") or 0) > 0,
        "semanticReady": bool(embedding_status.get("configured"))
        and int(chunk_status.get("chunks") or 0) > 0
        and int(embedding_status.get("pending") or 0) == 0
        and int(embedding_status.get("failed") or 0) == 0
        and int(embedding_status.get("staleEmbeddings") or 0) == 0,
    }


@app.patch("/papers/{paper_id}")
def update_paper(paper_id: int, payload: PaperUpdatePayload, background_tasks: BackgroundTasks) -> dict[str, Any]:
    init_db()
    provided = payload.model_fields_set
    assignments: list[str] = []
    params: list[Any] = []

    if "title" in provided:
        title = (payload.title or "").strip()
        if not title:
            raise HTTPException(status_code=400, detail="标题不能为空。")
        assignments.append("title = ?")
        params.append(title)
    if "authors" in provided:
        assignments.append("authors_json = ?")
        params.append(json_dump(_normalize_authors(payload.authors or [])))
    for attr, column in [("year", "year"), ("doi", "doi"), ("venue", "venue"), ("abstract", "abstract")]:
        if attr in provided:
            assignments.append(f"{column} = ?")
            params.append(_clean_optional_string(getattr(payload, attr)))
    if "arxivId" in provided:
        assignments.append("arxiv_id = ?")
        params.append(_clean_optional_string(payload.arxivId))
    if "readStatus" in provided:
        read_status = payload.readStatus or "unread"
        if read_status not in READ_STATUSES:
            raise HTTPException(status_code=400, detail="不支持的阅读状态。")
        assignments.append("read_status = ?")
        params.append(read_status)

    with connect() as conn:
        if not conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Paper not found")
        if assignments:
            params.extend([now_iso(), paper_id])
            conn.execute(
                f"UPDATE papers SET {', '.join(assignments)}, updated_at = ? WHERE id = ?",
                params,
            )
        if "tags" in provided:
            replace_tags(conn, paper_id, _normalize_name_list(payload.tags or []), "local")
        if "collections" in provided:
            replace_collections(conn, paper_id, _normalize_name_list(payload.collections or []), "local")
        if "tags" in provided or "collections" in provided:
            conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now_iso(), paper_id))
        if assignments or "tags" in provided or "collections" in provided:
            _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
    return get_paper(paper_id)


@app.post("/papers/{paper_id}/infer-title")
def infer_paper_title_from_pdf(paper_id: int, apply: bool = False) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        paper_row = conn.execute("SELECT id, title FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not paper_row:
            raise HTTPException(status_code=404, detail="Paper not found")

        file_rows = conn.execute(
            """
            SELECT id, path, original_name, parsed_text, page_count, updated_at
            FROM paper_files
            WHERE paper_id = ?
            ORDER BY
              CASE WHEN lower(coalesce(mime_type, '')) = 'application/pdf' THEN 0 ELSE 1 END,
              CASE WHEN page_count IS NULL THEN 1 ELSE 0 END,
              updated_at DESC,
              id DESC
            """,
            (paper_id,),
        ).fetchall()
        if not file_rows:
            raise HTTPException(status_code=400, detail="当前文献还没有关联 PDF。")

        title_result = _infer_title_from_paper_files(file_rows)
        if not title_result:
            raise HTTPException(status_code=400, detail="没有从已关联 PDF 中识别到可信标题。")

        normalized_title = _normalize_paper_title(title_result["title"])
        if not normalized_title:
            raise HTTPException(status_code=400, detail="没有从已关联 PDF 中识别到可信标题。")

        updated_paper = None
        if apply:
            conn.execute("UPDATE papers SET title = ?, updated_at = ? WHERE id = ?", (normalized_title, now_iso(), paper_id))
            updated_paper = _paper_detail(conn, conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone())

    return {
        "paperId": paper_id,
        "title": normalized_title,
        "previousTitle": paper_row["title"],
        "source": title_result["source"],
        "fileId": title_result["fileId"],
        "originalName": title_result["originalName"],
        "applied": apply,
        "paper": updated_paper,
    }


@app.post("/papers/{paper_id}/enrich-metadata")
async def enrich_paper_metadata(paper_id: int, payload: MetadataEnrichmentPayload | None = None) -> dict[str, Any]:
    init_db()
    force = bool(payload.force) if payload else False
    source = payload.source if payload else "auto"
    with connect() as conn:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        paper = _paper_detail(conn, row)
    try:
        metadata = await enrich_metadata_for_paper(paper, source)
    except MetadataEnrichmentError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"元数据补全服务暂时不可用：{exc}") from exc

    applied = _apply_enriched_metadata(paper_id, paper, metadata, force)
    return {
        "paper": get_paper(paper_id),
        "source": metadata.get("source"),
        "matchedBy": metadata.get("matchedBy"),
        "confidence": metadata.get("confidence"),
        "appliedFields": applied,
    }


@app.post("/papers/{paper_id}/metadata-candidate")
async def metadata_candidate(paper_id: int, payload: MetadataEnrichmentPayload | None = None) -> dict[str, Any]:
    init_db()
    source = payload.source if payload else "auto"
    with connect() as conn:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        paper = _paper_detail(conn, row)
    try:
        candidate = await enrich_metadata_for_paper(paper, source)
    except MetadataEnrichmentError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"元数据补全服务暂时不可用：{exc}") from exc
    return {"paperId": paper_id, "candidate": candidate, "diff": _metadata_diff(paper, candidate)}


@app.post("/papers/enrich-metadata/batch")
async def enrich_paper_metadata_batch(payload: BatchMetadataEnrichmentPayload | None = None) -> dict[str, Any]:
    init_db()
    payload = payload or BatchMetadataEnrichmentPayload()
    limit = max(1, min(int(payload.limit or 20), 50))
    paper_ids = payload.paperIds[:limit] if payload.paperIds else []
    if not paper_ids:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT id FROM papers
                WHERE doi IS NOT NULL OR arxiv_id IS NOT NULL OR title IS NOT NULL
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            paper_ids = [int(row["id"]) for row in rows]

    items: list[dict[str, Any]] = []
    updated = 0
    skipped = 0
    failed = 0
    for paper_id in paper_ids:
        with connect() as conn:
            row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
            if not row:
                failed += 1
                items.append({"paperId": paper_id, "status": "failed", "error": "Paper not found", "appliedFields": []})
                continue
            paper = _paper_detail(conn, row)
        try:
            metadata = await enrich_metadata_for_paper(paper, payload.source)
            applied = _apply_enriched_metadata(paper_id, paper, metadata, payload.force)
            if applied:
                updated += 1
                status = "updated"
            else:
                skipped += 1
                status = "skipped"
            items.append(
                {
                    "paperId": paper_id,
                    "title": paper.get("title"),
                    "status": status,
                    "source": metadata.get("source"),
                    "matchedBy": metadata.get("matchedBy"),
                    "confidence": metadata.get("confidence"),
                    "appliedFields": applied,
                }
            )
        except Exception as exc:
            failed += 1
            items.append({"paperId": paper_id, "title": paper.get("title"), "status": "failed", "error": str(exc), "appliedFields": []})
    return {"total": len(paper_ids), "updated": updated, "skipped": skipped, "failed": failed, "items": items}


@app.post("/papers/import/pdf")
def import_pdf(background_tasks: BackgroundTasks, file: UploadFile = File(...)) -> dict[str, Any]:
    init_db()
    now = now_iso()
    temp_name = Path(file.filename or "Untitled Paper").stem
    title = _infer_pdf_import_title(file, temp_name)
    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO papers(title, authors_json, source, created_at, updated_at)
            VALUES(?, '[]', 'local', ?, ?)
            """,
            (title, now, now),
        )
        paper_id = int(cursor.lastrowid)
        _store_uploaded_pdf(conn, paper_id, file, now)
        knowledge = _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks, rebuild_sections=True)
    detail = get_paper(paper_id)
    detail["knowledge"] = knowledge
    return detail


@app.post("/papers/{paper_id}/files")
def attach_pdf_to_paper(paper_id: int, background_tasks: BackgroundTasks, file: UploadFile = File(...)) -> dict[str, Any]:
    init_db()
    now = now_iso()
    with connect() as conn:
        if not conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Paper not found")
        _store_uploaded_pdf(conn, paper_id, file, now)
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        knowledge = _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks, rebuild_sections=True)
    detail = get_paper(paper_id)
    detail["knowledge"] = knowledge
    return detail


@app.post("/papers/{paper_id}/download-arxiv-pdf")
def download_arxiv_pdf_for_paper(paper_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        paper = _paper_detail(conn, row)
    arxiv_id = _clean_optional_string(paper.get("arxiv_id"))
    if not arxiv_id:
        raise HTTPException(status_code=400, detail="这篇文献没有 arXiv ID，无法自动下载 arXiv PDF。")
    downloaded_file = _download_discovery_pdf(
        paper_id,
        {
            "source": "arxiv",
            "title": paper.get("title"),
            "arxiv_id": arxiv_id,
            "pdfUrl": f"https://arxiv.org/pdf/{arxiv_id}",
        },
    )
    knowledge = _refresh_paper_after_pdf_id(paper_id) if downloaded_file else None
    return {"paper": get_paper(paper_id), "downloadedFile": downloaded_file, "knowledge": knowledge}


@app.post("/papers/{paper_id}/files/{file_id}/download-mendeley")
async def download_mendeley_pdf_for_paper(paper_id: int, file_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        row = conn.execute(
            """
            SELECT pf.*
            FROM paper_files pf
            WHERE pf.id = ? AND pf.paper_id = ?
            """,
            (file_id, paper_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="File not found")
        if not _paper_file_is_remote(row):
            if Path(row["path"]).exists():
                return {
                    "paper": get_paper(paper_id),
                    "downloadedFile": {
                        "id": row["id"],
                        "sourceFileId": row["id"],
                        "originalName": row["original_name"],
                        "status": "existing",
                        "pageCount": row["page_count"],
                    },
                    "knowledge": None,
                }
            raise HTTPException(status_code=400, detail="这不是可下载的 Mendeley 云端文件。")

    mendeley_file_id = _mendeley_remote_file_id(row)
    if not mendeley_file_id:
        raise HTTPException(status_code=400, detail="无法识别 Mendeley 云端文件 ID，请重新同步官方库后再试。")

    file_item = {
        "id": mendeley_file_id,
        "file_name": row["original_name"] or f"{mendeley_file_id}.pdf",
        "mime_type": row["mime_type"] or "application/pdf",
    }
    try:
        path = await download_mendeley_remote_file(file_item)
        pdf_hash = await asyncio.to_thread(file_hash, path)
    except MendeleyAPIError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=_mendeley_download_http_error(exc.response.status_code)) from exc
    except (httpx.HTTPError, OSError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Mendeley PDF 下载失败：{exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Mendeley PDF 解析失败：{exc}") from exc

    now = now_iso()
    original_name = row["original_name"] or path.name
    parse_file_id: int | None = None
    with connect() as conn:
        existing = conn.execute(
            """
            SELECT *
            FROM paper_files
            WHERE paper_id = ? AND id != ? AND file_hash = ?
            """,
            (paper_id, file_id, pdf_hash),
        ).fetchone()
        if existing:
            existing_path = Path(existing["path"])
            same_path = existing_path == path
            if existing_path.exists() and not same_path:
                path.unlink(missing_ok=True)
                status = "existing"
                page_count = existing["page_count"]
            else:
                conn.execute(
                    """
                    UPDATE paper_files
                    SET path = ?, original_name = ?, mime_type = ?, file_hash = ?,
                        page_count = NULL, source = 'mendeley-api-download',
                        parse_status = 'pending', parsed_text = '', updated_at = ?
                    WHERE id = ?
                    """,
                    (str(path), original_name, row["mime_type"] or "application/pdf", pdf_hash, now, existing["id"]),
                )
                status = "downloaded"
                page_count = None
                parse_file_id = int(existing["id"])
            conn.execute("UPDATE annotations SET file_id = ? WHERE paper_id = ? AND file_id = ?", (existing["id"], paper_id, file_id))
            conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            downloaded_file = {
                "id": existing["id"],
                "sourceFileId": file_id,
                "originalName": existing["original_name"] or original_name,
                "status": status,
                "pageCount": page_count,
                "parseQueued": bool(parse_file_id),
            }
        else:
            cursor = conn.execute(
                """
                INSERT INTO paper_files(
                    paper_id, path, original_name, mime_type, file_hash, page_count,
                    source, parse_status, parsed_text, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, 'mendeley-api-download', ?, ?, ?, ?)
                """,
                (
                    paper_id,
                    str(path),
                    original_name,
                    row["mime_type"] or "application/pdf",
                    pdf_hash,
                    None,
                    "pending",
                    "",
                    now,
                    now,
                ),
            )
            downloaded_file_id = int(cursor.lastrowid)
            conn.execute("UPDATE annotations SET file_id = ? WHERE paper_id = ? AND file_id = ?", (downloaded_file_id, paper_id, file_id))
            conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            downloaded_file = {
                "id": downloaded_file_id,
                "sourceFileId": file_id,
                "originalName": original_name,
                "status": "downloaded",
                "pageCount": None,
                "parseQueued": True,
            }
            parse_file_id = downloaded_file_id
    if parse_file_id:
        with connect() as conn:
            build_knowledge = _knowledge_mode_enabled(conn)
        background_tasks.add_task(_parse_downloaded_paper_file, paper_id, parse_file_id, build_knowledge)
    return {"paper": get_paper(paper_id), "downloadedFile": downloaded_file, "knowledge": None}


@app.post("/papers/import/metadata")
def import_metadata(payload: MetadataImportPayload) -> dict[str, Any]:
    init_db()
    fmt = payload.format.lower().strip()
    if fmt not in {"bibtex", "ris", "csl-json"}:
        raise HTTPException(status_code=400, detail="Unsupported metadata format")
    try:
        records = _parse_metadata_records(fmt, payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not records:
        raise HTTPException(status_code=400, detail="No metadata records found")

    now = now_iso()
    imported = 0
    with connect() as conn:
        for record in records:
            external_key = record.get("doi") or record.get("arxiv_id") or f"metadata:{record['title']}"
            existing = conn.execute(
                "SELECT id FROM papers WHERE source = 'metadata' AND external_key = ?",
                (external_key,),
            ).fetchone()
            values = (
                record["title"],
                json_dump(record.get("authors", [])),
                record.get("year"),
                record.get("doi"),
                record.get("arxiv_id"),
                record.get("venue"),
                record.get("abstract"),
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
            else:
                conn.execute(
                    """
                    INSERT INTO papers(
                        title, authors_json, year, doi, arxiv_id, venue, abstract,
                        source, external_key, created_at, updated_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, 'metadata', ?, ?, ?)
                    """,
                    (*values[:-1], now, now),
                )
            imported += 1
    return {"imported": imported}


@app.post("/papers/import/link")
async def import_link(payload: LinkImportPayload) -> dict[str, Any]:
    init_db()
    try:
        seed = metadata_seed_from_identifier(payload.value)
        metadata = await enrich_metadata_for_paper(seed, "auto")
    except MetadataEnrichmentError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"元数据服务暂时不可用：{exc}") from exc

    now = now_iso()
    doi = _clean_optional_string(metadata.get("doi") or seed.get("doi"))
    arxiv_id = _clean_optional_string(metadata.get("arxiv_id") or seed.get("arxiv_id"))
    with connect() as conn:
        existing = _find_existing_by_identifier(conn, doi, arxiv_id)
        if existing:
            paper = _paper_detail(conn, existing)
            applied = _apply_enriched_metadata(paper["id"], paper, metadata, force=False)
            return {
                "paper": get_paper(paper["id"]),
                "created": False,
                "source": metadata.get("source"),
                "matchedBy": metadata.get("matchedBy"),
                "confidence": metadata.get("confidence"),
                "appliedFields": applied,
            }

        title = metadata.get("title") or seed.get("title") or payload.value.strip()
        authors = _normalize_authors(metadata.get("authors") or [])
        external_key = f"{metadata.get('source') or 'link'}:{doi or arxiv_id or title}"
        cursor = conn.execute(
            """
            INSERT INTO papers(
                title, authors_json, year, doi, arxiv_id, venue, abstract,
                source, external_key, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, 'metadata', ?, ?, ?)
            """,
            (
                title,
                json_dump(authors),
                _clean_optional_string(metadata.get("year")),
                doi,
                arxiv_id,
                _clean_optional_string(metadata.get("venue")),
                _clean_optional_string(metadata.get("abstract")),
                external_key,
                now,
                now,
            ),
        )
        paper_id = int(cursor.lastrowid)
    return {
        "paper": get_paper(paper_id),
        "created": True,
        "source": metadata.get("source"),
        "matchedBy": metadata.get("matchedBy"),
        "confidence": metadata.get("confidence"),
        "appliedFields": ["title", "authors", "year", "doi", "arxiv_id", "venue", "abstract"],
    }


def _parse_paper_impl(paper_id: int, background_tasks: BackgroundTasks | None = None) -> dict[str, Any]:
    now = now_iso()
    with connect() as conn:
        paper = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
        files = conn.execute("SELECT * FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchall()
        parsed = 0
        for file_row in files:
            path = Path(file_row["path"])
            if not path.exists():
                if _paper_file_is_remote(file_row):
                    continue
                conn.execute(
                    "UPDATE paper_files SET parse_status = 'missing', updated_at = ? WHERE id = ?",
                    (now, file_row["id"]),
                )
                continue
            if sanitize_pdf_file(path):
                conn.execute(
                    "UPDATE paper_files SET file_hash = ?, updated_at = ? WHERE id = ?",
                    (file_hash(path), now, file_row["id"]),
                )
            page_count, parsed_text = inspect_pdf(path)
            conn.execute(
                """
                UPDATE paper_files
                SET page_count = ?, parsed_text = ?, parse_status = ?, updated_at = ?
                WHERE id = ?
                """,
                (page_count, parsed_text, "parsed" if parsed_text else "pending", now, file_row["id"]),
            )
            parsed += 1
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        knowledge = _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks, rebuild_sections=True)
    detail = get_paper(paper_id)
    detail["parsedFiles"] = parsed
    detail["knowledge"] = knowledge
    return detail


@app.post("/papers/{paper_id}/parse")
def parse_paper(paper_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    return _parse_paper_impl(paper_id, background_tasks=background_tasks)


@app.get("/papers/{paper_id}/sections")
def list_paper_sections(paper_id: int) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        paper = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
        sections = _list_paper_sections(conn, paper_id)
    return {
        "paperId": paper_id,
        "total": len(sections),
        "sections": sections,
    }


@app.post("/papers/{paper_id}/sections/parse")
def parse_paper_sections(paper_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        paper = conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
        created = _rebuild_paper_sections(conn, paper_id)
        sections = _list_paper_sections(conn, paper_id)
        knowledge = _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks, sections_created=created)
    return {
        "paperId": paper_id,
        "created": created,
        "total": len(sections),
        "sections": sections,
        "knowledge": knowledge,
    }


@app.get("/files/{file_id}")
def get_file(file_id: int) -> FileResponse:
    with connect() as conn:
        row = conn.execute("SELECT * FROM paper_files WHERE id = ?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="File not found")
    path = Path(row["path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="PDF file no longer exists")
    return FileResponse(path, media_type=row["mime_type"] or "application/pdf", filename=row["original_name"] or path.name)


@app.post("/papers/{paper_id}/annotations")
def create_annotation(paper_id: int, payload: AnnotationPayload, background_tasks: BackgroundTasks) -> dict[str, Any]:
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Annotation text cannot be empty")
    now = now_iso()
    normalized_text = " ".join(text.split()).casefold()
    with connect() as conn:
        if not conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Paper not found")
        if payload.fileId is not None:
            _validate_paper_file(conn, paper_id, payload.fileId)
        # Mainstream readers treat re-highlighting the same content as updating
        # the existing highlight instead of stacking another layer. Merge local
        # duplicates on the same file/page with the same normalized text so
        # repeated saves update color/translation/note rather than piling up
        # overlapping rectangles of different colors.
        duplicate = conn.execute(
            """
            SELECT * FROM annotations
            WHERE paper_id = ? AND source = 'local'
              AND file_id IS ? AND page_number IS ?
            ORDER BY id DESC LIMIT 1
            """,
            (paper_id, payload.fileId, payload.pageNumber),
        ).fetchone()
        if duplicate and " ".join((duplicate["text"] or "").split()).casefold() == normalized_text:
            updates: dict[str, Any] = {
                "color": _normalize_annotation_color(payload.color),
                "updated_at": now,
            }
            translation = _clean_optional_string(payload.translation)
            if translation:
                updates["translation"] = translation
            note = _clean_optional_string(payload.note)
            if note:
                updates["note"] = note
            if payload.position:
                updates["position_json"] = json_dump(payload.position)
            assignments = ", ".join(f"{name} = ?" for name in updates)
            conn.execute(
                f"UPDATE annotations SET {assignments} WHERE id = ?",
                (*updates.values(), duplicate["id"]),
            )
            row = conn.execute("SELECT * FROM annotations WHERE id = ?", (duplicate["id"],)).fetchone()
            _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
            result = dict(_annotation(row))
            result["merged"] = True
            return result
        cursor = conn.execute(
            """
            INSERT INTO annotations(
                paper_id, file_id, text, translation, note, page_number, color,
                position_json, source, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, 'local', ?, ?)
            """,
            (
                paper_id,
                payload.fileId,
                text,
                _clean_optional_string(payload.translation),
                _clean_optional_string(payload.note),
                payload.pageNumber,
                _normalize_annotation_color(payload.color),
                json_dump(payload.position) if payload.position else None,
                now,
                now,
            ),
        )
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        annotation_id = int(cursor.lastrowid)
        row = conn.execute("SELECT * FROM annotations WHERE id = ?", (annotation_id,)).fetchone()
        _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
        return _annotation(row)


@app.patch("/papers/{paper_id}/annotations/{annotation_id}")
def update_annotation(paper_id: int, annotation_id: int, payload: AnnotationUpdatePayload, background_tasks: BackgroundTasks) -> dict[str, Any]:
    updates = _annotation_update_values(paper_id, payload)
    if not updates:
        raise HTTPException(status_code=400, detail="No annotation fields to update")
    now = now_iso()
    updates["updated_at"] = now
    assignments = ", ".join(f"{name} = ?" for name in updates)
    values = list(updates.values())
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM annotations WHERE id = ? AND paper_id = ?",
            (annotation_id, paper_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Annotation not found")
        conn.execute(
            f"UPDATE annotations SET {assignments} WHERE id = ? AND paper_id = ?",
            (*values, annotation_id, paper_id),
        )
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        updated = conn.execute("SELECT * FROM annotations WHERE id = ?", (annotation_id,)).fetchone()
        _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
        return _annotation(updated)


@app.delete("/papers/{paper_id}/annotations/{annotation_id}")
def delete_annotation(paper_id: int, annotation_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    now = now_iso()
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM annotations WHERE id = ? AND paper_id = ?",
            (annotation_id, paper_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Annotation not found")
        conn.execute("DELETE FROM annotations WHERE id = ? AND paper_id = ?", (annotation_id, paper_id))
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
    return {"deleted": True, "id": annotation_id}


@app.post("/papers/{paper_id}/translate-selection")
async def translate_selection(paper_id: int, payload: TranslatePayload) -> dict[str, str]:
    from .agent.providers import resolve_translate_llm_settings

    with connect() as conn:
        settings = resolve_translate_llm_settings(conn)
    language = payload.targetLanguage or settings.get("defaultLanguage") or "中文"
    messages = [
        {"role": "system", "content": "You translate academic writing accurately and concisely. Return only the translation."},
        {"role": "user", "content": f"Translate the following passage into {language}:\n\n{payload.text}"},
    ]
    try:
        content, provider, model = await chat(settings, messages)
        return {"translation": content.strip(), "provider": provider, "model": model}
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/papers/{paper_id}/translate-selection/stream")
async def translate_selection_stream(paper_id: int, payload: TranslatePayload) -> StreamingResponse:
    from .agent.providers import resolve_translate_llm_settings

    with connect() as conn:
        settings = resolve_translate_llm_settings(conn)
    language = payload.targetLanguage or settings.get("defaultLanguage") or "中文"
    messages = [
        {"role": "system", "content": "You translate academic writing accurately and concisely. Return only the translation."},
        {"role": "user", "content": f"Translate the following passage into {language}:\n\n{payload.text}"},
    ]
    provider = settings.get("provider", "openai_compatible")
    model = str(settings.get("ollamaModel") if provider == "ollama" else settings.get("model") or "")

    async def generate():
        try:
            async for chunk in chat_stream(settings, messages):
                yield f"data: {json_dump({'delta': chunk})}\n\n"
            yield f"data: {json_dump({'done': True, 'provider': provider, 'model': model})}\n\n"
        except LLMError as exc:
            yield f"data: {json_dump({'error': str(exc)})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/papers/{paper_id}/ask")
async def ask_paper_question(paper_id: int, payload: PaperQuestionPayload) -> dict[str, Any]:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空。")
    paper = get_paper(paper_id)
    semantic_evidence: list[dict[str, Any]] = []
    semantic_warning: str | None = None
    with connect() as conn:
        settings = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
        if payload.useSemanticEvidence and _knowledge_mode_enabled(conn):
            try:
                semantic_result = await _semantic_search_knowledge_embeddings(conn, query=question, paper_id=paper_id, limit=6)
                semantic_evidence = semantic_result.get("items", [])[:6]
            except HTTPException as exc:
                semantic_warning = str(exc.detail)
            except Exception as exc:
                semantic_warning = str(exc)
    messages = _build_paper_question_messages(paper, question, semantic_evidence=semantic_evidence, semantic_warning=semantic_warning)
    try:
        content, provider, model = await chat(settings, messages)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "paperId": paper_id,
        "question": question,
        "answer": content.strip(),
        "provider": provider,
        "model": model,
        "stats": _paper_question_stats(paper, messages, semantic_evidence=len(semantic_evidence), semantic_warning=bool(semantic_warning)),
        "semanticEvidence": semantic_evidence,
        "semanticWarning": semantic_warning,
    }


@app.post("/papers/{paper_id}/context-search")
def search_paper_context(paper_id: int, payload: PaperContextSearchPayload) -> dict[str, Any]:
    query = payload.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="检索关键词不能为空。")
    scope = payload.scope if payload.scope in {"all", "metadata", "text", "sections", "annotations", "reports"} else "all"
    limit = max(1, min(int(payload.limit or 8), 20))
    paper = get_paper(paper_id)
    results = _search_paper_context(paper, query, scope, limit)
    return {
        "paperId": paper_id,
        "query": query,
        "scope": scope,
        "total": len(results),
        "results": results,
    }


@app.post("/papers/{paper_id}/pre-read")
async def generate_pre_read(paper_id: int) -> dict[str, Any]:
    paper = get_paper(paper_id)
    messages = _build_report_messages(paper, "pre_read")
    return await _generate_and_save_report(paper_id, "pre_read", messages)


@app.post("/papers/{paper_id}/report")
async def generate_report(paper_id: int) -> dict[str, Any]:
    paper = get_paper(paper_id)
    messages = _build_report_messages(paper, "reading_report")
    return await _generate_and_save_report(paper_id, "reading_report", messages)


@app.get("/papers/{paper_id}/report/{kind}/prompt-preview")
def report_prompt_preview(paper_id: int, kind: str) -> dict[str, Any]:
    _validate_report_kind(kind)
    paper = get_paper(paper_id)
    messages = _build_report_messages(paper, kind)
    system_prompt = messages[0]["content"]
    user_prompt = messages[1]["content"]
    files = paper.get("files") or []
    annotations = paper.get("annotations") or []
    parsed_files = [file for file in files if file.get("parse_status") == "parsed" or (file.get("parsed_text") or "").strip()]
    stats = {
        "systemChars": len(system_prompt),
        "userChars": len(user_prompt),
        "totalChars": len(system_prompt) + len(user_prompt),
        "files": len(files),
        "parsedFiles": len(parsed_files),
        "annotations": len(annotations),
        "hasAbstract": bool((paper.get("abstract") or "").strip()),
    }
    return {
        "paperId": paper_id,
        "kind": kind,
        "systemPrompt": system_prompt,
        "userPrompt": user_prompt,
        "stats": stats,
        "checks": _report_prompt_checks(paper, kind, stats),
    }


def _build_report_messages(paper: dict[str, Any], kind: str) -> list[dict[str, str]]:
    _validate_report_kind(kind)
    templates = _get_report_templates()
    if kind == "pre_read":
        return [
            {"role": "system", "content": templates["preReadSystem"]},
            {"role": "user", "content": _build_pre_read_prompt(paper, templates["preReadTemplate"])},
        ]
    return [
        {"role": "system", "content": templates["readingReportSystem"]},
        {"role": "user", "content": _build_reading_report_prompt(paper, templates["readingReportTemplate"])},
    ]


def _report_prompt_checks(paper: dict[str, Any], kind: str, stats: dict[str, Any]) -> list[dict[str, str]]:
    templates = _get_report_templates()
    template = templates["preReadTemplate"] if kind == "pre_read" else templates["readingReportTemplate"]
    checks: list[dict[str, str]] = []
    total_chars = int(stats.get("totalChars") or 0)
    files = paper.get("files") or []
    parsed_files = [file for file in files if file.get("parse_status") == "parsed" or (file.get("parsed_text") or "").strip()]
    annotations = paper.get("annotations") or []
    has_abstract = bool((paper.get("abstract") or "").strip())

    if total_chars >= PROMPT_LENGTH_DANGER_CHARS:
        checks.append(
            {
                "key": "prompt_length",
                "status": "danger",
                "title": "提示词过长",
                "detail": f"当前约 {total_chars} 字符，可能超过部分模型上下文窗口；建议减少正文摘录或改用更大上下文模型。",
            }
        )
    elif total_chars >= PROMPT_LENGTH_WARNING_CHARS:
        checks.append(
            {
                "key": "prompt_length",
                "status": "warning",
                "title": "提示词较长",
                "detail": f"当前约 {total_chars} 字符；若生成失败或变慢，可先解析更关键的 PDF 或缩短模板。",
            }
        )
    else:
        checks.append(
            {
                "key": "prompt_length",
                "status": "ok",
                "title": "提示词长度正常",
                "detail": f"当前约 {total_chars} 字符。",
            }
        )

    if "{paper_context}" in template:
        checks.append({"key": "paper_context_placeholder", "status": "ok", "title": "论文资料占位符已配置", "detail": "模板会在指定位置插入论文资料。"})
    else:
        checks.append(
            {
                "key": "paper_context_placeholder",
                "status": "warning",
                "title": "缺少 {paper_context}",
                "detail": "系统会自动把论文资料追加到模板末尾；建议在模板中显式放置该占位符，输出更可控。",
            }
        )

    if kind == "reading_report":
        if "{annotation_evidence}" in template:
            checks.append({"key": "annotation_placeholder", "status": "ok", "title": "批注证据占位符已配置", "detail": "模板会在指定位置插入用户批注证据。"})
        else:
            checks.append(
                {
                    "key": "annotation_placeholder",
                    "status": "warning",
                    "title": "缺少 {annotation_evidence}",
                    "detail": "系统会自动把批注证据追加到模板末尾；建议显式放置该占位符。",
                }
            )

    if not has_abstract and not parsed_files:
        checks.append(
            {
                "key": "material_readiness",
                "status": "danger",
                "title": "论文材料不足",
                "detail": "当前既没有摘要，也没有已解析 PDF 正文；生成结果很可能只能基于标题推断。",
            }
        )
    elif not parsed_files:
        checks.append(
            {
                "key": "material_readiness",
                "status": "warning",
                "title": "缺少 PDF 正文",
                "detail": "当前主要依赖元数据和摘要；若要写阅读报告，建议先解析 PDF。",
            }
        )
    else:
        checks.append(
            {
                "key": "material_readiness",
                "status": "ok",
                "title": "论文材料可用",
                "detail": f"已纳入 {len(parsed_files)} 个已解析文件。",
            }
        )

    if kind == "reading_report":
        if annotations:
            checks.append({"key": "annotation_evidence", "status": "ok", "title": "批注证据可用", "detail": f"将纳入 {len(annotations)} 条批注/笔记/翻译。"})
        else:
            checks.append(
                {
                    "key": "annotation_evidence",
                    "status": "warning",
                    "title": "缺少用户批注",
                    "detail": "阅读报告可以生成，但缺少你的精读证据；建议先补充关键批注。",
                }
            )

    return checks


@app.put("/papers/{paper_id}/report/{kind}")
def save_report(paper_id: int, kind: str, payload: ReportPayload, background_tasks: BackgroundTasks) -> dict[str, Any]:
    _validate_report_kind(kind)
    now = now_iso()
    with connect() as conn:
        if not conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Paper not found")
        _snapshot_existing_report(
            conn,
            paper_id=paper_id,
            kind=kind,
            reason="manual_save",
            next_content=payload.content,
            next_provider="manual",
            next_model=None,
            next_status="draft",
            next_finalized_at=None,
        )
        conn.execute(
            """
            INSERT INTO reading_reports(paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at)
            VALUES(?, ?, ?, 'manual', NULL, 'draft', NULL, ?, ?)
            ON CONFLICT(paper_id, kind) DO UPDATE SET
                content = excluded.content,
                provider = 'manual',
                model = NULL,
                status = 'draft',
                finalized_at = NULL,
                updated_at = excluded.updated_at
            """,
            (paper_id, kind, payload.content, now, now),
        )
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
    return get_paper(paper_id)


@app.get("/papers/{paper_id}/report/{kind}/versions")
def list_report_versions(paper_id: int, kind: str) -> list[dict[str, Any]]:
    _validate_report_kind(kind)
    with connect() as conn:
        if not conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Paper not found")
        rows = conn.execute(
            """
            SELECT *
            FROM reading_report_versions
            WHERE paper_id = ? AND kind = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 80
            """,
            (paper_id, kind),
        ).fetchall()
        return [row_to_dict(row) for row in rows]


@app.post("/papers/{paper_id}/report/{kind}/finalize")
def finalize_report(paper_id: int, kind: str) -> dict[str, Any]:
    _validate_report_kind(kind)
    now = now_iso()
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM reading_reports WHERE paper_id = ? AND kind = ?",
            (paper_id, kind),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Report not found")
        conn.execute(
            """
            UPDATE reading_reports
            SET status = 'final', finalized_at = ?, updated_at = ?
            WHERE paper_id = ? AND kind = ?
            """,
            (now, now, paper_id, kind),
        )
        conn.execute("UPDATE papers SET read_status = 'reported', updated_at = ? WHERE id = ?", (now, paper_id))
    return get_paper(paper_id)


@app.post("/papers/{paper_id}/report/{kind}/versions/{version_id}/restore")
def restore_report_version(paper_id: int, kind: str, version_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    _validate_report_kind(kind)
    now = now_iso()
    with connect() as conn:
        version = conn.execute(
            """
            SELECT *
            FROM reading_report_versions
            WHERE id = ? AND paper_id = ? AND kind = ?
            """,
            (version_id, paper_id, kind),
        ).fetchone()
        if not version:
            raise HTTPException(status_code=404, detail="Report version not found")
        _snapshot_existing_report(
            conn,
            paper_id=paper_id,
            kind=kind,
            reason="restore",
            next_content=version["content"],
            next_provider=version["provider"],
            next_model=version["model"],
            next_status="draft",
            next_finalized_at=None,
        )
        conn.execute(
            """
            INSERT INTO reading_reports(paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at)
            VALUES(?, ?, ?, ?, ?, 'draft', NULL, ?, ?)
            ON CONFLICT(paper_id, kind) DO UPDATE SET
                content = excluded.content,
                provider = excluded.provider,
                model = excluded.model,
                status = 'draft',
                finalized_at = NULL,
                updated_at = excluded.updated_at
            """,
            (paper_id, kind, version["content"], version["provider"], version["model"], now, now),
        )
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        _schedule_paper_knowledge_sync(conn, paper_id, background_tasks=background_tasks)
    return get_paper(paper_id)


@app.get("/papers/{paper_id}/report/{kind}.md")
def export_report(paper_id: int, kind: str) -> PlainTextResponse:
    _validate_report_kind(kind)
    with connect() as conn:
        row = conn.execute(
            "SELECT content FROM reading_reports WHERE paper_id = ? AND kind = ?",
            (paper_id, kind),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Report not found")
    return PlainTextResponse(row["content"], media_type="text/markdown; charset=utf-8")


@app.get("/papers/{paper_id}/export/full.md")
def export_paper_full_markdown(paper_id: int) -> PlainTextResponse:
    with connect() as conn:
        row = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        paper = _paper_detail(conn, row)
    content = _paper_full_markdown(paper)
    filename = quote(_safe_export_filename(f"{paper.get('title') or f'paper-{paper_id}'}-完整阅读归档.md"))
    return PlainTextResponse(
        content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@app.get("/export/bibtex")
def export_bibtex() -> PlainTextResponse:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM papers ORDER BY year DESC, title").fetchall()
    entries = [_paper_to_bibtex(row) for row in rows]
    return PlainTextResponse("\n\n".join(entries), media_type="text/plain; charset=utf-8")


@app.get("/export/ris")
def export_ris() -> PlainTextResponse:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM papers ORDER BY year DESC, title").fetchall()
    entries = [_paper_to_ris(row) for row in rows]
    return PlainTextResponse("\n".join(entries), media_type="text/plain; charset=utf-8")


@app.get("/export/csl-json")
def export_csl_json() -> PlainTextResponse:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM papers ORDER BY year DESC, title").fetchall()
    records = [_paper_to_csl(row) for row in rows]
    return PlainTextResponse(json.dumps(records, ensure_ascii=False, indent=2), media_type="application/json; charset=utf-8")


@app.get("/settings")
def get_settings() -> dict[str, Any]:
    with connect() as conn:
        llm = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
        integrations = load_settings_with_secrets(conn, "integrations", {})
        ui = _normalize_ui_settings(get_setting(conn, "ui", DEFAULT_UI_SETTINGS))
        embedding = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
        workspace_mode = _get_workspace_mode(conn)
    safe = {**DEFAULT_LLM_SETTINGS, **DEFAULT_UI_SETTINGS, **DEFAULT_EMBEDDING_SETTINGS, **llm, **integrations, **ui, **embedding, "workspaceMode": workspace_mode}
    safe["secretsBackend"] = secrets_backend_label()
    if safe.get("apiKey"):
        safe["apiKeySet"] = True
    if safe.get("embeddingApiKey"):
        safe["embeddingApiKeySet"] = True
    if safe.get("rerankerApiKey"):
        safe["rerankerApiKeySet"] = True
    if safe.get("mendeleyClientId"):
        safe["mendeleyClientIdSet"] = True
    if safe.get("mendeleyClientSecret"):
        safe["mendeleyClientSecretSet"] = True
    return {k: v for k, v in safe.items() if k not in {"apiKey", "embeddingApiKey", "rerankerApiKey", "mendeleyClientId", "mendeleyClientSecret"}}


INTEGRATION_SETTING_KEYS = {"zoteroPath", "mendeleyPath", "mendeleyClientId", "mendeleyClientSecret", "mendeleyRedirectUri"}
UI_SETTING_KEYS = {"uiFontFamily", "uiFontScale", "uiDensity", "uiTheme"}
EMBEDDING_SETTING_KEYS = {
    "embeddingProvider",
    "embeddingBaseUrl",
    "embeddingApiKey",
    "embeddingModel",
    "embeddingDimension",
    "embeddingPath",
    "embeddingBatchSize",
    "embeddingQueryInstruction",
    "embeddingAutoIndex",
    "rerankerEnabled",
    "rerankerBaseUrl",
    "rerankerApiKey",
    "rerankerModel",
    "rerankerPath",
    "rerankerTopN",
}
WORKSPACE_SETTING_KEYS = {"workspaceMode"}


def _split_settings_payload(payload_data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    llm_payload = {
        key: value
        for key, value in payload_data.items()
        if key not in INTEGRATION_SETTING_KEYS and key not in UI_SETTING_KEYS and key not in EMBEDDING_SETTING_KEYS and key not in WORKSPACE_SETTING_KEYS
    }
    integration_payload = {key: value for key, value in payload_data.items() if key in INTEGRATION_SETTING_KEYS}
    ui_payload = {key: value for key, value in payload_data.items() if key in UI_SETTING_KEYS}
    embedding_payload = {key: value for key, value in payload_data.items() if key in EMBEDDING_SETTING_KEYS}
    workspace_payload = {key: value for key, value in payload_data.items() if key in WORKSPACE_SETTING_KEYS}
    return llm_payload, integration_payload, ui_payload, embedding_payload, workspace_payload


def _settings_for_llm_test(payload: LLMTestPayload) -> dict[str, Any]:
    payload_data = payload.model_dump(exclude_none=True)
    llm_payload, _, _, _, _ = _split_settings_payload(payload_data)
    with connect() as conn:
        previous = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
    settings = {**DEFAULT_LLM_SETTINGS, **previous, **llm_payload}
    if not settings.get("apiKey") and previous.get("apiKey"):
        settings["apiKey"] = previous["apiKey"]
    return settings


def _settings_for_embedding_test(payload: EmbeddingTestPayload) -> dict[str, Any]:
    payload_data = payload.model_dump(exclude_none=True)
    _, _, _, embedding_payload, _ = _split_settings_payload(payload_data)
    with connect() as conn:
        previous = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    settings = _normalize_embedding_settings({**previous, **embedding_payload})
    if not settings.get("embeddingApiKey") and previous.get("embeddingApiKey"):
        settings["embeddingApiKey"] = previous["embeddingApiKey"]
    if not settings.get("rerankerApiKey") and previous.get("rerankerApiKey"):
        settings["rerankerApiKey"] = previous["rerankerApiKey"]
    return settings


def _settings_for_reranker_test(payload: RerankerTestPayload) -> dict[str, Any]:
    payload_data = payload.model_dump(exclude_none=True)
    with connect() as conn:
        previous = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    merged = {**previous, **payload_data}
    if "rerankerEnabled" not in payload_data:
        merged["rerankerEnabled"] = True
    settings = _normalize_embedding_settings(merged)
    if not settings.get("embeddingApiKey") and previous.get("embeddingApiKey"):
        settings["embeddingApiKey"] = previous["embeddingApiKey"]
    if not settings.get("rerankerApiKey") and previous.get("rerankerApiKey"):
        settings["rerankerApiKey"] = previous["rerankerApiKey"]
    return settings


@app.post("/settings/llm")
def save_llm_settings(payload: LLMSettingsPayload) -> dict[str, Any]:
    payload_data = payload.model_dump(exclude_none=True)
    llm_payload, integration_payload, ui_payload, embedding_payload, workspace_payload = _split_settings_payload(payload_data)
    with connect() as conn:
        previous = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
        settings = {**DEFAULT_LLM_SETTINGS, **previous, **llm_payload}
        if not settings.get("apiKey") and previous.get("apiKey"):
            settings["apiKey"] = previous["apiKey"]
        persist_secret_fields(conn, "llm", settings)
        from .agent.providers import sync_legacy_llm_to_default_provider

        sync_legacy_llm_to_default_provider(conn, settings)
        previous_integrations = load_settings_with_secrets(conn, "integrations", {})
        integrations = {**previous_integrations, **integration_payload}
        if not integrations.get("mendeleyClientId") and previous_integrations.get("mendeleyClientId"):
            integrations["mendeleyClientId"] = previous_integrations["mendeleyClientId"]
        if not integrations.get("mendeleyClientSecret") and previous_integrations.get("mendeleyClientSecret"):
            integrations["mendeleyClientSecret"] = previous_integrations["mendeleyClientSecret"]
        persist_secret_fields(conn, "integrations", integrations)
        ui_settings = _normalize_ui_settings({**get_setting(conn, "ui", DEFAULT_UI_SETTINGS), **ui_payload})
        upsert_setting(conn, "ui", ui_settings)
        previous_embedding = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
        embedding_settings = _normalize_embedding_settings({**previous_embedding, **embedding_payload})
        if not embedding_settings.get("embeddingApiKey") and previous_embedding.get("embeddingApiKey"):
            embedding_settings["embeddingApiKey"] = previous_embedding["embeddingApiKey"]
        if not embedding_settings.get("rerankerApiKey") and previous_embedding.get("rerankerApiKey"):
            embedding_settings["rerankerApiKey"] = previous_embedding["rerankerApiKey"]
        persist_secret_fields(conn, "embedding", embedding_settings)
        if workspace_payload:
            _set_workspace_mode(conn, workspace_payload["workspaceMode"])
    return get_settings()


@app.put("/settings/workspace")
def save_workspace_settings(payload: WorkspaceSettingsPayload) -> dict[str, Any]:
    init_db()
    with connect() as conn:
        _set_workspace_mode(conn, payload.workspaceMode)
    return {"workspaceMode": payload.workspaceMode}


@app.post("/settings/llm/test")
async def test_llm_settings(payload: LLMTestPayload) -> dict[str, Any]:
    settings = _settings_for_llm_test(payload)
    messages = [
        {"role": "system", "content": "你是论文阅读助手的连通性自检程序，只返回简短中文。"},
        {"role": "user", "content": "请回复：连接正常"},
    ]
    started = perf_counter()
    try:
        content, provider, model = await chat(settings, messages)
    except LLMError as exc:
        return {
            "ok": False,
            "provider": settings.get("provider"),
            "model": settings.get("ollamaModel") if settings.get("provider") == "ollama" else settings.get("model"),
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": str(exc),
        }
    return {
        "ok": True,
        "provider": provider,
        "model": model,
        "elapsedMs": round((perf_counter() - started) * 1000),
        "sample": content.strip()[:200],
        "message": "AI 连接测试通过。",
    }


@app.post("/settings/embedding/test")
async def test_embedding_settings(payload: EmbeddingTestPayload) -> dict[str, Any]:
    settings = _settings_for_embedding_test(payload)
    provider = settings.get("embeddingProvider")
    model = settings.get("embeddingModel")
    started = perf_counter()
    configuration_error = _embedding_configuration_error(settings)
    if configuration_error:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "dimension": settings.get("embeddingDimension"),
            "configuredDimension": settings.get("embeddingDimension"),
            "dimensionMatched": None,
            "elapsedMs": 0,
            "message": configuration_error,
        }
    try:
        vectors = await _request_embedding_vectors(settings, ["连接测试"])
    except HTTPException as exc:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "dimension": settings.get("embeddingDimension"),
            "configuredDimension": settings.get("embeddingDimension"),
            "dimensionMatched": None,
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": str(exc.detail),
        }
    except Exception as exc:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "dimension": settings.get("embeddingDimension"),
            "configuredDimension": settings.get("embeddingDimension"),
            "dimensionMatched": None,
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": f"Embedding 连接测试失败：{_safe_error_preview(str(exc))}",
        }
    if not vectors:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "dimension": settings.get("embeddingDimension"),
            "configuredDimension": settings.get("embeddingDimension"),
            "dimensionMatched": False,
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": "Embedding API 没有返回向量。",
        }
    actual_dimension = len(vectors[0])
    configured_dimension = int(settings.get("embeddingDimension") or 0)
    dimension_matched = configured_dimension == actual_dimension
    dimension_note = "" if dimension_matched else f" 注意：当前配置维度为 {configured_dimension}，建议改为 {actual_dimension}。"
    return {
        "ok": True,
        "provider": provider,
        "model": model,
        "dimension": actual_dimension,
        "configuredDimension": configured_dimension,
        "dimensionMatched": dimension_matched,
        "elapsedMs": round((perf_counter() - started) * 1000),
        "message": f"Embedding 连接测试通过，返回 {actual_dimension} 维向量。{dimension_note}",
    }


@app.post("/settings/reranker/test")
async def test_reranker_settings(payload: RerankerTestPayload) -> dict[str, Any]:
    settings = _settings_for_reranker_test(payload)
    model = settings.get("rerankerModel") or ""
    started = perf_counter()
    configuration_error = _reranker_configuration_error(settings, ignore_enabled=True)
    if configuration_error:
        return {
            "ok": False,
            "model": model,
            "elapsedMs": 0,
            "message": configuration_error,
        }
    probe_query = "如何降低大模型推理阶段的 KV cache 显存占用？"
    probe_docs = [
        "Tomatoes require full sunlight and well-drained soil for optimal fruit yield.",
        "We propose adaptive KV cache quantization to reduce GPU memory usage during LLM decoding.",
    ]
    try:
        scores = await _request_rerank_scores(settings, probe_query, probe_docs, top_n=2)
    except HTTPException as exc:
        return {
            "ok": False,
            "model": model,
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": str(exc.detail),
        }
    except Exception as exc:
        return {
            "ok": False,
            "model": model,
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": f"Reranker 连接测试失败：{_safe_error_preview(str(exc))}",
        }
    score_map = dict(scores)
    rel_score = score_map.get(1)
    irrel_score = score_map.get(0)
    top_idx = scores[0][0] if scores else -1
    sanity_note = (
        f"相关片段得分 {rel_score:.4f}，干扰片段得分 {irrel_score:.4f}。"
        if rel_score is not None and irrel_score is not None
        else f"返回 {len(scores)} 条相关性打分。"
    )
    return {
        "ok": True,
        "model": model,
        "elapsedMs": round((perf_counter() - started) * 1000),
        "topScore": round(rel_score, 6) if rel_score is not None else None,
        "bottomScore": round(irrel_score, 6) if irrel_score is not None else None,
        "rankingPassed": top_idx == 1,
        "message": f"Reranker 连接测试通过。{sanity_note}",
    }


@app.post("/settings/llm/models")
async def list_llm_models(payload: LLMTestPayload) -> dict[str, Any]:
    settings = _settings_for_llm_test(payload)
    started = perf_counter()
    try:
        models = await list_models(settings)
    except LLMError as exc:
        return {
            "ok": False,
            "provider": settings.get("provider"),
            "models": [],
            "elapsedMs": round((perf_counter() - started) * 1000),
            "message": str(exc),
        }
    return {
        "ok": True,
        "provider": settings.get("provider"),
        "models": models,
        "elapsedMs": round((perf_counter() - started) * 1000),
        "message": f"已获取 {len(models)} 个模型。",
    }


@app.get("/settings/report-templates")
def get_report_template_settings() -> dict[str, str]:
    return _get_report_templates()


@app.post("/settings/report-templates/validate")
def validate_report_template_settings(payload: ReportTemplateSettingsPayload) -> dict[str, Any]:
    return _validate_report_templates(payload.model_dump())


@app.put("/settings/report-templates")
def save_report_template_settings(payload: ReportTemplateSettingsPayload) -> dict[str, str]:
    templates = _merge_report_templates(payload.model_dump())
    with connect() as conn:
        upsert_setting(conn, "report_templates", templates)
    return templates


@app.post("/settings/report-templates/reset")
def reset_report_template_settings() -> dict[str, str]:
    templates = DEFAULT_REPORT_TEMPLATES.copy()
    with connect() as conn:
        upsert_setting(conn, "report_templates", templates)
    return templates


def _normalize_ui_settings(value: Any) -> dict[str, str]:
    source = value if isinstance(value, dict) else {}
    options = {
        "uiFontFamily": {"system", "modern", "serif", "reading"},
        "uiFontScale": {"xsmall", "small", "normal", "medium", "large", "xlarge", "xxlarge"},
        "uiDensity": {"compact", "cozy", "comfortable"},
        "uiTheme": {"jade", "graphite", "indigo", "warm"},
    }
    normalized = DEFAULT_UI_SETTINGS.copy()
    for key, allowed in options.items():
        candidate = str(source.get(key) or normalized[key])
        if candidate in allowed:
            normalized[key] = candidate
    return normalized


def _get_workspace_mode(conn: Any) -> WorkspaceMode | None:
    stored = get_setting(conn, "workspace", None)
    if isinstance(stored, dict) and stored.get("workspaceMode") in {"reading", "knowledge"}:
        return stored["workspaceMode"]
    legacy_tables = ("papers", "sync_runs", "reading_reports", "knowledge_chunks")
    has_legacy_data = any(
        bool(conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone())
        for table in legacy_tables
    )
    if not has_legacy_data:
        has_legacy_data = bool(
            conn.execute(
                "SELECT 1 FROM settings WHERE key NOT IN ('workspace', 'knowledge_chunks_signature') LIMIT 1"
            ).fetchone()
        )
    if has_legacy_data:
        _set_workspace_mode(conn, "knowledge")
        return "knowledge"
    return None


def _set_workspace_mode(conn: Any, mode: WorkspaceMode) -> None:
    upsert_setting(conn, "workspace", {"workspaceMode": mode})


def _knowledge_mode_enabled(conn: Any) -> bool:
    return _get_workspace_mode(conn) == "knowledge"


def _require_knowledge_mode(conn: Any) -> None:
    if not _knowledge_mode_enabled(conn):
        raise HTTPException(status_code=409, detail=KNOWLEDGE_MODE_REQUIRED_MESSAGE)


def _knowledge_data_summary(conn: Any) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM knowledge_chunks) AS chunks,
            (SELECT COUNT(*) FROM knowledge_embeddings WHERE status = 'ready') AS vectors,
            (SELECT COUNT(*) FROM knowledge_embeddings WHERE status = 'failed') AS failed_vectors,
            (SELECT COUNT(DISTINCT paper_id) FROM knowledge_chunks) AS covered_papers
        """
    ).fetchone()
    return {
        "chunks": int(row["chunks"] or 0),
        "vectors": int(row["vectors"] or 0),
        "failedVectors": int(row["failed_vectors"] or 0),
        "coveredPapers": int(row["covered_papers"] or 0),
    }


def _normalize_embedding_settings(value: Any) -> dict[str, Any]:
    source = value if isinstance(value, dict) else {}
    normalized = DEFAULT_EMBEDDING_SETTINGS.copy()
    provider = str(source.get("embeddingProvider") or normalized["embeddingProvider"]).strip()
    if provider not in {"openai_compatible", "ollama", "local", "disabled"}:
        provider = "openai_compatible"
    normalized["embeddingProvider"] = provider
    for key in (
        "embeddingBaseUrl",
        "embeddingApiKey",
        "embeddingModel",
        "embeddingPath",
        "embeddingQueryInstruction",
        "rerankerBaseUrl",
        "rerankerApiKey",
        "rerankerModel",
        "rerankerPath",
    ):
        normalized[key] = str(source.get(key) or normalized[key]).strip()
    if not normalized["rerankerPath"]:
        normalized["rerankerPath"] = "/rerank"
    normalized["embeddingDimension"] = _bounded_int(source.get("embeddingDimension"), 1, 100_000, int(normalized["embeddingDimension"]))
    normalized["embeddingBatchSize"] = _bounded_int(source.get("embeddingBatchSize"), 1, 256, int(normalized["embeddingBatchSize"]))
    normalized["rerankerEnabled"] = bool(source.get("rerankerEnabled", normalized["rerankerEnabled"]))
    normalized["rerankerTopN"] = _bounded_int(source.get("rerankerTopN"), 1, 50, int(normalized["rerankerTopN"]))
    auto_index = str(source.get("embeddingAutoIndex") or normalized["embeddingAutoIndex"]).strip()
    if auto_index not in {"off", "local_only", "always"}:
        auto_index = "local_only"
    normalized["embeddingAutoIndex"] = auto_index
    return normalized


def _reranker_configuration_error(settings: dict[str, Any], *, ignore_enabled: bool = False) -> str | None:
    if not ignore_enabled and not settings.get("rerankerEnabled"):
        return "Reranker 精排尚未启用。"
    if not settings.get("rerankerBaseUrl"):
        return "请先填写 Reranker Base URL（例如 http://172.31.170.194:8084/v1）。"
    if not settings.get("rerankerModel"):
        return "请先填写 Reranker 模型名称（例如 Qwen3-Reranker-0.6B）。"
    return None


def _resolve_reranker_api_key(settings: dict[str, Any]) -> str:
    explicit = str(settings.get("rerankerApiKey") or "").strip()
    if explicit:
        return explicit
    emb_key = str(settings.get("embeddingApiKey") or "").strip()
    if not emb_key:
        return ""
    try:
        r_host = (urlparse(str(settings.get("rerankerBaseUrl") or "")).hostname or "").casefold()
        e_host = (urlparse(str(settings.get("embeddingBaseUrl") or "")).hostname or "").casefold()
    except ValueError:
        return ""
    if r_host and r_host == e_host:
        return emb_key
    return ""


def _embedding_configuration_error(settings: dict[str, Any]) -> str | None:
    provider = settings.get("embeddingProvider")
    if provider == "disabled":
        return "Embedding 已在设置中停用。"
    if not settings.get("embeddingModel"):
        return "请先填写 Embedding 模型名称。"
    if provider == "openai_compatible" and not settings.get("embeddingBaseUrl") and not settings.get("embeddingApiKey"):
        return "OpenAI-compatible Embedding 尚未配置：请填写 Base URL 或 API Key；如果只想离线使用，请把接口切换为“本地服务”。"
    return None


def _require_embedding_configuration(settings: dict[str, Any]) -> None:
    message = _embedding_configuration_error(settings)
    if message:
        raise HTTPException(status_code=400, detail=message)


def _bounded_int(value: Any, minimum: int, maximum: int, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(minimum, min(number, maximum))


async def _generate_and_save_report(paper_id: int, kind: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    _validate_report_kind(kind)
    with connect() as conn:
        settings = load_settings_with_secrets(conn, "llm", DEFAULT_LLM_SETTINGS)
    try:
        content, provider, model = await chat(settings, messages)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    content = content.strip()
    now = now_iso()
    with connect() as conn:
        _snapshot_existing_report(
            conn,
            paper_id=paper_id,
            kind=kind,
            reason="ai_generate",
            next_content=content,
            next_provider=provider,
            next_model=model,
            next_status="draft",
            next_finalized_at=None,
        )
        conn.execute(
            """
            INSERT INTO reading_reports(paper_id, kind, content, provider, model, status, finalized_at, created_at, updated_at)
            VALUES(?, ?, ?, ?, ?, 'draft', NULL, ?, ?)
            ON CONFLICT(paper_id, kind) DO UPDATE SET
                content = excluded.content,
                provider = excluded.provider,
                model = excluded.model,
                status = 'draft',
                finalized_at = NULL,
                updated_at = excluded.updated_at
            """,
            (paper_id, kind, content, provider, model, now, now),
        )
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        _refresh_paper_knowledge_chunks_if_enabled(conn, paper_id)
    await _maybe_auto_embed_paper(paper_id)
    return get_paper(paper_id)


def _validate_report_kind(kind: str) -> None:
    if kind not in REPORT_KINDS:
        raise HTTPException(status_code=400, detail="Unsupported report kind")


def _snapshot_existing_report(
    conn: Any,
    *,
    paper_id: int,
    kind: str,
    reason: str,
    next_content: str,
    next_provider: str | None,
    next_model: str | None,
    next_status: str,
    next_finalized_at: str | None,
) -> None:
    current = conn.execute(
        "SELECT * FROM reading_reports WHERE paper_id = ? AND kind = ?",
        (paper_id, kind),
    ).fetchone()
    if not current:
        return
    if (
        current["content"] == next_content
        and current["provider"] == next_provider
        and current["model"] == next_model
        and current["status"] == next_status
        and current["finalized_at"] == next_finalized_at
    ):
        return
    conn.execute(
        """
        INSERT INTO reading_report_versions(
            report_id, paper_id, kind, content, provider, model, status, finalized_at, reason, created_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            current["id"],
            paper_id,
            kind,
            current["content"],
            current["provider"],
            current["model"],
            current["status"],
            current["finalized_at"],
            reason,
            now_iso(),
        ),
    )


def _paper_summary(conn: Any, row: Any) -> dict[str, Any]:
    data = row_to_dict(row)
    data["authors"] = json_load(data.pop("authors_json"), [])
    data["tags"] = _paper_tags(conn, data["id"])
    data["collections"] = _paper_collections(conn, data["id"])
    file_rows = conn.execute("SELECT path, source, parse_status FROM paper_files WHERE paper_id = ?", (data["id"],)).fetchall()
    available_file_count = sum(1 for file_row in file_rows if Path(file_row["path"]).exists())
    data["available_file_count"] = available_file_count
    data["remote_file_count"] = 0 if available_file_count > 0 else sum(1 for file_row in file_rows if _paper_file_is_remote(file_row))
    data["missing_file_count"] = sum(1 for file_row in file_rows if _paper_file_is_missing(file_row))
    return data


def _paper_detail(conn: Any, row: Any) -> dict[str, Any]:
    data = _paper_summary(conn, row)
    data["files"] = [row_to_dict(r) for r in conn.execute("SELECT * FROM paper_files WHERE paper_id = ?", (data["id"],)).fetchall()]
    data["annotations"] = [_annotation(r) for r in conn.execute("SELECT * FROM annotations WHERE paper_id = ? ORDER BY created_at DESC", (data["id"],)).fetchall()]
    data["sections"] = _list_paper_sections(conn, data["id"])
    data["reports"] = {
        r["kind"]: row_to_dict(r)
        for r in conn.execute("SELECT * FROM reading_reports WHERE paper_id = ?", (data["id"],)).fetchall()
    }
    return data


def _list_paper_sections(conn: Any, paper_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT ps.*, pf.original_name AS file_name
        FROM paper_sections ps
        LEFT JOIN paper_files pf ON pf.id = ps.file_id
        WHERE ps.paper_id = ?
        ORDER BY ps.section_order, ps.id
        """,
        (paper_id,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "paperId": row["paper_id"],
            "fileId": row["file_id"],
            "fileName": row["file_name"],
            "title": row["title"],
            "level": row["level"],
            "order": row["section_order"],
            "pageStart": row["page_start"],
            "pageEnd": row["page_end"],
            "text": row["text"],
            "source": row["source"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
        for row in rows
    ]


def _rebuild_paper_sections(conn: Any, paper_id: int, file_id: int | None = None) -> int:
    now = now_iso()
    if file_id is None:
        files = conn.execute(
            """
            SELECT id, path, page_count, parsed_text
            FROM paper_files
            WHERE paper_id = ? AND parsed_text IS NOT NULL AND TRIM(parsed_text) != ''
            ORDER BY id
            """,
            (paper_id,),
        ).fetchall()
        conn.execute("DELETE FROM paper_sections WHERE paper_id = ?", (paper_id,))
        next_order = 0
    else:
        files = conn.execute(
            """
            SELECT id, path, page_count, parsed_text
            FROM paper_files
            WHERE paper_id = ? AND id = ? AND parsed_text IS NOT NULL AND TRIM(parsed_text) != ''
            ORDER BY id
            """,
            (paper_id, file_id),
        ).fetchall()
        conn.execute("DELETE FROM paper_sections WHERE paper_id = ? AND file_id = ?", (paper_id, file_id))
        row = conn.execute(
            "SELECT COALESCE(MAX(section_order), 0) AS max_order FROM paper_sections WHERE paper_id = ?",
            (paper_id,),
        ).fetchone()
        next_order = int(row["max_order"] or 0)

    created = 0
    for file_row in files:
        pdf_path = Path(file_row["path"]) if file_row["path"] else None
        sections = extract_sections_enhanced(file_row["parsed_text"] or "", file_row["page_count"], pdf_path=pdf_path)
        for section in sections:
            created += 1
            next_order += 1
            conn.execute(
                """
                INSERT INTO paper_sections(
                    paper_id, file_id, title, level, section_order, page_start, page_end,
                    text, source, created_at, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paper_id,
                    file_row["id"],
                    section["title"],
                    section["level"],
                    next_order,
                    section.get("pageStart"),
                    section.get("pageEnd"),
                    section.get("text") or "",
                    section.get("source") or "heuristic",
                    now,
                    now,
                ),
            )
    conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
    return created


def _paper_tags(conn: Any, paper_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT t.name FROM paper_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.paper_id = ? ORDER BY t.name",
        (paper_id,),
    ).fetchall()
    return [row["name"] for row in rows]


def _paper_collections(conn: Any, paper_id: int) -> list[str]:
    rows = conn.execute(
        """
        SELECT c.name
        FROM paper_collections pc
        JOIN collections c ON c.id = pc.collection_id
        WHERE pc.paper_id = ?
        ORDER BY c.name
        """,
        (paper_id,),
    ).fetchall()
    return [row["name"] for row in rows]


def _normalize_research_topic_payload(payload: ResearchTopicPayload) -> dict[str, str]:
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="主题名称不能为空。")
    return {
        "name": name,
        "description": _clean_optional_string(payload.description) or "",
        "query": _clean_optional_string(payload.query) or "",
        "color": _normalize_topic_color(payload.color),
    }


def _normalize_topic_color(value: Any) -> str:
    color = str(value or "").strip() or "#287a68"
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise HTTPException(status_code=400, detail="主题颜色必须是 #RRGGBB 格式。")
    return color.lower()


def _require_research_topic(conn: Any, topic_id: int) -> None:
    if not conn.execute("SELECT id FROM research_topics WHERE id = ?", (topic_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Research topic not found.")


def _require_paper(conn: Any, paper_id: int) -> None:
    if not conn.execute("SELECT id FROM papers WHERE id = ?", (paper_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Paper not found.")


def _add_paper_to_research_topic(conn: Any, topic_id: int, paper_id: int, note: str | None = None) -> None:
    now = now_iso()
    normalized_note = _clean_optional_string(note) or ""
    conn.execute(
        """
        INSERT INTO research_topic_papers(topic_id, paper_id, note, added_at, updated_at)
        VALUES(?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, paper_id) DO UPDATE SET
            note = CASE WHEN excluded.note != '' THEN excluded.note ELSE research_topic_papers.note END,
            updated_at = excluded.updated_at
        """,
        (topic_id, paper_id, normalized_note, now, now),
    )
    conn.execute("UPDATE research_topics SET updated_at = ? WHERE id = ?", (now, topic_id))


def _research_topic_summary(conn: Any, row: Any) -> dict[str, Any]:
    data = row_to_dict(row)
    topic_id = int(data["id"])
    paper_count = int(data.pop("paper_count", 0) or 0)
    papers_with_files = int(data.pop("papers_with_files", 0) or 0)
    annotated_papers = int(data.pop("annotated_papers", 0) or 0)
    knowledge = _knowledge_chunk_status(conn, paper_ids=_research_topic_paper_ids(conn, topic_id, require=False))
    return {
        "id": topic_id,
        "name": data["name"],
        "description": data.get("description") or "",
        "query": data.get("query") or "",
        "color": data.get("color") or "#287a68",
        "summary": data.get("summary") or "",
        "summaryProvider": data.get("summary_provider"),
        "summaryModel": data.get("summary_model"),
        "summaryUpdatedAt": data.get("summary_updated_at"),
        "paperCount": paper_count,
        "papersWithFiles": papers_with_files,
        "annotatedPapers": annotated_papers,
        "knowledge": knowledge,
        "createdAt": data["created_at"],
        "updatedAt": data["updated_at"],
    }


def _research_topic_detail(conn: Any, row: Any) -> dict[str, Any]:
    summary = _research_topic_summary(
        conn,
        {
            **row_to_dict(row),
            "paper_count": conn.execute("SELECT COUNT(*) AS count FROM research_topic_papers WHERE topic_id = ?", (row["id"],)).fetchone()["count"],
            "papers_with_files": conn.execute(
                """
                SELECT COUNT(DISTINCT rtp.paper_id) AS count
                FROM research_topic_papers rtp
                JOIN paper_files pf ON pf.paper_id = rtp.paper_id
                WHERE rtp.topic_id = ?
                """,
                (row["id"],),
            ).fetchone()["count"],
            "annotated_papers": conn.execute(
                """
                SELECT COUNT(DISTINCT rtp.paper_id) AS count
                FROM research_topic_papers rtp
                JOIN annotations a ON a.paper_id = rtp.paper_id
                WHERE rtp.topic_id = ?
                """,
                (row["id"],),
            ).fetchone()["count"],
        },
    )
    summary["papers"] = _research_topic_papers(conn, int(row["id"]))
    return summary


def _research_topic_papers(conn: Any, topic_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT p.*,
               rtp.note AS topic_note,
               rtp.added_at AS topic_added_at,
               rtp.updated_at AS topic_updated_at,
               (SELECT COUNT(*) FROM annotations a WHERE a.paper_id = p.id) AS annotation_count,
               (SELECT COUNT(*) FROM paper_files pf WHERE pf.paper_id = p.id) AS file_count
        FROM research_topic_papers rtp
        JOIN papers p ON p.id = rtp.paper_id
        WHERE rtp.topic_id = ?
        ORDER BY rtp.updated_at DESC, p.updated_at DESC, p.id DESC
        """,
        (topic_id,),
    ).fetchall()
    papers = []
    for row in rows:
        paper = _paper_summary(conn, row)
        paper["topicNote"] = row["topic_note"]
        paper["topicAddedAt"] = row["topic_added_at"]
        paper["topicUpdatedAt"] = row["topic_updated_at"]
        papers.append(paper)
    return papers


def _research_topic_paper_ids(conn: Any, topic_id: int, require: bool = True) -> list[int]:
    if require:
        _require_research_topic(conn, topic_id)
    rows = conn.execute(
        "SELECT paper_id FROM research_topic_papers WHERE topic_id = ? ORDER BY updated_at DESC",
        (topic_id,),
    ).fetchall()
    return [int(row["paper_id"]) for row in rows]


def _empty_topic_knowledge_result(conn: Any, topic_id: int, query: str, limit: int) -> dict[str, Any]:
    _require_research_topic(conn, topic_id)
    safe_limit = max(1, min(int(limit or 20), 80))
    return {
        "topicId": topic_id,
        "query": query,
        "total": 0,
        "limit": safe_limit,
        "status": _knowledge_chunk_status(conn, paper_ids=[]),
        "embedding": _knowledge_embedding_status(conn, paper_ids=[]),
        "items": [],
    }


def _build_research_topic_summary_messages(conn: Any, topic: dict[str, Any]) -> list[dict[str, str]]:
    topic_id = int(topic["id"])
    papers = topic.get("papers") if isinstance(topic.get("papers"), list) else []
    default_query = str(topic.get("query") or topic.get("name") or "").strip()
    evidence: list[dict[str, Any]] = []
    if default_query:
        evidence = _search_knowledge_chunks(
            conn,
            query=default_query,
            paper_ids=[int(paper["id"]) for paper in papers if isinstance(paper, dict) and paper.get("id")],
            source_type="all",
            limit=10,
        ).get("items", [])
    paper_lines = []
    for index, paper in enumerate(papers[:30], start=1):
        if not isinstance(paper, dict):
            continue
        authors = ", ".join(author.get("name", "") for author in paper.get("authors", [])[:4] if isinstance(author, dict) and author.get("name"))
        note = paper.get("topicNote") or ""
        abstract = _truncate_text(str(paper.get("abstract") or ""), 600)
        paper_lines.append(
            "\n".join(
                [
                    f"{index}. {paper.get('title') or '未命名论文'}",
                    f"   - 作者/年份：{authors or '未知作者'} / {paper.get('year') or '未知年份'}",
                    f"   - Venue：{paper.get('venue') or '未知'}",
                    f"   - 主题备注：{note or '无'}",
                    f"   - 摘要：{abstract or '无摘要'}",
                ]
            )
        )
    evidence_lines = []
    for index, item in enumerate(evidence[:10], start=1):
        snippet = _truncate_text(str(item.get("snippet") or item.get("content") or ""), 420)
        page = f"，第 {item.get('pageNumber')} 页" if item.get("pageNumber") else ""
        evidence_lines.append(
            f"{index}. {item.get('paperTitle') or '未知论文'} / {knowledge_chunk_type_label(str(item.get('sourceType') or ''))}{page}：{snippet}"
        )
    content = "\n\n".join(
        [
            f"主题名称：{topic.get('name')}",
            f"主题说明：{topic.get('description') or '无'}",
            f"默认检索词：{default_query or '无'}",
            f"论文数量：{len(papers)}",
            "",
            "## 主题论文",
            "\n\n".join(paper_lines) or "暂无论文。",
            "",
            "## 主题证据片段",
            "\n".join(evidence_lines) or "暂无知识块证据。可先解析 PDF、重建知识块或补充主题检索词。",
        ]
    )
    system = (
        "你是研究主题整理助手。请只根据给定主题材料输出中文 Markdown 摘要。"
        "材料不足时明确写“材料不足”或“待补充”，不要编造论文结论。"
    )
    user = (
        "请为下面个人研究主题生成一份可继续维护的 Markdown 摘要，严格包含这些二级标题：\n"
        "## 主题概览\n"
        "## 核心问题\n"
        "## 代表论文\n"
        "## 方法线索\n"
        "## 已有证据\n"
        "## 待补充问题\n"
        "## 下一步阅读计划\n\n"
        f"{_truncate_text(content, 18000)}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _facet_rows(conn: Any, sql: str) -> list[dict[str, Any]]:
    return [{"value": row["value"], "count": row["count"]} for row in conn.execute(sql).fetchall()]


def _apply_enriched_metadata(paper_id: int, current: dict[str, Any], metadata: dict[str, Any], force: bool) -> list[str]:
    column_map = {
        "title": "title",
        "authors": "authors_json",
        "year": "year",
        "doi": "doi",
        "arxiv_id": "arxiv_id",
        "venue": "venue",
        "abstract": "abstract",
    }
    assignments: list[str] = []
    params: list[Any] = []
    applied: list[str] = []
    for field, column in column_map.items():
        value = metadata.get(field)
        if value in (None, "", []):
            continue
        current_value = current.get(field)
        if field == "authors":
            current_value = current.get("authors") or []
            value = _normalize_authors(value)
        if not force and current_value not in (None, "", []):
            continue
        assignments.append(f"{column} = ?")
        params.append(json_dump(value) if field == "authors" else value)
        applied.append(field)
    if not assignments:
        return []
    params.extend([now_iso(), paper_id])
    with connect() as conn:
        conn.execute(
            f"UPDATE papers SET {', '.join(assignments)}, updated_at = ? WHERE id = ?",
            params,
        )
    return applied


def _find_existing_by_identifier(conn: Any, doi: str | None, arxiv_id: str | None) -> Any | None:
    if doi:
        row = conn.execute("SELECT * FROM papers WHERE lower(doi) = lower(?)", (doi,)).fetchone()
        if row:
            return row
    if arxiv_id:
        row = conn.execute("SELECT * FROM papers WHERE arxiv_id = ?", (arxiv_id,)).fetchone()
        if row:
            return row
    return None


def _metadata_diff(current: dict[str, Any], candidate: dict[str, Any]) -> list[dict[str, Any]]:
    fields = ["title", "authors", "year", "doi", "arxiv_id", "venue", "abstract"]
    diff: list[dict[str, Any]] = []
    for field in fields:
        candidate_value = candidate.get(field)
        if candidate_value in (None, "", []):
            continue
        current_value = current.get(field)
        diff.append(
            {
                "field": field,
                "current": current_value,
                "candidate": candidate_value,
                "wouldApply": current_value in (None, "", []),
                "changed": _metadata_value_text(current_value) != _metadata_value_text(candidate_value),
            }
        )
    return diff


def _metadata_value_text(value: Any) -> str:
    if isinstance(value, list):
        return "|".join(_metadata_value_text(item) for item in value)
    if isinstance(value, dict):
        return "|".join(f"{key}:{_metadata_value_text(value[key])}" for key in sorted(value))
    return str(value or "").strip()


def _discovery_candidate_to_metadata(candidate: dict[str, Any]) -> dict[str, Any]:
    title = _clean_optional_string(candidate.get("title"))
    authors = _normalize_authors(candidate.get("authors") if isinstance(candidate.get("authors"), list) else [])
    source = _clean_optional_string(candidate.get("source")) or "discovery"
    metadata = {
        "source": source,
        "externalId": _clean_optional_string(candidate.get("externalId")),
        "matchedBy": "discovery",
        "confidence": candidate.get("confidence"),
        "title": title,
        "authors": authors,
        "year": _clean_optional_string(candidate.get("year")),
        "doi": _clean_optional_string(candidate.get("doi")),
        "arxiv_id": _clean_optional_string(candidate.get("arxiv_id") or candidate.get("arxivId")),
        "venue": _clean_optional_string(candidate.get("venue")),
        "comment": _clean_optional_string(candidate.get("comment")),
        "abstract": _clean_optional_string(candidate.get("abstract")),
        "url": _clean_optional_string(candidate.get("url")),
        "pdfUrl": _clean_optional_string(candidate.get("pdfUrl")),
        "citationCount": candidate.get("citationCount"),
        "isOpenAccess": bool(candidate.get("isOpenAccess")),
    }
    return metadata


DISCOVERY_PROFILE_SOURCES = {"auto", "arxiv", "openalex", "semantic_scholar", "crossref"}
DISCOVERY_PROFILE_SORTS = {"submitted-desc", "relevance", "year-desc", "citations-desc"}
DISCOVERY_CANDIDATE_STATUSES = {"new", "saved", "ignored", "imported"}


def _empty_discovery_profile_counts() -> dict[str, int]:
    return {"total": 0, "new": 0, "saved": 0, "ignored": 0, "imported": 0}


def _discovery_profile_counts_map(
    conn: Any,
    profile_ids: list[int] | None = None,
) -> dict[int, dict[str, int]]:
    result: dict[int, dict[str, int]] = {}
    if profile_ids is not None:
        if not profile_ids:
            return result
        placeholders = ", ".join("?" for _ in profile_ids)
        rows = conn.execute(
            f"""
            SELECT profile_id, status, COUNT(*) AS cnt
            FROM discovery_candidates
            WHERE profile_id IN ({placeholders})
            GROUP BY profile_id, status
            """,
            tuple(profile_ids),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT profile_id, status, COUNT(*) AS cnt
            FROM discovery_candidates
            GROUP BY profile_id, status
            """
        ).fetchall()
    for row in rows:
        pid = int(row["profile_id"])
        bucket = result.setdefault(pid, _empty_discovery_profile_counts())
        status = str(row["status"] or "new")
        count = int(row["cnt"] or 0)
        if status in bucket and status != "total":
            bucket[status] += count
        bucket["total"] += count
    return result


def _normalize_discovery_profile_payload(payload: DiscoveryProfilePayload) -> dict[str, Any]:
    source = payload.source if payload.source in DISCOVERY_PROFILE_SOURCES else "arxiv"
    sort = payload.sort if payload.sort in DISCOVERY_PROFILE_SORTS else "submitted-desc"
    arxiv_category = _clean_optional_string(payload.arxivCategory)
    if source not in {"auto", "arxiv"}:
        arxiv_category = None
    query = _clean_optional_string(payload.query) or ""
    name = _clean_optional_string(payload.name) or ""
    if not name:
        name = query or (f"arXiv {arxiv_category}" if arxiv_category else "")
    if not name:
        raise HTTPException(status_code=400, detail="研究方向名称不能为空。")
    if not query and not arxiv_category:
        query = name
    if len(query) < 2 and not arxiv_category:
        raise HTTPException(status_code=400, detail="请输入至少 2 个字符的检索关键词，或在 arXiv 来源下选择分类。")
    if payload.yearFrom is not None and payload.yearTo is not None and payload.yearFrom > payload.yearTo:
        raise HTTPException(status_code=400, detail="起始年份不能大于结束年份。")
    return {
        "name": name,
        "query": query,
        "source": source,
        "arxivCategory": arxiv_category,
        "yearFrom": payload.yearFrom,
        "yearTo": payload.yearTo,
        "onlyOpenAccess": bool(payload.onlyOpenAccess),
        "onlyWithPdf": bool(payload.onlyWithPdf),
        "sort": sort,
    }


def _discovery_profile_to_api(row: Any, counts: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "query": row["query"] or "",
        "source": row["source"] or "arxiv",
        "arxivCategory": row["arxiv_category"],
        "yearFrom": row["year_from"],
        "yearTo": row["year_to"],
        "onlyOpenAccess": bool(row["only_open_access"]),
        "onlyWithPdf": bool(row["only_with_pdf"]),
        "sort": row["sort"] or "submitted-desc",
        "lastRefreshedAt": row["last_refreshed_at"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "counts": counts or _empty_discovery_profile_counts(),
    }


def _normalize_discovery_candidate_status(value: str | None) -> str:
    status = _clean_optional_string(value) or "new"
    if status not in DISCOVERY_CANDIDATE_STATUSES:
        raise HTTPException(status_code=400, detail="候选状态不正确。")
    return status


def _discovery_candidate_key(candidate: dict[str, Any]) -> str:
    metadata = _discovery_candidate_to_metadata(candidate)
    doi = _clean_optional_string(metadata.get("doi"))
    if doi:
        return f"doi:{doi.casefold()}"
    arxiv_id = _clean_optional_string(metadata.get("arxiv_id"))
    if arxiv_id:
        return f"arxiv:{arxiv_id.casefold()}"
    source = _clean_optional_string(metadata.get("source")) or "discovery"
    external_id = _clean_optional_string(metadata.get("externalId"))
    if external_id:
        return f"{source}:{external_id.casefold()}"
    title = _clean_optional_string(metadata.get("title")) or "untitled"
    return f"title:{re.sub(r'[^a-z0-9]+', '-', title.casefold()).strip('-')}"


def _upsert_discovery_candidate(conn: Any, profile_id: int, candidate: dict[str, Any], seen_at: str) -> str:
    metadata = _discovery_candidate_to_metadata(candidate)
    title = _clean_optional_string(metadata.get("title"))
    if not title:
        return "seen"
    candidate_key = _discovery_candidate_key(candidate)
    existing = conn.execute(
        "SELECT * FROM discovery_candidates WHERE profile_id = ? AND candidate_key = ?",
        (profile_id, candidate_key),
    ).fetchone()
    existing_paper = _find_existing_by_identifier(conn, _clean_optional_string(metadata.get("doi")), _clean_optional_string(metadata.get("arxiv_id")))
    status = "imported" if existing_paper else "new"
    paper_id = int(existing_paper["id"]) if existing_paper else None
    values = {
        "source": _clean_optional_string(metadata.get("source")) or "discovery",
        "external_id": _clean_optional_string(metadata.get("externalId")),
        "title": title,
        "authors_json": json_dump(_normalize_authors(metadata.get("authors") or [])),
        "year": _clean_optional_string(metadata.get("year")),
        "doi": _clean_optional_string(metadata.get("doi")),
        "arxiv_id": _clean_optional_string(metadata.get("arxiv_id")),
        "venue": _clean_optional_string(metadata.get("venue")),
        "comment": _clean_optional_string(metadata.get("comment")),
        "abstract": _clean_optional_string(metadata.get("abstract")),
        "url": _clean_optional_string(metadata.get("url")),
        "pdf_url": _clean_optional_string(metadata.get("pdfUrl")),
        "citation_count": metadata.get("citationCount") if isinstance(metadata.get("citationCount"), int) else None,
        "is_open_access": int(bool(metadata.get("isOpenAccess"))),
        "submitted_at": _clean_optional_string(candidate.get("submittedAt")),
        "candidate_updated_at": _clean_optional_string(candidate.get("updatedAt")),
        "categories_json": json_dump(candidate.get("categories") if isinstance(candidate.get("categories"), list) else []),
    }
    if existing:
        next_status = existing["status"]
        next_paper_id = existing["paper_id"]
        pdf_changed = (existing["pdf_url"] or "") != (values["pdf_url"] or "")
        if paper_id and next_status not in {"saved", "ignored"}:
            next_status = "imported"
            next_paper_id = paper_id
        conn.execute(
            """
            UPDATE discovery_candidates
            SET source = ?, external_id = ?, title = ?, authors_json = ?, year = ?, doi = ?,
                arxiv_id = ?, venue = ?, comment = ?, abstract = ?, url = ?, pdf_url = ?, citation_count = ?,
                is_open_access = ?, submitted_at = ?, candidate_updated_at = ?, categories_json = ?,
                pdf_status = ?, pdf_checked_at = ?, pdf_error = ?, pdf_http_status = ?,
                pdf_content_type = ?, pdf_content_length = ?,
                paper_id = ?, status = ?, last_seen_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                values["source"],
                values["external_id"],
                values["title"],
                values["authors_json"],
                values["year"],
                values["doi"],
                values["arxiv_id"],
                values["venue"],
                values["comment"],
                values["abstract"],
                values["url"],
                values["pdf_url"],
                values["citation_count"],
                values["is_open_access"],
                values["submitted_at"],
                values["candidate_updated_at"],
                values["categories_json"],
                None if pdf_changed else existing["pdf_status"],
                None if pdf_changed else existing["pdf_checked_at"],
                None if pdf_changed else existing["pdf_error"],
                None if pdf_changed else existing["pdf_http_status"],
                None if pdf_changed else existing["pdf_content_type"],
                None if pdf_changed else existing["pdf_content_length"],
                next_paper_id,
                next_status,
                seen_at,
                seen_at,
                existing["id"],
            ),
        )
        return "updated"
    conn.execute(
        """
        INSERT INTO discovery_candidates(
            profile_id, candidate_key, source, external_id, title, authors_json, year, doi,
            arxiv_id, venue, comment, abstract, url, pdf_url, citation_count, is_open_access,
            submitted_at, candidate_updated_at, categories_json, status, paper_id,
            first_seen_at, last_seen_at, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            profile_id,
            candidate_key,
            values["source"],
            values["external_id"],
            values["title"],
            values["authors_json"],
            values["year"],
            values["doi"],
            values["arxiv_id"],
            values["venue"],
            values["comment"],
            values["abstract"],
            values["url"],
            values["pdf_url"],
            values["citation_count"],
            values["is_open_access"],
            values["submitted_at"],
            values["candidate_updated_at"],
            values["categories_json"],
            status,
            paper_id,
            seen_at,
            seen_at,
            seen_at,
            seen_at,
        ),
    )
    return "new"


def _discovery_candidate_row_to_api(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "profileId": row["profile_id"],
        "candidateKey": row["candidate_key"],
        "source": row["source"],
        "externalId": row["external_id"],
        "title": row["title"],
        "authors": json_load(row["authors_json"], []),
        "year": row["year"],
        "doi": row["doi"],
        "arxiv_id": row["arxiv_id"],
        "venue": row["venue"],
        "comment": row["comment"],
        "abstract": row["abstract"],
        "url": row["url"],
        "pdfUrl": row["pdf_url"],
        "pdfCheck": _discovery_pdf_check_from_row(row),
        "citationCount": row["citation_count"],
        "isOpenAccess": bool(row["is_open_access"]),
        "submittedAt": row["submitted_at"],
        "updatedAt": row["candidate_updated_at"],
        "categories": json_load(row["categories_json"], []),
        "status": row["status"],
        "note": row["note"] or "",
        "paperId": row["paper_id"],
        "firstSeenAt": row["first_seen_at"],
        "lastSeenAt": row["last_seen_at"],
        "createdAt": row["created_at"],
        "recordUpdatedAt": row["updated_at"],
    }


def _list_discovery_candidates(
    conn: Any,
    profile_id: int | None,
    status: str | None,
    query: str | None,
    hide_ignored: bool,
    only_open_access: bool,
    only_with_pdf: bool,
    sort: str,
    limit: int,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    values: list[Any] = []
    if profile_id:
        clauses.append("profile_id = ?")
        values.append(profile_id)
    if status:
        clauses.append("status = ?")
        values.append(_normalize_discovery_candidate_status(status))
    if hide_ignored:
        clauses.append("status != 'ignored'")
    if only_open_access:
        clauses.append("is_open_access = 1")
    if only_with_pdf:
        clauses.append("pdf_url IS NOT NULL AND TRIM(pdf_url) != ''")
    keyword = _clean_optional_string(query)
    if keyword:
        like = f"%{keyword}%"
        clauses.append("(title LIKE ? OR abstract LIKE ? OR venue LIKE ? OR doi LIKE ? OR arxiv_id LIKE ?)")
        values.extend([like, like, like, like, like])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order = "last_seen_at DESC, id DESC"
    if sort == "year-desc":
        order = "CAST(year AS INTEGER) DESC, last_seen_at DESC, id DESC"
    elif sort == "citations-desc":
        order = "citation_count DESC, last_seen_at DESC, id DESC"
    elif sort == "relevance":
        order = "updated_at DESC, last_seen_at DESC, id DESC"
    safe_limit = max(1, min(int(limit or 50), 200))
    rows = conn.execute(
        f"""
        SELECT *
        FROM discovery_candidates
        {where}
        ORDER BY {order}
        LIMIT ?
        """,
        [*values, safe_limit],
    ).fetchall()
    return [_discovery_candidate_row_to_api(row) for row in rows]


def _discovery_pdf_check_from_row(row: Any) -> dict[str, Any] | None:
    status = row["pdf_status"] if "pdf_status" in row.keys() else None
    checked_at = row["pdf_checked_at"] if "pdf_checked_at" in row.keys() else None
    if not status and not checked_at:
        return None
    http_status = row["pdf_http_status"] if "pdf_http_status" in row.keys() else None
    content_length = row["pdf_content_length"] if "pdf_content_length" in row.keys() else None
    return {
        "status": status or "unknown",
        "ok": status == "available",
        "url": row["pdf_url"],
        "httpStatus": http_status,
        "contentType": row["pdf_content_type"] if "pdf_content_type" in row.keys() else None,
        "contentLength": content_length,
        "message": row["pdf_error"] or _discovery_pdf_status_message(status or "unknown", http_status, None),
        "checkedAt": checked_at,
    }


def _store_discovery_pdf_check(conn: Any, candidate_id: int, result: dict[str, Any]) -> None:
    conn.execute(
        """
        UPDATE discovery_candidates
        SET pdf_status = ?, pdf_checked_at = ?, pdf_error = ?, pdf_http_status = ?,
            pdf_content_type = ?, pdf_content_length = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            result.get("status"),
            result.get("checkedAt") or now_iso(),
            result.get("message"),
            result.get("httpStatus"),
            result.get("contentType"),
            result.get("contentLength"),
            now_iso(),
            candidate_id,
        ),
    )


def _check_discovery_pdf_availability(candidate: dict[str, Any]) -> dict[str, Any]:
    metadata = _discovery_candidate_to_metadata(candidate)
    pdf_url = _clean_optional_string(metadata.get("pdfUrl"))
    checked_at = now_iso()
    if not pdf_url:
        return _discovery_pdf_check_result("missing", pdf_url, None, None, None, checked_at)
    try:
        with httpx.Client(timeout=12, follow_redirects=True, headers={"User-Agent": "PaperReadAgent/0.1 (mailto:local@example.invalid)"}, trust_env=False) as client:
            response = client.head(pdf_url)
            if response.status_code in {405, 501} or response.status_code >= 500 or _is_uninformative_pdf_probe(response):
                response = client.get(pdf_url, headers={"Range": "bytes=0-0"})
        return _discovery_pdf_check_from_response(pdf_url, response, checked_at)
    except httpx.TimeoutException:
        return _discovery_pdf_check_result("timeout", pdf_url, None, None, None, checked_at)
    except httpx.RequestError as exc:
        return _discovery_pdf_check_result("error", pdf_url, None, None, None, checked_at, message=f"PDF 检查失败：{exc}")
    except Exception as exc:
        return _discovery_pdf_check_result("error", pdf_url, None, None, None, checked_at, message=f"PDF 检查失败：{exc}")


def _is_uninformative_pdf_probe(response: httpx.Response) -> bool:
    content_type = (response.headers.get("content-type") or "").lower()
    content_length = response.headers.get("content-length")
    return response.status_code == 200 and not content_type and not content_length


def _discovery_pdf_check_from_response(pdf_url: str, response: httpx.Response, checked_at: str) -> dict[str, Any]:
    status_code = int(response.status_code)
    content_type = response.headers.get("content-type")
    content_length = _safe_int(response.headers.get("content-length"))
    if status_code in {401, 403}:
        status = "unauthorized"
    elif status_code == 404:
        status = "not_found"
    elif status_code >= 400:
        status = "error"
    else:
        lowered = (content_type or "").lower()
        if "pdf" in lowered or pdf_url.lower().split("?", 1)[0].endswith(".pdf"):
            status = "available"
        elif "html" in lowered or "text/" in lowered or "json" in lowered:
            status = "non_pdf"
        else:
            status = "unknown"
    return _discovery_pdf_check_result(status, pdf_url, status_code, content_type, content_length, checked_at)


def _safe_int(value: Any) -> int | None:
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError):
        return None


def _discovery_pdf_check_result(
    status: str,
    pdf_url: str | None,
    http_status: int | None,
    content_type: str | None,
    content_length: int | None,
    checked_at: str,
    message: str | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "ok": status == "available",
        "url": pdf_url,
        "httpStatus": http_status,
        "contentType": content_type,
        "contentLength": content_length,
        "message": message or _discovery_pdf_status_message(status, http_status, content_type),
        "checkedAt": checked_at,
    }


def _discovery_pdf_status_message(status: str, http_status: int | None, content_type: str | None) -> str:
    if status == "available":
        return "PDF 链接可访问。"
    if status == "missing":
        return "候选没有提供 PDF 链接。"
    if status == "unauthorized":
        return f"PDF 需要权限或被拒绝访问{f'（HTTP {http_status}）' if http_status else ''}。"
    if status == "not_found":
        return "PDF 链接返回 404，可能已经失效。"
    if status == "timeout":
        return "PDF 检查超时。"
    if status == "non_pdf":
        return f"链接返回内容不像 PDF{f'（{content_type}）' if content_type else ''}。"
    if status == "unknown":
        return "PDF 链接响应不完整，需要导入时再次确认。"
    return f"PDF 检查失败{f'（HTTP {http_status}）' if http_status else ''}。"


def _mark_discovery_candidate_imported(conn: Any, candidate_id: int, paper_id: int) -> None:
    now = now_iso()
    conn.execute(
        """
        UPDATE discovery_candidates
        SET status = 'imported', paper_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (paper_id, now, candidate_id),
    )


def _attach_discovery_existing_state(conn: Any, candidate: dict[str, Any]) -> dict[str, Any]:
    metadata = _discovery_candidate_to_metadata(candidate)
    existing = _find_existing_by_identifier(conn, _clean_optional_string(metadata.get("doi")), _clean_optional_string(metadata.get("arxiv_id")))
    if not existing:
        title = _clean_optional_string(metadata.get("title"))
        if title:
            existing = conn.execute("SELECT * FROM papers WHERE lower(title) = lower(?)", (title,)).fetchone()
    if not existing:
        return candidate
    enriched = dict(candidate)
    enriched["existingPaperId"] = existing["id"]
    enriched["existingPaperTitle"] = existing["title"]
    return enriched


def _download_discovery_pdf(paper_id: int, metadata: dict[str, Any], parse_immediately: bool = True) -> dict[str, Any] | None:
    pdf_url = _clean_optional_string(metadata.get("pdfUrl"))
    if not pdf_url:
        return None
    now = now_iso()
    filename_seed = metadata.get("arxiv_id") or metadata.get("doi") or metadata.get("externalId") or metadata.get("title") or f"paper-{paper_id}"
    filename = _safe_pdf_filename(filename_seed)
    dest = get_data_dir() / "pdfs" / f"discovery-{paper_id}-{now.replace(':', '-').replace('.', '-')}-{filename}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.Client(timeout=45, follow_redirects=True, headers={"User-Agent": "PaperReadAgent/0.1 (mailto:local@example.invalid)"}, trust_env=False) as client:
            response = client.get(pdf_url)
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"PDF 下载失败：HTTP {response.status_code}")
        content_type = response.headers.get("content-type") or "application/pdf"
        if "pdf" not in content_type.lower() and not pdf_url.lower().endswith(".pdf"):
            raise HTTPException(status_code=502, detail=f"PDF 下载失败：返回内容不是 PDF（{content_type}）")
        dest.write_bytes(response.content)
        pdf_hash = file_hash(dest)
        if parse_immediately:
            page_count, parsed_text = inspect_pdf(dest)
        else:
            page_count, parsed_text = None, ""
    except HTTPException:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise
    except Exception as exc:
        if dest.exists():
            dest.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"PDF 下载失败：{exc}") from exc

    with connect() as conn:
        existing = conn.execute(
            "SELECT id, original_name FROM paper_files WHERE paper_id = ? AND file_hash = ?",
            (paper_id, pdf_hash),
        ).fetchone()
        if existing:
            dest.unlink(missing_ok=True)
            return {"id": existing["id"], "originalName": existing["original_name"], "status": "existing"}
        cursor = conn.execute(
            """
            INSERT INTO paper_files(
                paper_id, path, original_name, mime_type, file_hash, page_count,
                source, parse_status, parsed_text, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, 'discovery', ?, ?, ?, ?)
            """,
            (
                paper_id,
                str(dest),
                filename,
                "application/pdf",
                pdf_hash,
                page_count,
                "parsed" if parsed_text else "pending",
                parsed_text,
                now,
                now,
            ),
        )
        conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
        file_id = int(cursor.lastrowid)
        sections_created = _rebuild_paper_sections(conn, paper_id, file_id=file_id) if parsed_text else 0
    return {
        "id": file_id,
        "originalName": filename,
        "status": "downloaded",
        "pageCount": page_count,
        "sectionsCreated": sections_created,
    }


def _parse_downloaded_paper_file(paper_id: int, file_id: int, build_knowledge: bool = False) -> None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT path FROM paper_files WHERE id = ? AND paper_id = ?", (file_id, paper_id)).fetchone()
    if not row:
        return
    path = Path(row["path"])
    try:
        sanitized = sanitize_pdf_file(path)
        new_hash = file_hash(path) if sanitized else None
        page_count, parsed_text = inspect_pdf(path)
        now = now_iso()
        with connect() as conn:
            if new_hash:
                conn.execute(
                    """
                    UPDATE paper_files
                    SET file_hash = ?, page_count = ?, parse_status = ?, parsed_text = ?, updated_at = ?
                    WHERE id = ? AND paper_id = ?
                    """,
                    (new_hash, page_count, "parsed" if parsed_text else "pending", parsed_text, now, file_id, paper_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE paper_files
                    SET page_count = ?, parse_status = ?, parsed_text = ?, updated_at = ?
                    WHERE id = ? AND paper_id = ?
                    """,
                    (page_count, "parsed" if parsed_text else "pending", parsed_text, now, file_id, paper_id),
                )
            conn.execute("UPDATE papers SET updated_at = ? WHERE id = ?", (now, paper_id))
            if parsed_text:
                sections_created = _rebuild_paper_sections(conn, paper_id, file_id=file_id)
                if build_knowledge:
                    _refresh_paper_knowledge_chunks_if_enabled(conn, paper_id, sections_created=sections_created)
        if parsed_text and build_knowledge:
            try:
                asyncio.run(_maybe_auto_embed_paper(paper_id))
            except RuntimeError:
                pass
    except Exception:
        with connect() as conn:
            conn.execute(
                "UPDATE paper_files SET parse_status = 'failed', updated_at = ? WHERE id = ? AND paper_id = ?",
                (now_iso(), file_id, paper_id),
            )


def _safe_pdf_filename(value: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "paper").strip()).strip("-._")
    if not text:
        text = "paper"
    if not text.lower().endswith(".pdf"):
        text = f"{text}.pdf"
    if len(text) > 120:
        text = f"{text[:116].rstrip('-._')}.pdf"
    return text


def _library_health_data(conn: Any) -> dict[str, Any]:
    paper_rows = conn.execute("SELECT id FROM papers").fetchall()
    all_paper_ids = {int(row["id"]) for row in paper_rows}
    file_rows = conn.execute("SELECT id, paper_id, path, source, parse_status FROM paper_files").fetchall()

    paper_ids_with_files: set[int] = set()
    paper_ids_with_available_files: set[int] = set()
    paper_ids_with_remote_file_rows: set[int] = set()
    paper_ids_with_missing_files: set[int] = set()
    available_files = 0
    remote_file_rows_by_paper: dict[int, int] = {}
    missing_files = 0
    for file_row in file_rows:
        paper_id = int(file_row["paper_id"])
        paper_ids_with_files.add(paper_id)
        if Path(file_row["path"]).exists():
            available_files += 1
            paper_ids_with_available_files.add(paper_id)
        elif _paper_file_is_remote(file_row):
            paper_ids_with_remote_file_rows.add(paper_id)
            remote_file_rows_by_paper[paper_id] = remote_file_rows_by_paper.get(paper_id, 0) + 1
        elif _paper_file_is_missing(file_row):
            missing_files += 1
            paper_ids_with_missing_files.add(paper_id)

    paper_ids_without_files = all_paper_ids - paper_ids_with_files
    paper_ids_with_remote_files = paper_ids_with_remote_file_rows - paper_ids_with_available_files
    remote_files = sum(remote_file_rows_by_paper.get(paper_id, 0) for paper_id in paper_ids_with_remote_files)
    counts = {
        "totalPapers": len(all_paper_ids),
        "totalFiles": len(file_rows),
        "availableFiles": available_files,
        "remoteFiles": remote_files,
        "missingFiles": missing_files,
        "papersWithFiles": len(paper_ids_with_files),
        "papersWithAvailableFiles": len(paper_ids_with_available_files),
        "papersWithRemoteFiles": len(paper_ids_with_remote_files),
        "papersWithMissingFiles": len(paper_ids_with_missing_files),
        "papersWithoutFiles": len(paper_ids_without_files),
    }
    samples = {
        "remoteFiles": _sample_papers_by_ids(conn, paper_ids_with_remote_files),
        "missingFiles": _sample_papers_by_ids(conn, paper_ids_with_missing_files),
        "withoutFiles": _sample_papers_by_ids(conn, paper_ids_without_files),
    }
    return {"counts": counts, "samples": samples}


def _sample_papers_by_ids(conn: Any, paper_ids: set[int], limit: int = 6) -> list[dict[str, Any]]:
    if not paper_ids:
        return []
    placeholders = ",".join("?" for _ in paper_ids)
    rows = conn.execute(
        f"""
        SELECT p.*,
               (SELECT COUNT(*) FROM annotations a WHERE a.paper_id = p.id) AS annotation_count,
               (SELECT COUNT(*) FROM paper_files pf WHERE pf.paper_id = p.id) AS file_count
        FROM papers p
        WHERE p.id IN ({placeholders})
        ORDER BY p.updated_at DESC, p.id DESC
        LIMIT ?
        """,
        (*sorted(paper_ids), limit),
    ).fetchall()
    return [_paper_summary(conn, row) for row in rows]


def _paper_has_available_file(conn: Any, paper_id: int) -> bool:
    rows = conn.execute("SELECT path FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchall()
    return any(Path(row["path"]).exists() for row in rows)


def _paper_has_remote_file(conn: Any, paper_id: int) -> bool:
    rows = conn.execute("SELECT path, source, parse_status FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchall()
    return not any(Path(row["path"]).exists() for row in rows) and any(_paper_file_is_remote(row) for row in rows)


def _paper_has_missing_file(conn: Any, paper_id: int) -> bool:
    rows = conn.execute("SELECT path, source, parse_status FROM paper_files WHERE paper_id = ?", (paper_id,)).fetchall()
    return any(_paper_file_is_missing(row) for row in rows)


def _paper_file_is_remote(row: Any) -> bool:
    path = str(row["path"] or "")
    parse_status = str(row["parse_status"] or "") if "parse_status" in row.keys() else ""
    source = str(row["source"] or "") if "source" in row.keys() else ""
    return parse_status == "remote" or source == "mendeley-api" and path.startswith("mendeley-api://")


def _paper_file_is_missing(row: Any) -> bool:
    source = str(row["source"] or "") if "source" in row.keys() else ""
    if _paper_file_is_remote(row) or source == "mendeley-api-download":
        return False
    return not Path(row["path"]).exists()


def _mendeley_remote_file_id(row: Any) -> str | None:
    path = str(row["path"] or "")
    match = re.match(r"^mendeley-api://files/([^/?#]+)", path)
    return match.group(1) if match else None


def _mendeley_download_http_error(status: int) -> str:
    if status == 401:
        return "Mendeley 授权已过期，请重新 OAuth 连接。"
    if status == 403:
        return "Mendeley 拒绝下载这个文件，请确认当前账号有文件访问权限。"
    if status == 404:
        return "Mendeley 云端文件不存在，可能已在 Mendeley 中删除。"
    return f"Mendeley PDF 下载失败：HTTP {status}"


def _store_uploaded_pdf(conn: Any, paper_id: int, file: UploadFile, now: str) -> int:
    suffix = Path(file.filename or "paper.pdf").suffix or ".pdf"
    if suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="只能关联 PDF 文件。")
    temp_name = f"upload-{now.replace(':', '-').replace('.', '-')}-{paper_id}{suffix}"
    dest = get_data_dir() / "pdfs" / temp_name
    with dest.open("wb") as handle:
        shutil.copyfileobj(file.file, handle)

    pages, parsed_text = inspect_pdf(dest)
    cursor = conn.execute(
        """
        INSERT INTO paper_files(
            paper_id, path, original_name, mime_type, file_hash, page_count,
            source, parse_status, parsed_text, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, 'local', ?, ?, ?, ?)
        """,
        (
            paper_id,
            str(dest),
            file.filename,
            file.content_type or "application/pdf",
            file_hash(dest),
            pages,
            "parsed" if parsed_text else "pending",
            parsed_text,
            now,
            now,
        ),
    )
    return int(cursor.lastrowid)


def _infer_pdf_import_title(file: UploadFile, fallback: str) -> str:
    raw_name = _clean_optional_string(file.filename)
    fallback_title = _normalize_paper_title(fallback) or "Untitled Paper"
    if not raw_name:
        return fallback_title

    try:
        import fitz  # type: ignore
    except Exception:
        return fallback_title

    temp_path = get_data_dir() / "pdfs" / f".title-probe-{now_iso().replace(':', '-').replace('.', '-')}-{fallback_title[:32] or 'paper'}.pdf"
    try:
        try:
            if hasattr(file.file, "seek"):
                file.file.seek(0)
        except Exception:
            pass
        with temp_path.open("wb") as handle:
            shutil.copyfileobj(file.file, handle)
        title = infer_pdf_title(temp_path)
        return _normalize_paper_title(title) or fallback_title
    except Exception:
        return fallback_title
    finally:
        temp_path.unlink(missing_ok=True)
        try:
            if hasattr(file.file, "seek"):
                file.file.seek(0)
        except Exception:
            pass


def _infer_title_from_paper_files(file_rows: list[Any]) -> dict[str, Any] | None:
    for row in file_rows:
        path = Path(row["path"] or "")
        title = infer_pdf_title(path, row["parsed_text"])
        normalized = _normalize_paper_title(title)
        if normalized:
            return {
                "title": normalized,
                "source": "pdf",
                "fileId": row["id"],
                "originalName": row["original_name"],
            }
    return None


def _normalize_paper_title(value: Any) -> str | None:
    text = _clean_optional_string(value)
    if not text:
        return None
    text = re.sub(r"\s+", " ", text).strip(" \t\r\n-–—•·*")
    text = re.sub(r"^(?:paper|untitled paper|pdf)\s*[-_: ]*\s*", "", text, flags=re.I)
    return text or None


def _annotation(row: Any) -> dict[str, Any]:
    data = row_to_dict(row)
    data["position"] = json_load(data.pop("position_json"), None)
    return data


def _annotation_update_values(paper_id: int, payload: AnnotationUpdatePayload) -> dict[str, Any]:
    fields = payload.model_fields_set
    updates: dict[str, Any] = {}
    if "fileId" in fields:
        if payload.fileId is not None:
            with connect() as conn:
                _validate_paper_file(conn, paper_id, payload.fileId)
        updates["file_id"] = payload.fileId
    if "text" in fields:
        text = (payload.text or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="Annotation text cannot be empty")
        updates["text"] = text
    if "translation" in fields:
        updates["translation"] = _clean_optional_string(payload.translation)
    if "note" in fields:
        updates["note"] = _clean_optional_string(payload.note)
    if "pageNumber" in fields:
        if payload.pageNumber is not None and payload.pageNumber < 1:
            raise HTTPException(status_code=400, detail="Page number must be greater than 0")
        updates["page_number"] = payload.pageNumber
    if "color" in fields:
        updates["color"] = _normalize_annotation_color(payload.color)
    if "position" in fields:
        updates["position_json"] = json_dump(payload.position) if payload.position else None
    return updates


def _validate_paper_file(conn: Any, paper_id: int, file_id: int) -> None:
    row = conn.execute(
        "SELECT id FROM paper_files WHERE id = ? AND paper_id = ?",
        (file_id, paper_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="File does not belong to this paper")


def _normalize_annotation_color(value: Any) -> str:
    color = str(value or "").strip()
    if not color:
        return "#facc15"
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise HTTPException(status_code=400, detail="Annotation color must be a #RRGGBB value")
    return color.lower()


def _normalize_authors(authors: list[Any]) -> list[dict[str, str]]:
    normalized = []
    for author in authors:
        if isinstance(author, str):
            name = author.strip()
            role = "author"
        elif isinstance(author, dict):
            name = str(author.get("name") or "").strip()
            role = str(author.get("role") or "author").strip() or "author"
        else:
            continue
        if name:
            normalized.append({"name": name, "role": role})
    return normalized


def _normalize_name_list(values: list[Any]) -> list[str]:
    normalized = []
    seen = set()
    for value in values:
        name = str(value or "").strip()
        key = name.casefold()
        if name and key not in seen:
            normalized.append(name)
            seen.add(key)
    return normalized


def _unique_int_ids(values: list[int] | None) -> list[int]:
    normalized: list[int] = []
    seen: set[int] = set()
    for value in values or []:
        try:
            paper_id = int(value)
        except (TypeError, ValueError):
            continue
        if paper_id <= 0 or paper_id in seen:
            continue
        normalized.append(paper_id)
        seen.add(paper_id)
    return normalized


def _merge_names(current: list[str], additions: list[str]) -> list[str]:
    return _normalize_name_list([*current, *additions])


def _clean_optional_string(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _truncate_text(value: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", value or "").strip()
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars].rstrip()}..."


def _get_report_templates() -> dict[str, str]:
    with connect() as conn:
        saved = get_setting(conn, "report_templates", {})
    return _merge_report_templates(saved)


def _merge_report_templates(saved: Any) -> dict[str, str]:
    merged = DEFAULT_REPORT_TEMPLATES.copy()
    if not isinstance(saved, dict):
        return merged
    for key, default in DEFAULT_REPORT_TEMPLATES.items():
        value = saved.get(key)
        if isinstance(value, str):
            value = value.strip()
        else:
            value = str(value).strip() if value is not None else ""
        merged[key] = value or default
    return merged


def _validate_report_templates(value: Any) -> dict[str, Any]:
    source = value if isinstance(value, dict) else {}
    templates = _merge_report_templates(source)
    checks: list[dict[str, str]] = []
    raw_values = {key: source.get(key) for key in DEFAULT_REPORT_TEMPLATES}

    _template_text_check(checks, "preReadSystem", "预读系统提示词", raw_values.get("preReadSystem"), templates["preReadSystem"], required_placeholder=None)
    _template_text_check(checks, "preReadTemplate", "预读卡片模板", raw_values.get("preReadTemplate"), templates["preReadTemplate"], required_placeholder="{paper_context}")
    _template_text_check(
        checks,
        "readingReportSystem",
        "阅读报告系统提示词",
        raw_values.get("readingReportSystem"),
        templates["readingReportSystem"],
        required_placeholder=None,
    )
    _template_text_check(
        checks,
        "readingReportTemplate",
        "阅读报告模板",
        raw_values.get("readingReportTemplate"),
        templates["readingReportTemplate"],
        required_placeholder="{paper_context}",
    )
    if "{annotation_evidence}" in templates["readingReportTemplate"]:
        checks.append(
            {
                "key": "readingReportTemplate.annotationEvidence",
                "target": "readingReportTemplate",
                "status": "ok",
                "title": "批注证据占位符已配置",
                "detail": "阅读报告模板会在指定位置插入用户批注、翻译和笔记。",
            }
        )
    else:
        checks.append(
            {
                "key": "readingReportTemplate.annotationEvidence",
                "target": "readingReportTemplate",
                "status": "warning",
                "title": "阅读报告模板缺少 {annotation_evidence}",
                "detail": "生成时系统会自动把批注证据追加到末尾；建议显式放置该占位符，让报告结构更稳定。",
            }
        )

    _unknown_placeholder_checks(checks, templates)
    danger = sum(1 for item in checks if item["status"] == "danger")
    warning = sum(1 for item in checks if item["status"] == "warning")
    ok = sum(1 for item in checks if item["status"] == "ok")
    return {
        "ok": danger == 0,
        "summary": {"ok": ok, "warning": warning, "danger": danger},
        "checks": checks,
    }


def _template_text_check(
    checks: list[dict[str, str]],
    key: str,
    label: str,
    raw_value: Any,
    text: str,
    required_placeholder: str | None,
) -> None:
    raw_text = raw_value.strip() if isinstance(raw_value, str) else ""
    if raw_value is not None and not raw_text:
        checks.append(
            {
                "key": f"{key}.blank",
                "target": key,
                "status": "warning",
                "title": f"{label}为空",
                "detail": "保存时会自动回退到系统默认模板。",
            }
        )
        return
    if not text.strip():
        checks.append(
            {
                "key": f"{key}.missing",
                "target": key,
                "status": "danger",
                "title": f"{label}缺失",
                "detail": "该字段不能为空，否则生成质量不可控。",
            }
        )
        return
    if len(text) > TEMPLATE_LENGTH_WARNING_CHARS:
        checks.append(
            {
                "key": f"{key}.length",
                "target": key,
                "status": "warning",
                "title": f"{label}较长",
                "detail": f"当前约 {len(text)} 字符；过长模板会挤占论文正文和批注证据的上下文空间。",
            }
        )
    else:
        checks.append(
            {
                "key": f"{key}.present",
                "target": key,
                "status": "ok",
                "title": f"{label}可用",
                "detail": f"当前约 {len(text)} 字符。",
            }
        )
    if required_placeholder:
        if required_placeholder in text:
            checks.append(
                {
                    "key": f"{key}.placeholder.{required_placeholder.strip('{}')}",
                    "target": key,
                    "status": "ok",
                    "title": f"{label}占位符已配置",
                    "detail": f"已包含 {required_placeholder}。",
                }
            )
        else:
            checks.append(
                {
                    "key": f"{key}.placeholder.{required_placeholder.strip('{}')}",
                    "target": key,
                    "status": "warning",
                    "title": f"{label}缺少 {required_placeholder}",
                    "detail": "生成时系统会自动追加必要上下文；建议显式放置占位符以控制材料插入位置。",
                }
            )


def _unknown_placeholder_checks(checks: list[dict[str, str]], templates: dict[str, str]) -> None:
    allowed = {"paper_context", "annotation_evidence"}
    for key, text in templates.items():
        unknown = sorted({match for match in re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", text) if match not in allowed})
        for name in unknown:
            checks.append(
                {
                    "key": f"{key}.unknownPlaceholder.{name}",
                    "target": key,
                    "status": "warning",
                    "title": f"未知占位符 {{{name}}}",
                    "detail": "系统不会替换该占位符；如果不是刻意保留，请改为 {paper_context} 或 {annotation_evidence}。",
                }
            )


def _build_pre_read_prompt(paper: dict[str, Any], template: str | None = None) -> str:
    return _render_report_template(
        template or DEFAULT_PRE_READ_TEMPLATE,
        paper,
        max_chars=18_000,
        include_annotations=False,
    )


def _build_reading_report_prompt(paper: dict[str, Any], template: str | None = None) -> str:
    return _render_report_template(
        template or DEFAULT_READING_REPORT_TEMPLATE,
        paper,
        max_chars=24_000,
        include_annotations=True,
    )


def _build_paper_question_messages(
    paper: dict[str, Any],
    question: str,
    semantic_evidence: list[dict[str, Any]] | None = None,
    semantic_warning: str | None = None,
) -> list[dict[str, str]]:
    context = _paper_context(paper, max_chars=18_000)
    annotations = _annotation_evidence_context(paper.get("annotations") or [], limit=40)
    semantic_context = _semantic_evidence_context(semantic_evidence or [], semantic_warning)
    user_prompt = (
        "请基于下面论文材料回答用户问题。回答要求：\n"
        "1. 优先依据论文元数据、摘要、正文摘录和用户批注，不要编造材料中没有的细节。\n"
        "2. 如果材料不足，请明确写“材料不足”，并说明还需要阅读哪些部分。\n"
        "3. 用中文回答，结构清晰，必要时使用 Markdown 列表。\n"
        "4. 涉及证据时尽量指出来自摘要、正文摘录、语义证据或批注；如果有页码，请保留页码。\n\n"
        f"## 用户问题\n{question}\n\n"
        f"{context}\n\n"
        f"{semantic_context}\n\n"
        f"{annotations}"
    )
    return [
        {"role": "system", "content": "你是论文精读问答助手，只能基于用户提供的论文材料和批注作答。"},
        {"role": "user", "content": user_prompt},
    ]


def _semantic_evidence_context(evidence: list[dict[str, Any]], warning: str | None = None) -> str:
    if not evidence and not warning:
        return "## 语义检索证据\n暂无。"
    lines = ["## 语义检索证据"]
    if warning:
        lines.append(f"> 语义证据未能加载：{warning}")
    for index, item in enumerate(evidence, start=1):
        source = knowledge_chunk_type_label(str(item.get("sourceType") or ""))
        score = item.get("semanticScore")
        score_text = f"；相似度：{round(float(score) * 100)}%" if isinstance(score, (int, float)) else ""
        page_text = f"；页码：{item.get('pageNumber')}" if item.get("pageNumber") else ""
        title = item.get("title") or item.get("paperTitle") or f"证据 {index}"
        snippet = item.get("snippet") or item.get("content") or ""
        lines.append(f"{index}. [{source}] {title}{page_text}{score_text}\n{snippet}")
    return "\n".join(lines)


def _build_knowledge_question_messages(
    question: str,
    evidence: list[dict[str, Any]],
    semantic_warning: str | None = None,
    material_status: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    evidence_context = _knowledge_question_evidence_context(evidence, semantic_warning)
    status = material_status or _knowledge_question_material_status(evidence, semantic_warning)
    material_note = (
        f"## 材料充分性\n"
        f"状态：{status['level']}；{status['message']}\n"
        f"覆盖论文：{status['paperCount']} 篇；来源类型：{', '.join(status['sourceTypes']) or '暂无'}\n\n"
    )
    user_prompt = (
        "请基于本地文献库召回的证据回答用户问题。回答要求：\n"
        "1. 只能依据下面的证据片段作答，不要编造证据之外的论文结论。\n"
        "2. 如果证据不足，请明确写“证据不足”，并说明还需要检索或阅读哪些内容。\n"
        "3. 回答末尾必须保留“引用来源”小节，列出用到的证据序号和论文标题。\n"
        "4. 用中文回答，结构清晰；跨多篇论文时请按主题归纳，并尽量点名论文标题。\n"
        "5. 重要结论后标注证据序号，例如 [证据 1]。\n\n"
        f"## 用户问题\n{question}\n\n"
        f"{material_note}"
        f"{evidence_context}"
    )
    return [
        {"role": "system", "content": "你是本地论文库知识问答助手，只能基于用户提供的检索证据作答。"},
        {"role": "user", "content": user_prompt},
    ]


def _knowledge_question_evidence_context(evidence: list[dict[str, Any]], warning: str | None = None) -> str:
    lines = ["## 本地知识库证据"]
    if warning:
        lines.append(f"> 语义检索提示：{warning}")
    if not evidence:
        lines.append("暂无可用证据。")
        return "\n".join(lines)
    for index, item in enumerate(evidence, start=1):
        source = knowledge_chunk_type_label(str(item.get("sourceType") or ""))
        paper_title = item.get("paperTitle") or f"文献 #{item.get('paperId')}"
        title = item.get("title") or f"片段 {item.get('id')}"
        page_text = f"；页码：{item.get('pageNumber')}" if item.get("pageNumber") else ""
        hybrid = item.get("hybridScore")
        semantic = item.get("semanticScore")
        keyword = item.get("keywordScore")
        scores = []
        if isinstance(hybrid, (int, float)):
            scores.append(f"混合：{round(float(hybrid) * 100)}%")
        if isinstance(semantic, (int, float)):
            scores.append(f"语义：{round(float(semantic) * 100)}%")
        if isinstance(keyword, (int, float)):
            scores.append(f"关键词：{int(keyword)}")
        score_text = f"；{'，'.join(scores)}" if scores else ""
        snippet = item.get("snippet") or item.get("content") or ""
        lines.append(f"### 证据 {index}\n论文：{paper_title}\n来源：{source} / {title}{page_text}{score_text}\n{snippet}")
    return "\n\n".join(lines)


def _knowledge_question_citations(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    citations: list[dict[str, Any]] = []
    for index, item in enumerate(evidence, start=1):
        chunk_id = item.get("id")
        paper_id = item.get("paperId")
        citations.append(
            {
                "index": index,
                "key": f"K{index}-P{paper_id or 'unknown'}-C{chunk_id or 'unknown'}",
                "chunkId": chunk_id,
                "paperId": paper_id,
                "paperTitle": item.get("paperTitle") or f"文献 #{item.get('paperId')}",
                "sourceType": item.get("sourceType"),
                "sourceLabel": knowledge_chunk_type_label(str(item.get("sourceType") or "")),
                "title": item.get("title"),
                "pageNumber": item.get("pageNumber"),
                "fileName": item.get("fileName"),
                "hybridScore": item.get("hybridScore"),
                "semanticScore": item.get("semanticScore"),
                "keywordScore": item.get("keywordScore"),
            }
        )
    return citations


def _knowledge_question_material_status(evidence: list[dict[str, Any]], semantic_warning: str | None = None) -> dict[str, Any]:
    paper_ids = {item.get("paperId") for item in evidence if item.get("paperId")}
    source_types = sorted({str(item.get("sourceType") or "") for item in evidence if item.get("sourceType")})
    if not evidence:
        return {
            "level": "insufficient",
            "message": "当前没有召回可用证据。回答应明确提示证据不足，并建议先导入/解析 PDF、重建知识块或调整检索问题。",
            "paperCount": 0,
            "sourceTypes": source_types,
            "semanticWarning": semantic_warning,
        }
    if len(evidence) < 3 or len(paper_ids) < 2:
        return {
            "level": "limited",
            "message": "当前证据覆盖较窄，适合回答局部事实，不适合下完整综述性结论。",
            "paperCount": len(paper_ids),
            "sourceTypes": source_types,
            "semanticWarning": semantic_warning,
        }
    return {
        "level": "grounded",
        "message": "当前召回到多条跨论文证据，可用于生成带来源引用的回答；仍需以引用证据为边界。",
        "paperCount": len(paper_ids),
        "sourceTypes": source_types,
        "semanticWarning": semantic_warning,
    }


def _paper_question_stats(
    paper: dict[str, Any],
    messages: list[dict[str, str]],
    semantic_evidence: int = 0,
    semantic_warning: bool = False,
) -> dict[str, Any]:
    files = paper.get("files") or []
    parsed_files = [file for file in files if file.get("parse_status") == "parsed" or (file.get("parsed_text") or "").strip()]
    annotations = paper.get("annotations") or []
    sections = paper.get("sections") or []
    return {
        "promptChars": sum(len(message.get("content") or "") for message in messages),
        "files": len(files),
        "parsedFiles": len(parsed_files),
        "sections": len(sections),
        "annotations": len(annotations),
        "semanticEvidence": semantic_evidence,
        "semanticWarning": semantic_warning,
        "hasAbstract": bool((paper.get("abstract") or "").strip()),
    }


def _search_library(conn: Any, query: str, scope: str, limit: int) -> list[dict[str, Any]]:
    fts_results = _search_library_fts(conn, query, scope, limit)
    if fts_results:
        fallback_results = _search_library_like(conn, query, scope, limit)
        return _dedupe_search_results([*fts_results, *fallback_results], limit)
    return _search_library_like(conn, query, scope, limit)


def _search_library_like(conn: Any, query: str, scope: str, limit: int) -> list[dict[str, Any]]:
    like = f"%{query}%"
    per_source_limit = max(limit * 4, 40)
    results: list[dict[str, Any]] = []

    if scope in {"all", "metadata"}:
        rows = conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM annotations a WHERE a.paper_id = p.id) AS annotation_count,
                   (SELECT COUNT(*) FROM paper_files pf WHERE pf.paper_id = p.id) AS file_count
            FROM papers p
            WHERE p.title LIKE ?
               OR p.abstract LIKE ?
               OR p.authors_json LIKE ?
               OR p.venue LIKE ?
               OR p.year LIKE ?
               OR p.doi LIKE ?
               OR p.arxiv_id LIKE ?
               OR EXISTS (
                    SELECT 1
                    FROM paper_tags pt
                    JOIN tags t ON t.id = pt.tag_id
                    WHERE pt.paper_id = p.id AND t.name LIKE ?
               )
               OR EXISTS (
                    SELECT 1
                    FROM paper_collections pc
                    JOIN collections c ON c.id = pc.collection_id
                    WHERE pc.paper_id = p.id AND c.name LIKE ?
               )
            ORDER BY p.updated_at DESC, p.id DESC
            LIMIT ?
            """,
            (like, like, like, like, like, like, like, like, like, per_source_limit),
        ).fetchall()
        for row in rows:
            paper = _paper_summary(conn, row)
            text = _paper_metadata_search_text(paper)
            score = _context_match_score(text, query.casefold()) + _metadata_field_bonus(paper, query)
            results.append(
                {
                    "paperId": paper["id"],
                    "paperTitle": paper.get("title"),
                    "type": "metadata",
                    "title": "Metadata",
                    "snippet": _context_snippet(text, query),
                    "score": score + 2,
                    "source": paper.get("source"),
                    "updatedAt": paper.get("updated_at"),
                }
            )

    if scope in {"all", "text"}:
        rows = conn.execute(
            """
            SELECT pf.*, p.title AS paper_title
            FROM paper_files pf
            JOIN papers p ON p.id = pf.paper_id
            WHERE pf.parsed_text LIKE ? OR pf.original_name LIKE ?
            ORDER BY pf.updated_at DESC, pf.id DESC
            LIMIT ?
            """,
            (like, like, per_source_limit),
        ).fetchall()
        for row in rows:
            data = row_to_dict(row)
            text = data.get("parsed_text") or data.get("original_name") or data.get("path") or ""
            score = _context_match_score(text, query.casefold())
            if (data.get("original_name") or "").casefold().find(query.casefold()) >= 0:
                score += 1
            results.append(
                {
                    "paperId": data["paper_id"],
                    "paperTitle": data.get("paper_title"),
                    "type": "text",
                    "title": data.get("original_name") or Path(data.get("path") or "").name or "PDF text",
                    "snippet": _context_snippet(text, query),
                    "score": max(score, 1),
                    "fileId": data.get("id"),
                    "fileName": data.get("original_name") or Path(data.get("path") or "").name,
                    "source": data.get("source"),
                    "updatedAt": data.get("updated_at"),
                }
            )

    if scope in {"all", "sections"}:
        rows = conn.execute(
            """
            SELECT ps.*, p.title AS paper_title, pf.original_name AS file_name, pf.path AS file_path
            FROM paper_sections ps
            JOIN papers p ON p.id = ps.paper_id
            LEFT JOIN paper_files pf ON pf.id = ps.file_id
            WHERE ps.title LIKE ? OR ps.text LIKE ? OR pf.original_name LIKE ?
            ORDER BY ps.updated_at DESC, ps.section_order ASC, ps.id DESC
            LIMIT ?
            """,
            (like, like, like, per_source_limit),
        ).fetchall()
        for row in rows:
            data = row_to_dict(row)
            text = "\n".join(str(value or "") for value in [data.get("title"), data.get("text"), data.get("file_name")])
            score = _context_match_score(text, query.casefold())
            if str(data.get("title") or "").casefold().find(query.casefold()) >= 0:
                score += 2
            results.append(
                {
                    "paperId": data["paper_id"],
                    "paperTitle": data.get("paper_title"),
                    "type": "section",
                    "title": data.get("title") or "Paper section",
                    "snippet": _context_snippet(text, query),
                    "score": max(score, 1) + 1,
                    "sectionId": data.get("id"),
                    "fileId": data.get("file_id"),
                    "fileName": data.get("file_name") or Path(data.get("file_path") or "").name,
                    "pageNumber": data.get("page_start"),
                    "source": data.get("source") or "section",
                    "updatedAt": data.get("updated_at"),
                }
            )

    if scope in {"all", "annotations"}:
        rows = conn.execute(
            """
            SELECT a.*, p.title AS paper_title
            FROM annotations a
            JOIN papers p ON p.id = a.paper_id
            WHERE a.text LIKE ? OR a.translation LIKE ? OR a.note LIKE ?
            ORDER BY a.updated_at DESC, a.id DESC
            LIMIT ?
            """,
            (like, like, like, per_source_limit),
        ).fetchall()
        for row in rows:
            data = _annotation(row)
            text = "\n".join(str(value or "") for value in [data.get("text"), data.get("translation"), data.get("note")])
            results.append(
                {
                    "paperId": data["paper_id"],
                    "paperTitle": row["paper_title"],
                    "type": "annotation",
                    "title": "Annotation",
                    "snippet": _context_snippet(text, query),
                    "score": _context_match_score(text, query.casefold()) + 1,
                    "annotationId": data.get("id"),
                    "fileId": data.get("file_id"),
                    "pageNumber": data.get("page_number") or _annotation_page_from_position(data.get("position")),
                    "source": data.get("source"),
                    "updatedAt": data.get("updated_at"),
                }
            )

    if scope in {"all", "reports"}:
        rows = conn.execute(
            """
            SELECT r.*, p.title AS paper_title
            FROM reading_reports r
            JOIN papers p ON p.id = r.paper_id
            WHERE r.content LIKE ?
            ORDER BY r.updated_at DESC, r.id DESC
            LIMIT ?
            """,
            (like, per_source_limit),
        ).fetchall()
        for row in rows:
            data = row_to_dict(row)
            text = data.get("content") or ""
            results.append(
                {
                    "paperId": data["paper_id"],
                    "paperTitle": data.get("paper_title"),
                    "type": "report",
                    "title": _report_kind_label(data.get("kind")),
                    "snippet": _context_snippet(text, query),
                    "score": _context_match_score(text, query.casefold()) + 1,
                    "reportKind": data.get("kind"),
                    "source": data.get("provider") or "report",
                    "updatedAt": data.get("updated_at"),
                }
            )

    return sorted(
        results,
        key=lambda item: (-int(item.get("score") or 0), str(item.get("updatedAt") or ""), int(item.get("paperId") or 0)),
        reverse=False,
    )[:limit]


def _search_library_fts(conn: Any, query: str, scope: str, limit: int) -> list[dict[str, Any]]:
    if not _library_fts_available(conn):
        return []
    fts_query = _fts_query(query)
    if not fts_query:
        return []
    source_types = _fts_source_types(scope)
    type_filter = ""
    params: list[Any] = [fts_query]
    if source_types:
        placeholders = ",".join("?" for _ in source_types)
        type_filter = f"AND source_type IN ({placeholders})"
        params.extend(source_types)
    params.append(max(limit * 4, 40))
    try:
        rows = conn.execute(
            f"""
            SELECT rowid, source_type, paper_id, source_id, file_id, page_number,
                   title, content, file_name, report_kind, source, updated_at,
                   bm25(library_fts) AS rank
            FROM library_fts
            WHERE library_fts MATCH ?
            {type_filter}
            ORDER BY rank ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
    except sqlite3.Error:
        return []
    results: list[dict[str, Any]] = []
    for row in rows:
        data = row_to_dict(row)
        paper_title = _paper_title(conn, int(data["paper_id"]))
        result_type = str(data.get("source_type") or "")
        text = "\n".join(str(value or "") for value in [data.get("title"), data.get("content"), data.get("file_name")])
        score = max(1, 100 - int(abs(float(data.get("rank") or 0)) * 10_000))
        item: dict[str, Any] = {
            "paperId": data.get("paper_id"),
            "paperTitle": paper_title,
            "type": result_type,
            "title": _library_fts_title(data),
            "snippet": _context_snippet(text, query),
            "score": score,
            "fileId": data.get("file_id"),
            "fileName": data.get("file_name"),
            "source": data.get("source"),
            "updatedAt": data.get("updated_at"),
            "index": "fts",
        }
        if result_type == "section":
            item["sectionId"] = data.get("source_id")
            item["pageNumber"] = data.get("page_number")
        elif result_type == "annotation":
            item["annotationId"] = data.get("source_id")
            item["pageNumber"] = data.get("page_number")
        elif result_type == "report":
            item["reportKind"] = data.get("report_kind")
        results.append(item)
    return results[:limit]


def _dedupe_search_results(results: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    deduped: list[dict[str, Any]] = []
    for item in sorted(
        results,
        key=lambda value: (-int(value.get("score") or 0), str(value.get("updatedAt") or ""), int(value.get("paperId") or 0)),
        reverse=False,
    ):
        key = (
            item.get("type"),
            item.get("paperId"),
            item.get("fileId"),
            item.get("sectionId"),
            item.get("annotationId"),
            item.get("reportKind"),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
        if len(deduped) >= limit:
            break
    return deduped


def _fts_source_types(scope: str) -> list[str]:
    if scope == "all":
        return []
    if scope == "sections":
        return ["section"]
    if scope == "annotations":
        return ["annotation"]
    if scope == "reports":
        return ["report"]
    return [scope]


def _fts_query(query: str) -> str:
    tokens = re.findall(r"[\w\u4e00-\u9fff]+", query, flags=re.UNICODE)
    return " ".join(token for token in tokens if token)


def _library_fts_title(data: dict[str, Any]) -> str:
    source_type = data.get("source_type")
    if source_type == "metadata":
        return "Metadata"
    if source_type == "section":
        return data.get("title") or "Paper section"
    if source_type == "annotation":
        return "Annotation"
    if source_type == "report":
        return _report_kind_label(data.get("report_kind"))
    return data.get("title") or "PDF text"


def _paper_title(conn: Any, paper_id: int) -> str | None:
    row = conn.execute("SELECT title FROM papers WHERE id = ?", (paper_id,)).fetchone()
    return row["title"] if row else None


def _library_fts_available(conn: Any) -> bool:
    if not ensure_library_fts(conn):
        return False
    row = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'library_fts'").fetchone()
    return bool(row)


def _library_index_status(conn: Any) -> dict[str, Any]:
    available = _library_fts_available(conn)
    source_signature = _library_fts_source_signature(conn)
    stored_signature = _get_library_fts_signature(conn)
    documents = 0
    if available:
        try:
            row = conn.execute("SELECT COUNT(*) AS count FROM library_fts").fetchone()
            documents = int(row["count"] or 0) if row else 0
        except sqlite3.Error:
            documents = 0
    return {
        "available": available,
        "rebuilt": False,
        "documents": documents,
        "sourceSignature": source_signature,
        "indexedSignature": stored_signature,
        "stale": available and source_signature != stored_signature,
    }


def _ensure_library_search_index(conn: Any) -> dict[str, Any]:
    status = _library_index_status(conn)
    if not status.get("available"):
        return {**status, "mode": "like"}
    if status.get("stale"):
        documents = _rebuild_library_fts(conn)
        signature = _library_fts_source_signature(conn)
        _set_library_fts_signature(conn, signature)
        status = _library_index_status(conn)
        status.update({"rebuilt": True, "documents": documents})
    return {**status, "mode": "fts"}


def _library_fts_source_signature(conn: Any) -> str:
    parts: list[str] = []
    for table in ["papers", "paper_files", "paper_sections", "annotations", "reading_reports"]:
        try:
            row = conn.execute(f"SELECT COUNT(*) AS count, MAX(updated_at) AS updated FROM {table}").fetchone()
            parts.append(f"{table}:{row['count'] if row else 0}:{row['updated'] if row else ''}")
        except sqlite3.Error:
            parts.append(f"{table}:0:")
    return "|".join(parts)


def _get_library_fts_signature(conn: Any) -> str | None:
    return get_setting(conn, "library_fts_signature")


def _set_library_fts_signature(conn: Any, signature: str) -> None:
    upsert_setting(conn, "library_fts_signature", signature)


def _rebuild_library_fts(conn: Any) -> int:
    if not ensure_library_fts(conn):
        return 0
    conn.execute("DELETE FROM library_fts")
    documents = 0

    paper_rows = conn.execute("SELECT * FROM papers ORDER BY id").fetchall()
    for row in paper_rows:
        paper = _paper_summary(conn, row)
        conn.execute(
            """
            INSERT INTO library_fts(
                source_type, paper_id, source_id, file_id, page_number,
                title, content, file_name, report_kind, source, updated_at
            ) VALUES('metadata', ?, ?, NULL, NULL, ?, ?, NULL, NULL, ?, ?)
            """,
            (
                paper["id"],
                paper["id"],
                paper.get("title") or "",
                _paper_metadata_search_text(paper),
                paper.get("source"),
                paper.get("updated_at"),
            ),
        )
        documents += 1

    file_rows = conn.execute(
        """
        SELECT pf.*, p.title AS paper_title
        FROM paper_files pf
        JOIN papers p ON p.id = pf.paper_id
        WHERE COALESCE(pf.parsed_text, '') <> '' OR COALESCE(pf.original_name, '') <> ''
        ORDER BY pf.id
        """
    ).fetchall()
    for row in file_rows:
        data = row_to_dict(row)
        conn.execute(
            """
            INSERT INTO library_fts(
                source_type, paper_id, source_id, file_id, page_number,
                title, content, file_name, report_kind, source, updated_at
            ) VALUES('text', ?, ?, ?, NULL, ?, ?, ?, NULL, ?, ?)
            """,
            (
                data["paper_id"],
                data["id"],
                data["id"],
                data.get("original_name") or Path(data.get("path") or "").name or "PDF text",
                data.get("parsed_text") or "",
                data.get("original_name") or Path(data.get("path") or "").name,
                data.get("source"),
                data.get("updated_at"),
            ),
        )
        documents += 1

    section_rows = conn.execute(
        """
        SELECT ps.*, pf.original_name AS file_name, pf.path AS file_path
        FROM paper_sections ps
        LEFT JOIN paper_files pf ON pf.id = ps.file_id
        ORDER BY ps.id
        """
    ).fetchall()
    for row in section_rows:
        data = row_to_dict(row)
        conn.execute(
            """
            INSERT INTO library_fts(
                source_type, paper_id, source_id, file_id, page_number,
                title, content, file_name, report_kind, source, updated_at
            ) VALUES('section', ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                data["paper_id"],
                data["id"],
                data.get("file_id"),
                data.get("page_start"),
                data.get("title") or "Paper section",
                data.get("text") or "",
                data.get("file_name") or Path(data.get("file_path") or "").name,
                data.get("source"),
                data.get("updated_at"),
            ),
        )
        documents += 1

    annotation_rows = conn.execute("SELECT * FROM annotations ORDER BY id").fetchall()
    for row in annotation_rows:
        data = _annotation(row)
        text = "\n".join(str(value or "") for value in [data.get("text"), data.get("translation"), data.get("note")])
        conn.execute(
            """
            INSERT INTO library_fts(
                source_type, paper_id, source_id, file_id, page_number,
                title, content, file_name, report_kind, source, updated_at
            ) VALUES('annotation', ?, ?, ?, ?, 'Annotation', ?, NULL, NULL, ?, ?)
            """,
            (
                data["paper_id"],
                data["id"],
                data.get("file_id"),
                data.get("page_number") or _annotation_page_from_position(data.get("position")),
                text,
                data.get("source"),
                data.get("updated_at"),
            ),
        )
        documents += 1

    report_rows = conn.execute("SELECT * FROM reading_reports ORDER BY id").fetchall()
    for row in report_rows:
        data = row_to_dict(row)
        conn.execute(
            """
            INSERT INTO library_fts(
                source_type, paper_id, source_id, file_id, page_number,
                title, content, file_name, report_kind, source, updated_at
            ) VALUES('report', ?, ?, NULL, NULL, ?, ?, NULL, ?, ?, ?)
            """,
            (
                data["paper_id"],
                data["id"],
                _report_kind_label(data.get("kind")),
                data.get("content") or "",
                data.get("kind"),
                data.get("provider") or "report",
                data.get("updated_at"),
            ),
        )
        documents += 1
    return documents



KNOWLEDGE_CHUNK_SOURCE_TYPES = ("metadata", "text", "section", "annotation", "report")


def _paper_scope_condition(alias: str, paper_id: int | None = None, paper_ids: list[int] | None = None) -> tuple[str, list[Any]]:
    if paper_id is not None:
        return f"{alias}.paper_id = ?", [paper_id]
    if paper_ids is not None:
        ids = _unique_int_ids(paper_ids)
        if ids:
            return f"{alias}.paper_id IN ({','.join('?' for _ in ids)})", ids
        return "1 = 0", []
    return "", []


def _knowledge_chunk_status(conn: Any, paper_id: int | None = None, paper_ids: list[int] | None = None) -> dict[str, Any]:
    source_signature = _knowledge_source_signature(conn)
    indexed_signature = _get_knowledge_chunks_signature(conn)
    by_type = {source_type: 0 for source_type in KNOWLEDGE_CHUNK_SOURCE_TYPES}
    scope_sql, params = _paper_scope_condition("knowledge_chunks", paper_id=paper_id, paper_ids=paper_ids)
    where_sql = f"WHERE {scope_sql}" if scope_sql else ""
    rows = conn.execute(
        f"""
        SELECT source_type, COUNT(*) AS count
        FROM knowledge_chunks
        {where_sql}
        GROUP BY source_type
        """,
        params,
    ).fetchall()
    chunks = 0
    for row in rows:
        count = int(row["count"] or 0)
        by_type[str(row["source_type"])] = count
        chunks += count
    paper_row = conn.execute(f"SELECT COUNT(DISTINCT paper_id) AS count FROM knowledge_chunks {where_sql}", params).fetchone()
    papers = int(paper_row["count"] or 0) if paper_row else 0
    return {
        "chunks": chunks,
        "papers": papers,
        "byType": by_type,
        "sourceSignature": source_signature,
        "indexedSignature": indexed_signature,
        "stale": source_signature != indexed_signature,
        "rebuilt": False,
        **({"paperId": paper_id, "paperChunks": chunks} if paper_id is not None else {}),
    }


def _knowledge_embedding_status(conn: Any, paper_id: int | None = None, paper_ids: list[int] | None = None) -> dict[str, Any]:
    settings = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    provider = settings["embeddingProvider"]
    model = settings["embeddingModel"]
    configuration_error = _embedding_configuration_error(settings)
    scope_sql, where_params = _paper_scope_condition("knowledge_chunks", paper_id=paper_id, paper_ids=paper_ids)
    where_sql = f"WHERE {scope_sql}" if scope_sql else ""
    chunks_row = conn.execute(f"SELECT COUNT(*) AS count FROM knowledge_chunks {where_sql}", where_params).fetchone()
    chunks = int(chunks_row["count"] or 0) if chunks_row else 0
    chunk_paper_row = conn.execute(f"SELECT COUNT(DISTINCT paper_id) AS count FROM knowledge_chunks {where_sql}", where_params).fetchone()
    chunk_papers = int(chunk_paper_row["count"] or 0) if chunk_paper_row else 0
    by_type = {source_type: 0 for source_type in KNOWLEDGE_CHUNK_SOURCE_TYPES}
    by_type_rows = conn.execute(
        f"""
        SELECT source_type, COUNT(*) AS count
        FROM knowledge_chunks
        {where_sql}
        GROUP BY source_type
        """,
        where_params,
    ).fetchall()
    for row in by_type_rows:
        by_type[str(row["source_type"])] = int(row["count"] or 0)
    kc_scope_sql, scoped_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    scoped_condition = f"AND {kc_scope_sql}" if kc_scope_sql else ""
    embedded_row = conn.execute(
        f"""
        SELECT COUNT(DISTINCT kc.id) AS count
        FROM knowledge_chunks kc
        JOIN knowledge_embeddings ke
          ON ke.chunk_id = kc.id
         AND ke.provider = ?
         AND ke.model = ?
         AND ke.status = 'ready'
         AND ke.content_hash = kc.content_hash
        WHERE 1 = 1
        {scoped_condition}
        """,
        (provider, model, *scoped_params),
    ).fetchone()
    failed_row = conn.execute(
        f"""
        SELECT COUNT(DISTINCT kc.id) AS count
        FROM knowledge_chunks kc
        JOIN knowledge_embeddings ke
          ON ke.chunk_id = kc.id
         AND ke.provider = ?
         AND ke.model = ?
         AND ke.status = 'failed'
         AND ke.content_hash = kc.content_hash
        WHERE 1 = 1
        {scoped_condition}
        """,
        (provider, model, *scoped_params),
    ).fetchone()
    stale_row = conn.execute(
        f"""
        SELECT COUNT(DISTINCT kc.id) AS count
        FROM knowledge_chunks kc
        JOIN knowledge_embeddings ke
          ON ke.chunk_id = kc.id
         AND ke.provider = ?
         AND ke.model = ?
         AND ke.content_hash != kc.content_hash
        WHERE 1 = 1
        {scoped_condition}
        """,
        (provider, model, *scoped_params),
    ).fetchone()
    failed_sample_rows = conn.execute(
        f"""
        SELECT ke.error, ke.updated_at, kc.id AS chunk_id, kc.title, kc.source_type,
               p.id AS paper_id, p.title AS paper_title
        FROM knowledge_embeddings ke
        JOIN knowledge_chunks kc ON kc.id = ke.chunk_id
        JOIN papers p ON p.id = kc.paper_id
        WHERE ke.provider = ?
          AND ke.model = ?
          AND ke.status = 'failed'
          AND ke.content_hash = kc.content_hash
          {scoped_condition}
        ORDER BY ke.updated_at DESC, ke.id DESC
        LIMIT 5
        """,
        (provider, model, *scoped_params),
    ).fetchall()
    embedded = int(embedded_row["count"] or 0) if embedded_row else 0
    failed = int(failed_row["count"] or 0) if failed_row else 0
    stale_embeddings = int(stale_row["count"] or 0) if stale_row else 0
    pending = max(0, chunks - embedded)
    configured = configuration_error is None
    return {
        "configured": configured,
        "configurationError": configuration_error,
        "provider": provider,
        "model": model,
        "dimension": settings["embeddingDimension"],
        "baseUrl": settings["embeddingBaseUrl"],
        "path": settings["embeddingPath"],
        "batchSize": settings["embeddingBatchSize"],
        "apiKeySet": bool(settings.get("embeddingApiKey")),
        "rerankerEnabled": bool(settings.get("rerankerEnabled")),
        "rerankerConfigured": _reranker_configuration_error(settings) is None,
        "rerankerModel": settings.get("rerankerModel") or "",
        "chunks": chunks,
        "papers": chunk_papers,
        "embedded": embedded,
        "pending": pending,
        "failed": failed,
        "staleEmbeddings": stale_embeddings,
        "stale": pending > 0 or failed > 0 or stale_embeddings > 0,
        "byType": by_type,
        **({"paperId": paper_id} if paper_id is not None else {}),
        "failedSamples": [
            {
                "chunkId": int(row["chunk_id"]),
                "paperId": int(row["paper_id"]),
                "paperTitle": row["paper_title"],
                "title": row["title"],
                "sourceType": row["source_type"],
                "error": _safe_error_preview(str(row["error"] or "")),
                "updatedAt": row["updated_at"],
            }
            for row in failed_sample_rows
        ],
    }


def _format_httpx_request_error(exc: httpx.RequestError) -> str:
    raw = _safe_error_preview(str(exc).strip())
    if isinstance(exc, httpx.ConnectTimeout):
        return f"连接超时（目标地址未响应或防火墙/端口未放行）：{raw}" if raw else "连接超时（目标地址未响应或防火墙/端口未放行）"
    if isinstance(exc, httpx.ReadTimeout):
        return f"读取响应超时：{raw}" if raw else "读取响应超时"
    if isinstance(exc, httpx.ConnectError):
        return f"连接被拒绝或主机不可达：{raw}" if raw else "连接被拒绝或主机不可达"
    return f"{type(exc).__name__}: {raw}" if raw else type(exc).__name__


async def _rebuild_knowledge_embeddings(
    conn: Any,
    paper_id: int | None = None,
    limit: int = 50,
    force: bool = False,
    paper_ids: list[int] | None = None,
    is_disconnected: Any | None = None,
) -> dict[str, Any]:
    settings = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    _require_embedding_configuration(settings)
    safe_limit = max(1, min(int(limit or 50), 500))
    total_candidates = _knowledge_embedding_candidate_count(
        conn, settings, paper_id=paper_id, paper_ids=paper_ids, force=force
    )
    candidates = _knowledge_embedding_candidates(
        conn, settings, paper_id=paper_id, paper_ids=paper_ids, limit=safe_limit, force=force
    )
    generated = 0
    failed = 0
    processed = 0
    aborted = False
    errors: list[str] = []
    batch_size = max(1, min(int(settings["embeddingBatchSize"] or 32), 128))
    for offset in range(0, len(candidates), batch_size):
        if is_disconnected is not None:
            try:
                if await is_disconnected():
                    aborted = True
                    break
            except Exception:
                pass
        batch = candidates[offset : offset + batch_size]
        inputs = [
            str((row["search_text"] if "search_text" in row.keys() and row["search_text"] else "") or row["content"] or "")
            for row in batch
        ]
        try:
            vectors = await _request_embedding_vectors(settings, inputs)
        except Exception as exc:
            raw_msg = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
            message = _safe_error_preview(raw_msg.strip() or type(exc).__name__)
            errors.append(message)
            for row in batch:
                _upsert_knowledge_embedding(conn, settings, row, vector=None, status="failed", error=message)
            failed += len(batch)
            processed += len(batch)
            # Fail fast when the remote endpoint is unreachable/unauthorized so rebuild does not stall for minutes
            if generated == 0 and (
                "无法连接" in message
                or "连接超时" in message
                or "HTTP 401" in message
                or "HTTP 403" in message
                or "HTTP 404" in message
                or failed >= batch_size * 2
            ):
                break
            continue
        if len(vectors) != len(batch):
            message = f"Embedding response count mismatch: expected {len(batch)}, got {len(vectors)}."
            errors.append(message)
            for row in batch:
                _upsert_knowledge_embedding(conn, settings, row, vector=None, status="failed", error=message)
            failed += len(batch)
            processed += len(batch)
            continue
        for row, vector in zip(batch, vectors):
            _upsert_knowledge_embedding(conn, settings, row, vector=vector, status="ready", error=None)
            generated += 1
        processed += len(batch)
    status = _knowledge_embedding_status(conn, paper_id=paper_id)
    remaining = max(0, total_candidates - processed)
    return {
        "generated": generated,
        "failed": failed,
        "skipped": remaining,
        "remaining": remaining,
        "totalCandidates": total_candidates,
        "requested": processed,
        "limit": safe_limit,
        "paperId": paper_id,
        "force": force,
        "aborted": aborted,
        "errors": errors[:10],
        "status": status,
    }


async def _semantic_search_knowledge_embeddings(
    conn: Any,
    query: str,
    paper_id: int | None = None,
    paper_ids: list[int] | None = None,
    source_type: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    settings = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    _require_embedding_configuration(settings)
    formatted_query = format_embedding_query(query, settings)
    query_vectors = await _request_embedding_vectors(settings, [formatted_query])
    if not query_vectors:
        raise HTTPException(status_code=400, detail="Embedding API returned no query vector.")
    query_vector = [float(x) for x in query_vectors[0]]
    query_norm = l2_norm(query_vector)
    safe_limit = max(1, min(int(limit or 20), 80))

    conditions = [
        "ke.provider = ?",
        "ke.model = ?",
        "ke.status = 'ready'",
        "ke.content_hash = kc.content_hash",
        "(ke.vector_blob IS NOT NULL OR ke.vector_json IS NOT NULL)",
    ]
    params: list[Any] = [settings["embeddingProvider"], settings["embeddingModel"]]
    scope_sql, scope_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    if scope_sql:
        conditions.append(scope_sql)
        params.extend(scope_params)
    normalized_source_type = (source_type or "").strip().lower()
    if normalized_source_type and normalized_source_type != "all":
        conditions.append("kc.source_type = ?")
        params.append(normalized_source_type)
    where_sql = f"WHERE {' AND '.join(conditions)}"
    rows = conn.execute(
        f"""
        SELECT kc.id, kc.updated_at, ke.vector_blob, ke.vector_json
        FROM knowledge_embeddings ke
        JOIN knowledge_chunks kc ON kc.id = ke.chunk_id
        {where_sql}
        """,
        params,
    ).fetchall()

    hits: list[tuple[float, str, int]] = []
    for row in rows:
        vec = decode_vector_any(row["vector_blob"], row["vector_json"])
        similarity = cosine_similarity_with_norm(query_vector, query_norm, vec)
        if similarity <= 0:
            continue
        hits.append((similarity, str(row["updated_at"] or ""), int(row["id"])))

    hits.sort(key=lambda entry: (-entry[0], entry[1], entry[2]))
    total_hits = len(hits)
    top_hits = hits[:safe_limit]
    scored: list[dict[str, Any]] = []
    if top_hits:
        top_ids = [entry[2] for entry in top_hits]
        sim_by_id = {entry[2]: entry[0] for entry in top_hits}
        placeholders = ",".join("?" for _ in top_ids)
        detail_rows = conn.execute(
            f"""
            SELECT kc.*, p.title AS paper_title, pf.original_name AS file_name
            FROM knowledge_chunks kc
            JOIN papers p ON p.id = kc.paper_id
            LEFT JOIN paper_files pf ON pf.id = kc.file_id
            WHERE kc.id IN ({placeholders})
            """,
            top_ids,
        ).fetchall()
        row_by_id = {int(r["id"]): r for r in detail_rows}
        terms = _knowledge_search_terms(query)
        for chunk_id in top_ids:
            row = row_by_id.get(chunk_id)
            if not row:
                continue
            similarity = sim_by_id[chunk_id]
            item = _knowledge_chunk_to_api(row)
            item["semanticScore"] = round(similarity, 6)
            item["score"] = round(similarity * 1000)
            item["snippet"] = _knowledge_chunk_snippet(item, query, terms)
            scored.append(item)

    return {
        "query": query,
        "total": total_hits,
        "limit": safe_limit,
        "status": _knowledge_chunk_status(conn, paper_id=paper_id, paper_ids=paper_ids),
        "embedding": _knowledge_embedding_status(conn, paper_id=paper_id, paper_ids=paper_ids),
        "items": scored,
    }


async def _hybrid_search_knowledge_chunks(
    conn: Any,
    query: str,
    paper_id: int | None = None,
    paper_ids: list[int] | None = None,
    source_type: str | None = None,
    limit: int = 20,
    apply_rerank: bool = True,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit or 20), 80))
    emb_settings = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    rerank_active = apply_rerank and _reranker_configuration_error(emb_settings) is None
    recall_limit = max(safe_limit * 4, 30)
    keyword_result = _search_knowledge_chunks(
        conn,
        query=query,
        paper_id=paper_id,
        paper_ids=paper_ids,
        source_type=source_type,
        limit=recall_limit,
    )
    semantic_warning: str | None = None
    semantic_result: dict[str, Any] | None = None
    try:
        semantic_result = await _semantic_search_knowledge_embeddings(
            conn,
            query=query,
            paper_id=paper_id,
            paper_ids=paper_ids,
            source_type=source_type,
            limit=recall_limit,
        )
    except HTTPException as exc:
        semantic_warning = str(exc.detail)
    except Exception as exc:
        semantic_warning = str(exc)

    multi_paper = paper_id is None and (paper_ids is None or len(paper_ids) > 1)
    rrf_pool_limit = (
        min(40, max(safe_limit * 3, int(emb_settings.get("rerankerTopN") or 8) * 3, 24))
        if rerank_active
        else safe_limit
    )
    items = rrf_fuse_and_rank(
        keyword_result.get("items", []),
        (semantic_result or {}).get("items", []),
        source_type=source_type,
        limit=rrf_pool_limit,
        multi_paper=multi_paper,
        max_per_paper=5 if rerank_active else 3,
    )
    rerank_meta: dict[str, Any] = {
        "enabled": bool(emb_settings.get("rerankerEnabled")),
        "applied": False,
        "model": emb_settings.get("rerankerModel") or "",
        "candidateCount": len(items),
        "warning": None,
    }
    if rerank_active and len(items) > 1:
        items, rerank_meta = await _rerank_knowledge_items(
            conn,
            query=query,
            items=items,
            source_type=source_type,
            limit=safe_limit,
            multi_paper=multi_paper,
            max_per_paper=3,
            settings=emb_settings,
        )
    else:
        items = items[:safe_limit]

    return {
        "query": query,
        "total": len(items),
        "limit": safe_limit,
        "status": _knowledge_chunk_status(conn, paper_id=paper_id, paper_ids=paper_ids),
        "embedding": _knowledge_embedding_status(conn, paper_id=paper_id, paper_ids=paper_ids),
        "semanticWarning": semantic_warning,
        "rerank": rerank_meta,
        "items": items,
    }


async def _request_rerank_scores(
    settings: dict[str, Any],
    query: str,
    documents: list[str],
    *,
    top_n: int | None = None,
) -> list[tuple[int, float]]:
    if not documents:
        return []
    url = _join_embedding_url(settings.get("rerankerBaseUrl") or "", settings.get("rerankerPath") or "/rerank")
    payload: dict[str, Any] = {
        "model": settings.get("rerankerModel") or "",
        "query": str(query or "").strip(),
        "documents": documents,
    }
    if top_n is not None and top_n > 0:
        payload["top_n"] = min(int(top_n), len(documents))
    headers: dict[str, str] = {"Content-Type": "application/json"}
    api_key = _resolve_reranker_api_key(settings)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=8.0, read=30.0, write=30.0, pool=10.0),
            trust_env=False,
        ) as client:
            response = await client.post(url, headers=headers, json=payload)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=400, detail=f"无法连接 Reranker 服务：{_format_httpx_request_error(exc)}") from exc
    if response.status_code >= 400:
        raise HTTPException(
            status_code=400,
            detail=f"Reranker API failed: HTTP {response.status_code} {_safe_error_preview(response.text)}",
        )
    try:
        data = response.json()
        return parse_rerank_response(data, len(documents))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Reranker 响应解析失败：{_safe_error_preview(str(exc))}") from exc


async def _rerank_knowledge_items(
    conn: Any,
    *,
    query: str,
    items: list[dict[str, Any]],
    source_type: str | None = "all",
    limit: int = 8,
    multi_paper: bool = True,
    max_per_paper: int = 3,
    settings: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    resolved = settings or _normalize_embedding_settings(
        load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS)
    )
    meta: dict[str, Any] = {
        "enabled": bool(resolved.get("rerankerEnabled")),
        "applied": False,
        "model": resolved.get("rerankerModel") or "",
        "candidateCount": len(items),
        "warning": None,
    }
    if _reranker_configuration_error(resolved) is not None or len(items) <= 1:
        return items[:limit], meta

    docs = [build_rerank_document_text(item) for item in items]
    try:
        scores = await _request_rerank_scores(resolved, query, docs, top_n=len(docs))
        reranked = apply_rerank_scores(
            items,
            scores,
            source_type=source_type,
            limit=limit,
            multi_paper=multi_paper,
            max_per_paper=max_per_paper,
        )
        meta["applied"] = True
        return reranked, meta
    except HTTPException as exc:
        meta["warning"] = str(exc.detail)
    except Exception as exc:
        meta["warning"] = _safe_error_preview(str(exc))
    return items[:limit], meta


def _knowledge_embedding_search_rows(
    conn: Any,
    settings: dict[str, Any],
    paper_id: int | None = None,
    paper_ids: list[int] | None = None,
    source_type: str | None = None,
) -> list[Any]:
    conditions = [
        "ke.provider = ?",
        "ke.model = ?",
        "ke.status = 'ready'",
        "ke.content_hash = kc.content_hash",
        "(ke.vector_blob IS NOT NULL OR ke.vector_json IS NOT NULL)",
    ]
    params: list[Any] = [settings["embeddingProvider"], settings["embeddingModel"]]
    scope_sql, scope_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    if scope_sql:
        conditions.append(scope_sql)
        params.extend(scope_params)
    normalized_source_type = (source_type or "").strip().lower()
    if normalized_source_type and normalized_source_type != "all":
        conditions.append("kc.source_type = ?")
        params.append(normalized_source_type)
    where_sql = f"WHERE {' AND '.join(conditions)}"
    return conn.execute(
        f"""
        SELECT
            kc.*,
            p.title AS paper_title,
            pf.original_name AS file_name,
            ke.vector_blob AS vector_blob,
            ke.vector_json AS vector_json
        FROM knowledge_embeddings ke
        JOIN knowledge_chunks kc ON kc.id = ke.chunk_id
        JOIN papers p ON p.id = kc.paper_id
        LEFT JOIN paper_files pf ON pf.id = kc.file_id
        {where_sql}
        ORDER BY kc.updated_at DESC, kc.id DESC
        """,
        params,
    ).fetchall()


def _coerce_saved_embedding_vector(value: Any) -> list[float]:
    vector = json_load(value, []) if isinstance(value, str) else value
    return _coerce_embedding_vector(vector)


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    size = min(len(left), len(right))
    if size == 0:
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for index in range(size):
        left_value = float(left[index])
        right_value = float(right[index])
        dot += left_value * right_value
        left_norm += left_value * left_value
        right_norm += right_value * right_value
    if left_norm <= 0 or right_norm <= 0:
        return 0.0
    return dot / ((left_norm**0.5) * (right_norm**0.5))


def _knowledge_embedding_candidates(
    conn: Any,
    settings: dict[str, Any],
    paper_id: int | None = None,
    limit: int = 50,
    force: bool = False,
    paper_ids: list[int] | None = None,
) -> list[Any]:
    conditions: list[str] = []
    params: list[Any] = []
    scope_sql, scope_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    if scope_sql:
        conditions.append(scope_sql)
        params.extend(scope_params)
    if not force:
        conditions.append(
            """
            NOT EXISTS (
                SELECT 1
                FROM knowledge_embeddings ke
                WHERE ke.chunk_id = kc.id
                  AND ke.provider = ?
                  AND ke.model = ?
                  AND ke.status = 'ready'
                  AND ke.content_hash = kc.content_hash
            )
            """
        )
        params.extend([settings["embeddingProvider"], settings["embeddingModel"]])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    return conn.execute(
        f"""
        SELECT kc.*
        FROM knowledge_chunks kc
        {where_sql}
        ORDER BY kc.updated_at DESC, kc.id DESC
        LIMIT ?
        """,
        [*params, max(1, min(int(limit or 50), 500))],
    ).fetchall()


def _knowledge_embedding_candidate_count(
    conn: Any,
    settings: dict[str, Any],
    paper_id: int | None = None,
    force: bool = False,
    paper_ids: list[int] | None = None,
) -> int:
    conditions: list[str] = []
    params: list[Any] = []
    scope_sql, scope_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    if scope_sql:
        conditions.append(scope_sql)
        params.extend(scope_params)
    if not force:
        conditions.append(
            """
            NOT EXISTS (
                SELECT 1
                FROM knowledge_embeddings ke
                WHERE ke.chunk_id = kc.id
                  AND ke.provider = ?
                  AND ke.model = ?
                  AND ke.status = 'ready'
                  AND ke.content_hash = kc.content_hash
            )
            """
        )
        params.extend([settings["embeddingProvider"], settings["embeddingModel"]])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    row = conn.execute(f"SELECT COUNT(*) AS count FROM knowledge_chunks kc {where_sql}", params).fetchone()
    return int(row["count"] or 0) if row else 0


async def _request_embedding_vectors(settings: dict[str, Any], inputs: list[str]) -> list[list[float]]:
    provider = settings["embeddingProvider"]
    if provider == "local":
        dimension = max(8, min(int(settings.get("embeddingDimension") or 128), 4096))
        return [_local_embedding_vector(str(text or ""), dimension) for text in inputs]
    if provider == "ollama":
        url = _join_embedding_url(settings.get("embeddingBaseUrl") or "http://127.0.0.1:11434", "/api/embed")
        payload: dict[str, Any] = {"model": settings["embeddingModel"], "input": inputs}
        dim = int(settings.get("embeddingDimension") or 0)
        if "qwen3-embedding" in str(settings.get("embeddingModel") or "").casefold() and 16 <= dim <= 4096:
            payload["dimensions"] = dim
        headers: dict[str, str] = {"Content-Type": "application/json"}
    else:
        url = _join_embedding_url(settings.get("embeddingBaseUrl") or "https://api.openai.com/v1", settings.get("embeddingPath") or "/embeddings")
        payload = {"model": settings["embeddingModel"], "input": inputs}
        headers = {"Content-Type": "application/json"}
        if settings.get("embeddingApiKey"):
            headers["Authorization"] = f"Bearer {settings['embeddingApiKey']}"
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=8.0, read=60.0, write=30.0, pool=10.0),
            trust_env=False,
        ) as client:
            response = await client.post(url, headers=headers, json=payload)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=400,
            detail="Embedding 请求所需的本地 Python 环境文件不存在。若项目目录刚移动过，请使用当前项目的 .venv/bin/python -m uvicorn 重启后端。",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=400, detail=f"无法连接 Embedding 服务：{_format_httpx_request_error(exc)}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=400, detail=f"Embedding API failed: HTTP {response.status_code} {_safe_error_preview(response.text)}")
    data = response.json()
    return _parse_embedding_vectors(data)


def _parse_embedding_vectors(data: Any) -> list[list[float]]:
    if not isinstance(data, dict):
        raise ValueError("Embedding response must be a JSON object.")
    if isinstance(data.get("embeddings"), list):
        return [_coerce_embedding_vector(item) for item in data["embeddings"]]
    if isinstance(data.get("embedding"), list):
        return [_coerce_embedding_vector(data["embedding"])]
    rows = data.get("data")
    if isinstance(rows, list):
        vectors: list[list[float]] = []
        for item in rows:
            if isinstance(item, dict) and isinstance(item.get("embedding"), list):
                vectors.append(_coerce_embedding_vector(item["embedding"]))
        return vectors
    raise ValueError("Embedding response did not contain embeddings.")


def _local_embedding_vector(text: str, dimension: int) -> list[float]:
    """Deterministic local vector for smoke tests and offline acceptance.

    This is a lightweight hashed bag-of-words vector. It is not meant to replace
    production embeddings, but it lets semantic/hybrid retrieval paths run
    without API keys or network access.
    """
    vector = [0.0] * dimension
    terms = re.findall(r"[\w\u4e00-\u9fff]+", str(text or "").casefold(), flags=re.UNICODE)
    for term in terms:
        digest = hashlib.sha256(term.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimension
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        weight = 1.0 + min(len(term), 12) / 12.0
        vector[index] += sign * weight
    norm = sum(value * value for value in vector) ** 0.5
    if norm <= 0:
        return vector
    return [round(value / norm, 8) for value in vector]


def _coerce_embedding_vector(value: Any) -> list[float]:
    if not isinstance(value, list):
        raise ValueError("Embedding vector must be a list.")
    try:
        return [float(item) for item in value]
    except (TypeError, ValueError) as exc:
        raise ValueError("Embedding vector contains non-numeric values.") from exc


def _join_embedding_url(base_url: str, path: str) -> str:
    if not path:
        return base_url.rstrip("/")
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _upsert_knowledge_embedding(
    conn: Any,
    settings: dict[str, Any],
    row: Any,
    vector: list[float] | None,
    status: str,
    error: str | None,
) -> None:
    now = now_iso()
    vector_blob = encode_vector_blob(vector) if vector is not None else None
    conn.execute(
        """
        INSERT INTO knowledge_embeddings(
            chunk_id, provider, model, dimension, vector_json, vector_blob, content_hash,
            status, error, created_at, updated_at
        ) VALUES(?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(chunk_id, provider, model) DO UPDATE SET
            dimension = excluded.dimension,
            vector_json = excluded.vector_json,
            vector_blob = excluded.vector_blob,
            content_hash = excluded.content_hash,
            status = excluded.status,
            error = excluded.error,
            updated_at = excluded.updated_at
        """,
        (
            row["id"],
            settings["embeddingProvider"],
            settings["embeddingModel"],
            len(vector) if vector else settings["embeddingDimension"],
            vector_blob,
            row["content_hash"],
            status,
            error,
            now,
            now,
        ),
    )


def _list_knowledge_chunks(
    conn: Any,
    paper_id: int | None = None,
    paper_ids: list[int] | None = None,
    source_type: str | None = None,
    query: str | None = None,
    limit: int = 40,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit or 40), 200))
    conditions: list[str] = []
    params: list[Any] = []
    scope_sql, scope_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    if scope_sql:
        conditions.append(scope_sql)
        params.extend(scope_params)
    normalized_source_type = (source_type or "").strip().lower()
    if normalized_source_type and normalized_source_type != "all":
        conditions.append("kc.source_type = ?")
        params.append(normalized_source_type)
    normalized_query = (query or "").strip()
    if normalized_query:
        like_query = f"%{normalized_query.lower()}%"
        conditions.append(
            """
            (
                LOWER(kc.title) LIKE ?
                OR LOWER(kc.content) LIKE ?
                OR LOWER(p.title) LIKE ?
                OR LOWER(COALESCE(pf.original_name, '')) LIKE ?
            )
            """
        )
        params.extend([like_query, like_query, like_query, like_query])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    total_row = conn.execute(
        f"""
        SELECT COUNT(*) AS count
        FROM knowledge_chunks kc
        JOIN papers p ON p.id = kc.paper_id
        LEFT JOIN paper_files pf ON pf.id = kc.file_id
        {where_sql}
        """,
        params,
    ).fetchone()
    rows = conn.execute(
        f"""
        SELECT
            kc.*,
            p.title AS paper_title,
            pf.original_name AS file_name
        FROM knowledge_chunks kc
        JOIN papers p ON p.id = kc.paper_id
        LEFT JOIN paper_files pf ON pf.id = kc.file_id
        {where_sql}
        ORDER BY kc.updated_at DESC, kc.id DESC
        LIMIT ?
        """,
        [*params, safe_limit],
    ).fetchall()
    return {
        "total": int(total_row["count"] or 0) if total_row else 0,
        "limit": safe_limit,
        "status": _knowledge_chunk_status(conn, paper_id=paper_id, paper_ids=paper_ids),
        "items": [_knowledge_chunk_to_api(row) for row in rows],
    }


def _knowledge_chunk_to_api(row: Any) -> dict[str, Any]:
    metadata = json_load(row["metadata_json"], {})
    keys = set(row.keys())
    return {
        "id": row["id"],
        "paperId": row["paper_id"],
        "paperTitle": row["paper_title"],
        "sourceType": row["source_type"],
        "sourceId": row["source_id"],
        "chunkIndex": row["chunk_index"],
        "fileId": row["file_id"],
        "fileName": row["file_name"],
        "pageNumber": row["page_number"],
        "pageEnd": row["page_end"] if "page_end" in keys else metadata.get("pageEnd"),
        "sectionTitle": row["section_title"] if "section_title" in keys else metadata.get("sectionTitle"),
        "title": row["title"],
        "content": row["content"],
        "contentHash": row["content_hash"],
        "metadata": metadata if isinstance(metadata, dict) else {},
        "sourceUpdatedAt": row["source_updated_at"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def _search_knowledge_chunks(
    conn: Any,
    query: str,
    paper_id: int | None = None,
    paper_ids: list[int] | None = None,
    source_type: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit or 20), 80))
    terms = _knowledge_search_terms(query)
    scope_sql, scope_params = _paper_scope_condition("kc", paper_id=paper_id, paper_ids=paper_ids)
    normalized_source_type = (source_type or "").strip().lower()

    scored_by_id: dict[int, dict[str, Any]] = {}
    fts_hits = search_knowledge_fts_rows(
        conn,
        query=query,
        scope_sql=scope_sql,
        scope_params=scope_params,
        source_type=normalized_source_type,
        limit=max(safe_limit * 3, 40),
    )
    for row, bm25_rank in fts_hits:
        item = _knowledge_chunk_to_api(row)
        lex_score = _knowledge_chunk_score(item, query, terms)
        bm25_score = max(1, round(-bm25_rank * 10) + 1)
        item["score"] = bm25_score + lex_score
        item["snippet"] = _knowledge_chunk_snippet(item, query, terms)
        scored_by_id[int(item["id"])] = item

    # Supplement / fallback with LIKE search for partial substrings or SQLite builds without FTS5
    if len(scored_by_id) < safe_limit:
        conditions: list[str] = []
        params: list[Any] = []
        if scope_sql:
            conditions.append(scope_sql)
            params.extend(scope_params)
        if normalized_source_type and normalized_source_type != "all":
            conditions.append("kc.source_type = ?")
            params.append(normalized_source_type)
        if terms:
            term_conditions = []
            for term in terms:
                like_term = f"%{term.casefold()}%"
                term_conditions.append(
                    """
                    (
                        LOWER(kc.title) LIKE ?
                        OR LOWER(kc.content) LIKE ?
                        OR LOWER(p.title) LIKE ?
                        OR LOWER(COALESCE(pf.original_name, '')) LIKE ?
                    )
                    """
                )
                params.extend([like_term, like_term, like_term, like_term])
            conditions.append(f"({' OR '.join(term_conditions)})")
        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = conn.execute(
            f"""
            SELECT
                kc.*,
                p.title AS paper_title,
                pf.original_name AS file_name
            FROM knowledge_chunks kc
            JOIN papers p ON p.id = kc.paper_id
            LEFT JOIN paper_files pf ON pf.id = kc.file_id
            {where_sql}
            ORDER BY kc.updated_at DESC, kc.id DESC
            LIMIT 500
            """,
            params,
        ).fetchall()
        for row in rows:
            item = _knowledge_chunk_to_api(row)
            item_id = int(item["id"])
            if item_id in scored_by_id:
                continue
            score = _knowledge_chunk_score(item, query, terms)
            if score <= 0:
                continue
            item["score"] = score
            item["snippet"] = _knowledge_chunk_snippet(item, query, terms)
            scored_by_id[item_id] = item

    scored = sorted(
        scored_by_id.values(),
        key=lambda item: (-int(item.get("score") or 0), str(item.get("updatedAt") or ""), int(item.get("id") or 0)),
    )
    return {
        "query": query,
        "total": len(scored),
        "limit": safe_limit,
        "status": _knowledge_chunk_status(conn, paper_id=paper_id, paper_ids=paper_ids),
        "items": scored[:safe_limit],
    }


def _knowledge_search_terms(query: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", query or "").strip()
    if not normalized:
        return []
    raw_terms = [term for term in re.findall(r"[\w\u4e00-\u9fff]+", normalized, flags=re.UNICODE) if term]
    terms: list[str] = []
    for term in raw_terms:
        terms.append(term)
        # Also include CJK 2-char terms so multi-concept Chinese queries score all matching chunks
        if re.fullmatch(r"[\u4e00-\u9fff]{3,}", term):
            for idx in range(len(term) - 1):
                terms.append(term[idx : idx + 2])
    if normalized not in terms:
        terms.insert(0, normalized)
    seen: set[str] = set()
    unique_terms: list[str] = []
    for term in terms:
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique_terms.append(term)
    return unique_terms[:14]


def _knowledge_chunk_score(item: dict[str, Any], query: str, terms: list[str]) -> int:
    content = str(item.get("content") or "")
    title = str(item.get("title") or "")
    paper_title = str(item.get("paperTitle") or "")
    file_name = str(item.get("fileName") or "")
    score = _context_match_score(content, query.casefold()) * 8
    score += _context_match_score(title, query.casefold()) * 8
    score += _context_match_score(paper_title, query.casefold()) * 6
    score += _context_match_score(file_name, query.casefold()) * 4
    distinct_body_hits = 0
    for term in terms:
        lowered = term.casefold()
        if lowered == query.casefold():
            continue
        content_hits = _context_match_score(content, lowered)
        title_hits = _context_match_score(title, lowered)
        if content_hits > 0 or title_hits > 0:
            distinct_body_hits += 1
        score += min(content_hits, 4) * 3
        score += min(title_hits, 2) * 3
        score += min(_context_match_score(paper_title, lowered), 2) * 2
        score += min(_context_match_score(file_name, lowered), 2) * 1
    score += distinct_body_hits * 8
    return score


def _knowledge_chunk_snippet(item: dict[str, Any], query: str, terms: list[str]) -> str:
    content = str(item.get("content") or "")
    if query.casefold() in content.casefold():
        return _context_snippet(content, query)
    for term in terms:
        if term.casefold() in content.casefold():
            return _context_snippet(content, term)
    return _context_snippet(content, query)


def _knowledge_source_signature(conn: Any) -> str:
    """Fingerprint every source table that can change knowledge chunks.

    This intentionally hashes the selected source fields instead of only relying on
    MAX(updated_at), because imports/tests can occasionally mutate rows without
    bumping timestamps. It is still deterministic and local-only.
    """
    specs = [
        (
            "papers",
            """
            SELECT id, title, authors_json, year, doi, arxiv_id, venue, abstract,
                   source, external_key, zotero_key, read_status, updated_at
            FROM papers
            ORDER BY id
            """,
        ),
        (
            "paper_files",
            """
            SELECT id, paper_id, path, original_name, mime_type, file_hash, page_count,
                   source, parse_status, parsed_text, updated_at
            FROM paper_files
            ORDER BY id
            """,
        ),
        (
            "paper_sections",
            """
            SELECT id, paper_id, file_id, title, level, section_order, page_start,
                   page_end, text, source, updated_at
            FROM paper_sections
            ORDER BY id
            """,
        ),
        (
            "annotations",
            """
            SELECT id, paper_id, file_id, text, translation, note, page_number, color,
                   position_json, source, external_key, updated_at
            FROM annotations
            ORDER BY id
            """,
        ),
        (
            "reading_reports",
            """
            SELECT id, paper_id, kind, content, provider, model, status, finalized_at,
                   updated_at
            FROM reading_reports
            ORDER BY id
            """,
        ),
        ("tags", "SELECT id, name, source FROM tags ORDER BY id"),
        ("paper_tags", "SELECT paper_id, tag_id FROM paper_tags ORDER BY paper_id, tag_id"),
        ("collections", "SELECT id, name, parent_id, source, external_key FROM collections ORDER BY id"),
        ("paper_collections", "SELECT paper_id, collection_id FROM paper_collections ORDER BY paper_id, collection_id"),
    ]
    digest = hashlib.sha256()
    parts: list[str] = []
    for label, sql in specs:
        digest.update(label.encode("utf-8"))
        count = 0
        try:
            rows = conn.execute(sql).fetchall()
        except sqlite3.Error:
            rows = []
        for row in rows:
            count += 1
            digest.update(json_dump(row_to_dict(row)).encode("utf-8"))
        parts.append(f"{label}:{count}")
    return f"sha256:{digest.hexdigest()}|" + "|".join(parts)


def _get_knowledge_chunks_signature(conn: Any) -> str | None:
    return get_setting(conn, "knowledge_chunks_signature")


def _set_knowledge_chunks_signature(conn: Any, signature: str) -> None:
    upsert_setting(conn, "knowledge_chunks_signature", signature)


def _refresh_paper_after_pdf_id(paper_id: int) -> dict[str, Any]:
    with connect() as conn:
        return _refresh_paper_after_pdf(conn, paper_id)


def _refresh_paper_after_pdf(conn: Any, paper_id: int) -> dict[str, Any]:
    sections = _rebuild_paper_sections(conn, paper_id)
    return _refresh_paper_knowledge_chunks_if_enabled(conn, paper_id, sections_created=sections)


def _ensure_fresh_knowledge_chunks(conn: Any) -> bool:
    if not _knowledge_mode_enabled(conn):
        return False
    source_signature = _knowledge_source_signature(conn)
    indexed_signature = _get_knowledge_chunks_signature(conn)
    if source_signature == indexed_signature:
        return False
    _rebuild_knowledge_chunks(conn)
    _set_knowledge_chunks_signature(conn, source_signature)
    return True


def _ensure_knowledge_fresh_lightweight(conn: Any, paper_ids: list[int] | None = None) -> list[int]:
    """O(N_papers) SQL check that rebuilds only papers missing chunks or with newer source timestamps."""
    if not _knowledge_mode_enabled(conn):
        return []
    conn.execute("DELETE FROM knowledge_chunks WHERE paper_id NOT IN (SELECT id FROM papers)")

    scope_sql = ""
    params: list[Any] = []
    if paper_ids is not None:
        ids = _unique_int_ids(paper_ids)
        if not ids:
            return []
        scope_sql = f"AND p.id IN ({','.join('?' for _ in ids)})"
        params.extend(ids)

    dirty_rows = conn.execute(
        f"""
        SELECT p.id
        FROM papers p
        LEFT JOIN (
            SELECT paper_id, MAX(updated_at) AS max_kc_at
            FROM knowledge_chunks
            GROUP BY paper_id
        ) kc_agg ON kc_agg.paper_id = p.id
        WHERE (
            kc_agg.max_kc_at IS NULL
            OR p.updated_at > kc_agg.max_kc_at
            OR EXISTS (SELECT 1 FROM paper_files pf WHERE pf.paper_id = p.id AND pf.updated_at > kc_agg.max_kc_at)
            OR EXISTS (SELECT 1 FROM paper_sections ps WHERE ps.paper_id = p.id AND ps.updated_at > kc_agg.max_kc_at)
            OR EXISTS (SELECT 1 FROM annotations a WHERE a.paper_id = p.id AND a.updated_at > kc_agg.max_kc_at)
            OR EXISTS (SELECT 1 FROM reading_reports r WHERE r.paper_id = p.id AND r.updated_at > kc_agg.max_kc_at)
        )
        {scope_sql}
        ORDER BY p.id ASC
        """,
        params,
    ).fetchall()
    refreshed: list[int] = []
    for row in dirty_rows:
        pid = int(row["id"])
        _rebuild_knowledge_chunks(conn, paper_id=pid)
        refreshed.append(pid)
    ensure_knowledge_fts_synced(conn)
    return refreshed


def _should_auto_embed_paper(conn: Any) -> bool:
    if not _knowledge_mode_enabled(conn):
        return False
    settings = _normalize_embedding_settings(load_settings_with_secrets(conn, "embedding", DEFAULT_EMBEDDING_SETTINGS))
    if _embedding_configuration_error(settings) is not None:
        return False
    mode = str(settings.get("embeddingAutoIndex") or "local_only")
    if mode == "off":
        return False
    if mode == "always":
        return True
    return settings.get("embeddingProvider") in {"ollama", "local"}


async def _maybe_auto_embed_paper(paper_id: int, limit: int = 80) -> None:
    try:
        with connect() as conn:
            if not _should_auto_embed_paper(conn):
                return
            await _rebuild_knowledge_embeddings(conn, paper_id=paper_id, limit=limit)
    except Exception:
        pass


def _schedule_paper_knowledge_sync(
    conn: Any,
    paper_id: int,
    background_tasks: BackgroundTasks | None = None,
    *,
    sections_created: int = 0,
    rebuild_sections: bool = False,
) -> dict[str, Any]:
    if rebuild_sections:
        result = _refresh_paper_after_pdf(conn, paper_id)
    else:
        result = _refresh_paper_knowledge_chunks_if_enabled(conn, paper_id, sections_created=sections_created)
    if background_tasks is not None and _should_auto_embed_paper(conn):
        background_tasks.add_task(_maybe_auto_embed_paper, paper_id)
    return result


def _paper_ids_matching_library_scope(
    conn: Any,
    *,
    collection: str | None = None,
    tag: str | None = None,
) -> list[int]:
    clauses: list[str] = []
    params: list[Any] = []
    clean_collection = (collection or "").strip()
    clean_tag = (tag or "").strip()
    if clean_collection:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM paper_collections pc
                JOIN collections c ON c.id = pc.collection_id
                WHERE pc.paper_id = p.id AND LOWER(c.name) = LOWER(?)
            )
            """
        )
        params.append(clean_collection)
    if clean_tag:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM paper_tags pt
                JOIN tags t ON t.id = pt.tag_id
                WHERE pt.paper_id = p.id AND LOWER(t.name) = LOWER(?)
            )
            """
        )
        params.append(clean_tag)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(f"SELECT p.id FROM papers p {where_sql} ORDER BY p.id ASC", params).fetchall()
    return [int(r["id"]) for r in rows]


def _refresh_paper_knowledge_chunks_if_enabled(conn: Any, paper_id: int, sections_created: int = 0) -> dict[str, Any]:
    if not _knowledge_mode_enabled(conn):
        return {
            "paperId": paper_id,
            "enabled": False,
            "sections": sections_created,
            "chunks": 0,
            "status": None,
        }
    chunks = _rebuild_knowledge_chunks(conn, paper_id=paper_id)
    signature = _knowledge_source_signature(conn)
    _set_knowledge_chunks_signature(conn, signature)
    status = _knowledge_chunk_status(conn, paper_id=paper_id)
    return {
        "paperId": paper_id,
        "enabled": True,
        "sections": sections_created,
        "chunks": chunks,
        "status": status,
    }


def _load_paper_chunk_context_map(conn: Any, paper_id: int | None = None) -> dict[int, dict[str, Any]]:
    where = "WHERE id = ?" if paper_id is not None else ""
    params: tuple[Any, ...] = (paper_id,) if paper_id is not None else ()
    paper_rows = conn.execute(f"SELECT id, title, year FROM papers {where}", params).fetchall()
    ctx: dict[int, dict[str, Any]] = {
        int(r["id"]): {"title": r["title"] or "", "year": r["year"] or "", "sections": []}
        for r in paper_rows
    }
    sec_where, sec_params = _paper_filter_clause("ps", paper_id)
    sec_rows = conn.execute(
        f"SELECT paper_id, file_id, title, page_start, page_end FROM paper_sections ps {sec_where} ORDER BY ps.section_order, ps.id",
        sec_params,
    ).fetchall()
    for sr in sec_rows:
        pid = int(sr["paper_id"])
        if pid in ctx and sr["title"] and sr["title"] != "正文":
            ctx[pid]["sections"].append(
                {
                    "fileId": sr["file_id"],
                    "title": str(sr["title"]),
                    "pageStart": sr["page_start"],
                    "pageEnd": sr["page_end"],
                }
            )
    return ctx


def _section_title_for_page(sections: list[dict[str, Any]], file_id: int | None, page_num: int | None) -> str | None:
    if not sections or not page_num:
        return None
    best: str | None = None
    for sec in sections:
        if file_id and sec.get("fileId") and int(sec["fileId"]) != int(file_id):
            continue
        p_start = sec.get("pageStart")
        p_end = sec.get("pageEnd") or p_start
        if p_start is None:
            continue
        if int(p_start) <= int(page_num) <= int(p_end):
            best = str(sec["title"])
    return best


def _rebuild_knowledge_chunks(conn: Any, paper_id: int | None = None) -> int:
    where_sql = "WHERE paper_id = ?" if paper_id is not None else ""
    where_params: tuple[Any, ...] = (paper_id,) if paper_id is not None else ()
    existing_rows = conn.execute(
        f"SELECT id, paper_id, source_type, source_id, chunk_index FROM knowledge_chunks {where_sql}",
        where_params,
    ).fetchall()
    existing_keys = {
        (int(r["paper_id"]), str(r["source_type"]), int(r["source_id"]), int(r["chunk_index"])): int(r["id"])
        for r in existing_rows
    }
    paper_ctx = _load_paper_chunk_context_map(conn, paper_id=paper_id)
    seen_keys: set[tuple[int, str, int, int]] = set()
    total = 0
    total += _build_metadata_chunks(conn, paper_id, seen_keys=seen_keys, paper_ctx=paper_ctx)
    total += _build_text_chunks(conn, paper_id, seen_keys=seen_keys, paper_ctx=paper_ctx)
    total += _build_section_chunks(conn, paper_id, seen_keys=seen_keys, paper_ctx=paper_ctx)
    total += _build_annotation_chunks(conn, paper_id, seen_keys=seen_keys, paper_ctx=paper_ctx)
    total += _build_report_chunks(conn, paper_id, seen_keys=seen_keys, paper_ctx=paper_ctx)

    orphan_ids = [cid for key, cid in existing_keys.items() if key not in seen_keys]
    for offset in range(0, len(orphan_ids), 400):
        batch = orphan_ids[offset : offset + 400]
        placeholders = ",".join("?" for _ in batch)
        conn.execute(f"DELETE FROM knowledge_chunks WHERE id IN ({placeholders})", batch)
    sync_knowledge_fts_paper(conn, paper_id=paper_id)
    return total


def _paper_filter_clause(alias: str, paper_id: int | None) -> tuple[str, tuple[Any, ...]]:
    if paper_id is None:
        return "", ()
    return f"WHERE {alias}.paper_id = ?", (paper_id,)


def _build_metadata_chunks(
    conn: Any,
    paper_id: int | None = None,
    *,
    seen_keys: set[tuple[int, str, int, int]] | None = None,
    paper_ctx: dict[int, dict[str, Any]] | None = None,
) -> int:
    where = "WHERE p.id = ?" if paper_id is not None else ""
    params: tuple[Any, ...] = (paper_id,) if paper_id is not None else ()
    rows = conn.execute(f"SELECT p.* FROM papers p {where} ORDER BY p.id", params).fetchall()
    total = 0
    for row in rows:
        paper = _paper_summary(conn, row)
        content = _paper_metadata_search_text(paper)
        header = build_contextual_header(
            paper_title=paper.get("title"),
            year=paper.get("year"),
            source_type="metadata",
        )
        if _insert_knowledge_chunk(
            conn,
            paper_id=int(paper["id"]),
            source_type="metadata",
            source_id=int(paper["id"]),
            chunk_index=0,
            title=paper.get("title") or "Metadata",
            content=content,
            search_text=compose_search_text(header, content),
            metadata={
                "authors": paper.get("authors") or [],
                "tags": paper.get("tags") or [],
                "collections": paper.get("collections") or [],
                "doi": paper.get("doi"),
                "arxivId": paper.get("arxiv_id"),
                "venue": paper.get("venue"),
                "year": paper.get("year"),
                "readStatus": paper.get("read_status"),
                "source": paper.get("source"),
            },
            source_updated_at=paper.get("updated_at"),
            seen_keys=seen_keys,
        ):
            total += 1
    return total


def _build_text_chunks(
    conn: Any,
    paper_id: int | None = None,
    *,
    seen_keys: set[tuple[int, str, int, int]] | None = None,
    paper_ctx: dict[int, dict[str, Any]] | None = None,
) -> int:
    where, params = _paper_filter_clause("pf", paper_id)
    rows = conn.execute(
        f"""
        SELECT pf.*
        FROM paper_files pf
        {where}
        ORDER BY pf.paper_id, pf.id
        """,
        params,
    ).fetchall()
    total = 0
    for row in rows:
        data = row_to_dict(row)
        parsed_text = str(data.get("parsed_text") or "")
        if not parsed_text.strip():
            continue
        pid = int(data["paper_id"])
        p_info = (paper_ctx or {}).get(pid, {})
        file_name = data.get("original_name") or Path(data.get("path") or "").name or "PDF text"
        chunks = split_knowledge_text_page_aware(
            parsed_text,
            data.get("page_count"),
            max_chars=KNOWLEDGE_CHUNK_SIZE,
            overlap=KNOWLEDGE_CHUNK_OVERLAP,
        )
        for chunk_index, chunk in enumerate(chunks):
            page_start = chunk.get("pageStart")
            page_end = chunk.get("pageEnd") or page_start
            section_title = _section_title_for_page(p_info.get("sections") or [], data.get("id"), page_start)
            header = build_contextual_header(
                paper_title=p_info.get("title"),
                year=p_info.get("year"),
                section_title=section_title,
                source_type="text",
                page_start=page_start,
                page_end=page_end,
            )
            if _insert_knowledge_chunk(
                conn,
                paper_id=pid,
                source_type="text",
                source_id=int(data["id"]),
                chunk_index=chunk_index,
                file_id=data.get("id"),
                page_number=page_start,
                page_end=page_end,
                section_title=section_title,
                title=file_name,
                content=chunk["content"],
                search_text=compose_search_text(header, chunk["content"]),
                metadata={
                    "fileName": file_name,
                    "path": data.get("path"),
                    "pageCount": data.get("page_count"),
                    "pageEnd": page_end,
                    "sectionTitle": section_title,
                    "parseStatus": data.get("parse_status"),
                    "startChar": chunk["start"],
                    "endChar": chunk["end"],
                    "source": data.get("source"),
                },
                source_updated_at=data.get("updated_at"),
                seen_keys=seen_keys,
            ):
                total += 1
    return total


def _build_section_chunks(
    conn: Any,
    paper_id: int | None = None,
    *,
    seen_keys: set[tuple[int, str, int, int]] | None = None,
    paper_ctx: dict[int, dict[str, Any]] | None = None,
) -> int:
    where, params = _paper_filter_clause("ps", paper_id)
    rows = conn.execute(
        f"""
        SELECT ps.*, pf.original_name AS file_name, pf.path AS file_path
        FROM paper_sections ps
        LEFT JOIN paper_files pf ON pf.id = ps.file_id
        {where}
        ORDER BY ps.paper_id, ps.section_order, ps.id
        """,
        params,
    ).fetchall()
    total = 0
    for row in rows:
        data = row_to_dict(row)
        pid = int(data["paper_id"])
        p_info = (paper_ctx or {}).get(pid, {})
        title = data.get("title") or "Paper section"
        body = str(data.get("text") or "").strip()
        content = f"{title}\n\n{body}" if body else title
        chunks = _split_knowledge_text(content, KNOWLEDGE_CHUNK_SIZE, KNOWLEDGE_CHUNK_OVERLAP)
        for chunk_index, chunk in enumerate(chunks):
            header = build_contextual_header(
                paper_title=p_info.get("title"),
                year=p_info.get("year"),
                section_title=title,
                source_type="section",
                page_start=data.get("page_start"),
                page_end=data.get("page_end"),
            )
            if _insert_knowledge_chunk(
                conn,
                paper_id=pid,
                source_type="section",
                source_id=int(data["id"]),
                chunk_index=chunk_index,
                file_id=data.get("file_id"),
                page_number=data.get("page_start"),
                page_end=data.get("page_end"),
                section_title=title,
                title=title,
                content=chunk["content"],
                search_text=compose_search_text(header, chunk["content"]),
                metadata={
                    "fileName": data.get("file_name") or Path(data.get("file_path") or "").name,
                    "pageStart": data.get("page_start"),
                    "pageEnd": data.get("page_end"),
                    "sectionTitle": title,
                    "level": data.get("level"),
                    "order": data.get("section_order"),
                    "source": data.get("source"),
                    "startChar": chunk["start"],
                    "endChar": chunk["end"],
                },
                source_updated_at=data.get("updated_at"),
                seen_keys=seen_keys,
            ):
                total += 1
    return total


def _build_annotation_chunks(
    conn: Any,
    paper_id: int | None = None,
    *,
    seen_keys: set[tuple[int, str, int, int]] | None = None,
    paper_ctx: dict[int, dict[str, Any]] | None = None,
) -> int:
    where, params = _paper_filter_clause("a", paper_id)
    rows = conn.execute(f"SELECT a.* FROM annotations a {where} ORDER BY a.paper_id, a.id", params).fetchall()
    total = 0
    for row in rows:
        data = _annotation(row)
        pid = int(data["paper_id"])
        p_info = (paper_ctx or {}).get(pid, {})
        content = _annotation_chunk_content(data)
        page_number = data.get("page_number") or _annotation_page_from_position(data.get("position"))
        header = build_contextual_header(
            paper_title=p_info.get("title"),
            year=p_info.get("year"),
            source_type="annotation",
            page_start=page_number,
        )
        if _insert_knowledge_chunk(
            conn,
            paper_id=pid,
            source_type="annotation",
            source_id=int(data["id"]),
            chunk_index=0,
            file_id=data.get("file_id"),
            page_number=page_number,
            page_end=page_number,
            title="Annotation",
            content=content,
            search_text=compose_search_text(header, content),
            metadata={
                "color": data.get("color"),
                "position": data.get("position"),
                "source": data.get("source"),
                "externalKey": data.get("external_key"),
            },
            source_updated_at=data.get("updated_at"),
            seen_keys=seen_keys,
        ):
            total += 1
    return total


def _build_report_chunks(
    conn: Any,
    paper_id: int | None = None,
    *,
    seen_keys: set[tuple[int, str, int, int]] | None = None,
    paper_ctx: dict[int, dict[str, Any]] | None = None,
) -> int:
    where, params = _paper_filter_clause("r", paper_id)
    rows = conn.execute(f"SELECT r.* FROM reading_reports r {where} ORDER BY r.paper_id, r.id", params).fetchall()
    total = 0
    for row in rows:
        data = row_to_dict(row)
        pid = int(data["paper_id"])
        p_info = (paper_ctx or {}).get(pid, {})
        title = _report_kind_label(data.get("kind"))
        chunks = _split_knowledge_text(data.get("content") or "", KNOWLEDGE_CHUNK_SIZE, KNOWLEDGE_CHUNK_OVERLAP)
        for chunk_index, chunk in enumerate(chunks):
            header = build_contextual_header(
                paper_title=p_info.get("title"),
                year=p_info.get("year"),
                section_title=title,
                source_type="report",
            )
            if _insert_knowledge_chunk(
                conn,
                paper_id=pid,
                source_type="report",
                source_id=int(data["id"]),
                chunk_index=chunk_index,
                title=title,
                content=chunk["content"],
                search_text=compose_search_text(header, chunk["content"]),
                metadata={
                    "kind": data.get("kind"),
                    "status": data.get("status"),
                    "provider": data.get("provider"),
                    "model": data.get("model"),
                    "finalizedAt": data.get("finalized_at"),
                    "startChar": chunk["start"],
                    "endChar": chunk["end"],
                },
                source_updated_at=data.get("updated_at"),
                seen_keys=seen_keys,
            ):
                total += 1
    return total


def _insert_knowledge_chunk(
    conn: Any,
    *,
    paper_id: int,
    source_type: str,
    source_id: int,
    chunk_index: int,
    title: str,
    content: str,
    search_text: str | None = None,
    file_id: int | None = None,
    page_number: int | None = None,
    page_end: int | None = None,
    section_title: str | None = None,
    metadata: dict[str, Any] | None = None,
    source_updated_at: str | None = None,
    seen_keys: set[tuple[int, str, int, int]] | None = None,
) -> bool:
    normalized = _normalize_chunk_content(content)
    if not normalized:
        return False
    effective_search_text = (search_text or "").strip() or normalized
    if seen_keys is not None:
        seen_keys.add((paper_id, source_type, source_id, chunk_index))
    now = now_iso()
    conn.execute(
        """
        INSERT INTO knowledge_chunks(
            paper_id, source_type, source_id, chunk_index, file_id, page_number, page_end, section_title,
            title, content, search_text, content_hash, metadata_json, source_updated_at, created_at, updated_at
        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(paper_id, source_type, source_id, chunk_index) DO UPDATE SET
            file_id = excluded.file_id,
            page_number = excluded.page_number,
            page_end = excluded.page_end,
            section_title = excluded.section_title,
            title = excluded.title,
            content = excluded.content,
            search_text = excluded.search_text,
            content_hash = excluded.content_hash,
            metadata_json = excluded.metadata_json,
            source_updated_at = excluded.source_updated_at,
            updated_at = excluded.updated_at
        """,
        (
            paper_id,
            source_type,
            source_id,
            chunk_index,
            file_id,
            page_number,
            page_end,
            section_title,
            title or "",
            normalized,
            effective_search_text,
            hashlib.sha256(effective_search_text.encode("utf-8")).hexdigest(),
            json_dump(metadata or {}),
            source_updated_at,
            now,
            now,
        ),
    )
    return True


def _annotation_chunk_content(annotation: dict[str, Any]) -> str:
    parts = []
    if annotation.get("text"):
        parts.append(f"Text: {annotation['text']}")
    if annotation.get("translation"):
        parts.append(f"Translation: {annotation['translation']}")
    if annotation.get("note"):
        parts.append(f"Note: {annotation['note']}")
    return "\n".join(parts)


def _split_knowledge_text(text: str, max_chars: int = KNOWLEDGE_CHUNK_SIZE, overlap: int = KNOWLEDGE_CHUNK_OVERLAP) -> list[dict[str, Any]]:
    return split_knowledge_text(text, max_chars=max_chars, overlap=overlap)


def _normalize_chunk_content(text: Any) -> str:
    return normalize_chunk_content(text)


def _estimate_chunk_page(start_char: int, total_chars: int, page_count: Any) -> int | None:
    return estimate_chunk_page(start_char, total_chars, page_count)


def _paper_metadata_search_text(paper: dict[str, Any]) -> str:
    return "\n".join(
        str(value or "")
        for value in [
            paper.get("title"),
            ", ".join(author.get("name", "") for author in paper.get("authors", []) if author.get("name")),
            paper.get("venue"),
            paper.get("year"),
            paper.get("doi"),
            paper.get("arxiv_id"),
            paper.get("abstract"),
            ", ".join(paper.get("tags") or []),
            ", ".join(paper.get("collections") or []),
            paper.get("source"),
        ]
    )


def _metadata_field_bonus(paper: dict[str, Any], query: str) -> int:
    lowered = query.casefold()
    title = str(paper.get("title") or "").casefold()
    if title == lowered:
        return 8
    if lowered in title:
        return 4
    authors = " ".join(author.get("name", "") for author in paper.get("authors", []) if author.get("name")).casefold()
    return 2 if lowered in authors else 0


def _report_kind_label(kind: str | None) -> str:
    if kind == "pre_read":
        return "Pre-read card"
    if kind == "reading_report":
        return "Reading report"
    return kind or "Report"


def knowledge_chunk_type_label(value: str) -> str:
    labels = {
        "metadata": "元数据",
        "text": "PDF 正文",
        "section": "论文结构",
        "annotation": "批注",
        "report": "阅读报告",
    }
    return labels.get(value, value or "未知来源")


def _search_paper_context(paper: dict[str, Any], query: str, scope: str, limit: int) -> list[dict[str, Any]]:
    lowered = query.casefold()
    results: list[dict[str, Any]] = []

    if scope in {"all", "metadata"}:
        metadata_text = "\n".join(
            str(value or "")
            for value in [
                paper.get("title"),
                ", ".join(author.get("name", "") for author in paper.get("authors", []) if author.get("name")),
                paper.get("venue"),
                paper.get("year"),
                paper.get("doi"),
                paper.get("arxiv_id"),
                paper.get("abstract"),
                ", ".join(paper.get("tags") or []),
                ", ".join(paper.get("collections") or []),
            ]
        )
        score = _search_context_score(metadata_text, lowered)
        if score > 0:
            results.append(
                {
                    "type": "metadata",
                    "title": "论文元数据与摘要",
                    "snippet": _context_snippet(metadata_text, query),
                    "score": score + 2,
                }
            )

    if scope in {"all", "text"}:
        for file in paper.get("files") or []:
            text = file.get("parsed_text") or ""
            score = _search_context_score(text, lowered)
            if score <= 0:
                continue
            results.append(
                {
                    "type": "text",
                    "title": file.get("original_name") or Path(file.get("path") or "").name or "PDF 正文",
                    "snippet": _context_snippet(text, query),
                    "fileId": file.get("id"),
                    "fileName": file.get("original_name") or Path(file.get("path") or "").name,
                    "score": score,
                }
            )

    if scope in {"all", "sections"}:
        for section in paper.get("sections") or []:
            text = "\n".join(str(value or "") for value in [section.get("title"), section.get("text"), section.get("fileName")])
            score = _search_context_score(text, lowered)
            if score <= 0:
                continue
            if str(section.get("title") or "").casefold().find(lowered) >= 0:
                score += 2
            results.append(
                {
                    "type": "section",
                    "title": section.get("title") or "论文结构章节",
                    "snippet": _context_snippet(text, query),
                    "sectionId": section.get("id"),
                    "fileId": section.get("fileId"),
                    "fileName": section.get("fileName"),
                    "pageNumber": section.get("pageStart"),
                    "source": section.get("source") or "section",
                    "score": score + 1,
                }
            )

    if scope in {"all", "annotations"}:
        for annotation in paper.get("annotations") or []:
            text = "\n".join(
                str(value or "")
                for value in [
                    annotation.get("text"),
                    annotation.get("translation"),
                    annotation.get("note"),
                    annotation.get("source"),
                ]
            )
            score = _search_context_score(text, lowered)
            if score <= 0:
                continue
            results.append(
                {
                    "type": "annotation",
                    "title": "用户批注",
                    "snippet": _context_snippet(text, query),
                    "annotationId": annotation.get("id"),
                    "pageNumber": annotation.get("page_number") or _annotation_page_from_position(annotation.get("position")),
                    "source": annotation.get("source"),
                    "score": score + 1,
                }
            )

    if scope in {"all", "reports"}:
        for kind, report in (paper.get("reports") or {}).items():
            text = report.get("content") or ""
            score = _search_context_score(text, lowered)
            if score <= 0:
                continue
            results.append(
                {
                    "type": "report",
                    "title": _report_kind_label(kind),
                    "snippet": _context_snippet(text, query),
                    "reportKind": kind,
                    "source": report.get("provider") or "report",
                    "score": score + 1,
                }
            )

    return sorted(results, key=lambda item: (-int(item.get("score") or 0), str(item.get("title") or "")))[:limit]


_CONTEXT_QUERY_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "is", "it", "of", "on", "or", "our", "that", "the", "this", "to", "via", "we", "with",
}


def _extract_context_query_tokens(lowered_query: str) -> list[str]:
    raw_tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[a-z0-9][a-z0-9_-]{1,}", lowered_query or "")
    seen: set[str] = set()
    tokens: list[str] = []
    for tok in raw_tokens:
        if tok in _CONTEXT_QUERY_STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        tokens.append(tok)
    return tokens


def _search_context_score(text: str, lowered_query: str) -> int:
    if not text or not lowered_query:
        return 0
    lowered_text = text.casefold()
    exact = lowered_text.count(lowered_query)
    if exact > 0:
        return exact * 5 + 10
    tokens = _extract_context_query_tokens(lowered_query)
    if not tokens:
        return 0
    matched_distinct = 0
    total_hits = 0
    for tok in tokens:
        hits = lowered_text.count(tok)
        if hits > 0:
            matched_distinct += 1
            total_hits += min(hits, 5)
    min_required = 1 if len(tokens) == 1 else (max(2, (len(tokens) + 1) // 2) if len(tokens) <= 4 else 2)
    if matched_distinct < min_required:
        return 0
    return matched_distinct * 3 + total_hits


def _context_match_score(text: str, lowered_query: str) -> int:
    if not text or not lowered_query:
        return 0
    return text.casefold().count(lowered_query)


def _context_snippet(text: str, query: str, radius: int = 180) -> str:
    compact = re.sub(r"\s+", " ", text or "").strip()
    if not compact:
        return ""
    lowered_compact = compact.casefold()
    lowered_query = (query or "").casefold()
    index = lowered_compact.find(lowered_query) if lowered_query else -1
    match_len = len(query or "")
    if index < 0 and lowered_query:
        for tok in _extract_context_query_tokens(lowered_query):
            pos = lowered_compact.find(tok)
            if pos >= 0:
                index = pos
                match_len = len(tok)
                break
    if index < 0:
        return compact[: radius * 2].strip()
    start = max(0, index - radius)
    end = min(len(compact), index + match_len + radius)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(compact) else ""
    return f"{prefix}{compact[start:end].strip()}{suffix}"


SECTION_TITLE_RE = re.compile(
    r"^\s*(?:(?:\d+|[IVXLC]+)\.?\s+)?("
    r"abstract|introduction|background|related\s+work|method|methods|methodology|approach|"
    r"model|models|experiment|experiments|evaluation|results|discussion|analysis|"
    r"conclusion|conclusions|limitations|future\s+work|references|acknowledg(?:e)?ments?"
    r")\s*$",
    re.I,
)


def _extract_sections_from_text(text: str, page_count: int | None = None) -> list[dict[str, Any]]:
    return extract_sections_enhanced(text, page_count=page_count)


def _normalize_section_title(line: str) -> str | None:
    text = re.sub(r"\s+", " ", str(line or "")).strip()
    if len(text) > 90:
        return None
    match = SECTION_TITLE_RE.match(text)
    if not match:
        return None
    keyword = match.group(1)
    return " ".join(part.capitalize() for part in keyword.split())


def _estimate_section_page(line_index: int, total_lines: int, page_count: int | None) -> int | None:
    if not page_count or page_count <= 0:
        return None
    return max(1, min(int(page_count), int(line_index / max(1, total_lines) * int(page_count)) + 1))


def _section_text(text: str, limit: int = 16_000) -> str:
    compact = re.sub(r"\n{3,}", "\n\n", str(text or "").strip())
    return compact[:limit].strip()


def _render_report_template(template: str, paper: dict[str, Any], max_chars: int, include_annotations: bool) -> str:
    paper_context = _paper_context(paper, max_chars=max_chars)
    wants_annotations = include_annotations or "{annotation_evidence}" in template
    annotation_evidence = _annotation_evidence_context(paper.get("annotations") or []) if wants_annotations else ""

    content = template.replace("{paper_context}", paper_context).replace("{annotation_evidence}", annotation_evidence)
    if "{paper_context}" not in template:
        content = f"{content.rstrip()}\n\n{paper_context}"
    if include_annotations and "{annotation_evidence}" not in template:
        content = f"{content.rstrip()}\n\n{annotation_evidence}"
    return content.strip()


def _paper_context(paper: dict[str, Any], max_chars: int) -> str:
    authors = ", ".join(a.get("name", "") for a in paper.get("authors", []) if a.get("name"))
    files = paper.get("files") or []
    sections = paper.get("sections") or []
    parsed = "\n\n".join((item.get("parsed_text") or "") for item in files)
    file_summaries = ", ".join(
        f"{item.get('original_name') or Path(item.get('path') or '').name or 'PDF'}({item.get('parse_status') or 'unknown'})"
        for item in files[:6]
    )
    section_context = _paper_sections_context(sections, max_chars=max(2_000, max_chars // 3))
    remaining_chars = max(2_000, max_chars - len(section_context))
    return (
        "## 论文资料\n"
        f"标题：{paper.get('title')}\n"
        f"作者：{authors or '未知'}\n"
        f"年份：{paper.get('year') or ''}\n"
        f"发表 venue：{paper.get('venue') or ''}\n"
        f"DOI：{paper.get('doi') or ''}\n"
        f"arXiv：{paper.get('arxiv_id') or ''}\n"
        f"来源：{paper.get('source') or ''}\n"
        f"标签：{', '.join(paper.get('tags') or []) or ''}\n"
        f"集合：{', '.join(paper.get('collections') or []) or ''}\n"
        f"PDF 文件：{file_summaries or '无'}\n"
        f"摘要：{paper.get('abstract') or '材料不足'}\n\n"
        f"{section_context}\n\n"
        f"## 论文正文摘录\n{parsed[:remaining_chars] or '材料不足：尚未解析到 PDF 正文。'}"
    )


def _paper_sections_context(sections: list[dict[str, Any]], max_chars: int) -> str:
    if not sections:
        return "## 论文结构章节\n材料不足：尚未解析论文结构。"
    lines = ["## 论文结构章节"]
    used = 0
    for section in sections[:40]:
        title = section.get("title") or "未命名章节"
        page = section.get("pageStart")
        file_name = section.get("fileName") or "PDF"
        text = re.sub(r"\s+", " ", str(section.get("text") or "")).strip()
        snippet = text[:900]
        line = f"- {title}（{file_name}；页码：{page or '未知'}）：{snippet or '暂无正文片段'}"
        if used + len(line) > max_chars and len(lines) > 1:
            lines.append(f"其余 {len(sections) - len(lines) + 1} 个章节未纳入本次上下文。")
            break
        lines.append(line)
        used += len(line)
    return "\n".join(lines)


def _annotation_evidence_context(annotations: list[dict[str, Any]], limit: int = 80) -> str:
    if not annotations:
        return "## 用户批注证据\n材料不足：暂无用户批注。"
    lines = ["## 用户批注证据"]
    for index, annotation in enumerate(annotations[:limit], start=1):
        page = annotation.get("page_number") or _annotation_page_from_position(annotation.get("position"))
        parts = [f"{index}. 页码：{page or '未知'}", f"原文：{annotation.get('text') or ''}"]
        if annotation.get("translation"):
            parts.append(f"翻译：{annotation['translation']}")
        if annotation.get("note"):
            parts.append(f"用户笔记：{annotation['note']}")
        parts.append(f"来源：{annotation.get('source') or 'local'}")
        lines.append("；".join(parts))
    if len(annotations) > limit:
        lines.append(f"其余 {len(annotations) - limit} 条批注未纳入本次生成。")
    return "\n".join(lines)


def _annotation_page_from_position(position: Any) -> int | None:
    if not isinstance(position, dict):
        return None
    for key in ("pageNumber", "page"):
        if isinstance(position.get(key), int):
            return position[key]
    if isinstance(position.get("pageIndex"), int):
        return position["pageIndex"] + 1
    return None


def _paper_to_bibtex(row: Any) -> str:
    data = row_to_dict(row)
    authors = json_load(data.get("authors_json"), [])
    key = (data.get("zotero_key") or data.get("doi") or f"paper{data['id']}").replace("/", "_").replace(" ", "_")
    author_text = " and ".join(a.get("name", "") for a in authors if a.get("name"))
    fields = {
        "title": data.get("title"),
        "author": author_text,
        "year": data.get("year"),
        "doi": data.get("doi"),
        "journal": data.get("venue"),
    }
    body = "\n".join(f"  {name} = {{{value}}}," for name, value in fields.items() if value)
    return f"@article{{{key},\n{body}\n}}"


def _paper_to_ris(row: Any) -> str:
    data = row_to_dict(row)
    authors = json_load(data.get("authors_json"), [])
    lines = ["TY  - JOUR", f"TI  - {data.get('title') or ''}"]
    for author in authors:
        if author.get("name"):
            lines.append(f"AU  - {author['name']}")
    if data.get("year"):
        lines.append(f"PY  - {data['year']}")
    if data.get("doi"):
        lines.append(f"DO  - {data['doi']}")
    if data.get("venue"):
        lines.append(f"JO  - {data['venue']}")
    if data.get("abstract"):
        lines.append(f"AB  - {data['abstract']}")
    lines.append("ER  -")
    return "\n".join(lines) + "\n"


def _paper_to_csl(row: Any) -> dict[str, Any]:
    data = row_to_dict(row)
    authors = json_load(data.get("authors_json"), [])
    record: dict[str, Any] = {
        "id": data.get("zotero_key") or data.get("doi") or f"paper-{data['id']}",
        "type": "article-journal",
        "title": data.get("title"),
    }
    if authors:
        record["author"] = [{"literal": author["name"]} for author in authors if author.get("name")]
    if data.get("year"):
        record["issued"] = {"date-parts": [[int(data["year"])]]}
    if data.get("doi"):
        record["DOI"] = data["doi"]
    if data.get("venue"):
        record["container-title"] = data["venue"]
    if data.get("abstract"):
        record["abstract"] = data["abstract"]
    return record


def _paper_full_markdown(paper: dict[str, Any]) -> str:
    authors = ", ".join(author.get("name", "") for author in paper.get("authors", []) if author.get("name")) or "未知"
    tags = ", ".join(paper.get("tags") or []) or "无"
    collections = ", ".join(paper.get("collections") or []) or "无"
    files = paper.get("files") or []
    annotations = sorted(
        paper.get("annotations") or [],
        key=lambda item: (_annotation_sort_page(item), item.get("created_at") or ""),
    )
    reports = paper.get("reports") or {}
    lines = [
        f"# {_markdown_text(paper.get('title') or '未命名论文')}",
        "",
        "> 由艾瑞德（AiReadLab）导出的单篇完整阅读归档。",
        "",
        "## 基础信息",
        "",
        "| 字段 | 内容 |",
        "| --- | --- |",
        f"| 标题 | {_markdown_table_cell(paper.get('title'))} |",
        f"| 作者 | {_markdown_table_cell(authors)} |",
        f"| 年份 | {_markdown_table_cell(paper.get('year'))} |",
        f"| Venue | {_markdown_table_cell(paper.get('venue'))} |",
        f"| DOI | {_markdown_table_cell(paper.get('doi'))} |",
        f"| arXiv | {_markdown_table_cell(paper.get('arxiv_id'))} |",
        f"| 来源 | {_markdown_table_cell(paper.get('source'))} |",
        f"| Zotero Key | {_markdown_table_cell(paper.get('zotero_key'))} |",
        f"| 阅读状态 | {_markdown_table_cell(paper.get('read_status'))} |",
        f"| 标签 | {_markdown_table_cell(tags)} |",
        f"| 集合 | {_markdown_table_cell(collections)} |",
        f"| 导出时间 | {_markdown_table_cell(now_iso())} |",
        "",
        "## PDF 文件",
        "",
    ]
    if files:
        for file in files:
            lines.append(
                f"- {_markdown_text(file.get('original_name') or Path(file.get('path') or '').name or 'PDF')}"
                f"（页数：{file.get('page_count') or '未知'}；解析状态：{file.get('parse_status') or 'unknown'}；来源：{file.get('source') or 'local'}）"
            )
            if file.get("path"):
                lines.append(f"  - 路径：`{_markdown_text(file.get('path'))}`")
    else:
        lines.append("- 暂无 PDF 文件。")
    lines.extend(
        [
            "",
            "## 摘要",
            "",
            _markdown_text(paper.get("abstract") or "暂无摘要。"),
            "",
            "## 批注与笔记",
            "",
        ]
    )
    if annotations:
        for index, annotation in enumerate(annotations, start=1):
            page = annotation.get("page_number") or _annotation_page_from_position(annotation.get("position")) or "未知"
            lines.extend(
                [
                    f"### 批注 {index} · 第 {page} 页",
                    "",
                    f"- 来源：{_markdown_text(annotation.get('source') or 'local')}",
                    f"- 颜色：`{_markdown_text(annotation.get('color') or '')}`",
                    f"- 创建时间：{_markdown_text(annotation.get('created_at') or '')}",
                    f"- 更新时间：{_markdown_text(annotation.get('updated_at') or '')}",
                    "",
                    "**原文**",
                    "",
                    _markdown_quote(annotation.get("text") or ""),
                    "",
                ]
            )
            if annotation.get("translation"):
                lines.extend(["**翻译**", "", _markdown_text(annotation["translation"]), ""])
            if annotation.get("note"):
                lines.extend(["**我的笔记**", "", _markdown_text(annotation["note"]), ""])
    else:
        lines.append("暂无批注。")
    lines.extend(["", "## 预读卡片", ""])
    lines.extend(_report_markdown_section(reports.get("pre_read")))
    lines.extend(["", "## 阅读报告", ""])
    lines.extend(_report_markdown_section(reports.get("reading_report")))
    return "\n".join(lines).strip() + "\n"


def _report_markdown_section(report: dict[str, Any] | None) -> list[str]:
    if not report:
        return ["暂无内容。"]
    status = "最终稿" if report.get("status") == "final" else "草稿"
    provider = report.get("provider") or "unknown"
    model = report.get("model")
    source = f"{provider} / {model}" if model else provider
    meta = [
        f"> 状态：{status}；来源：{source}；更新时间：{report.get('updated_at') or ''}",
        "",
    ]
    return meta + [_markdown_text(report.get("content") or "暂无内容。")]


def _annotation_sort_page(annotation: dict[str, Any]) -> int:
    page = annotation.get("page_number") or _annotation_page_from_position(annotation.get("position"))
    return page if isinstance(page, int) and page > 0 else 999999


def _markdown_table_cell(value: Any) -> str:
    text = _markdown_text(value or "")
    return text.replace("|", "\\|").replace("\n", "<br>")


def _markdown_text(value: Any) -> str:
    return str(value or "").strip()


def _markdown_quote(value: Any) -> str:
    text = _markdown_text(value)
    if not text:
        return "> "
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())


def _safe_export_filename(value: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value).strip(" ._")
    return name[:160] or "paper-export.md"


def _parse_metadata_records(fmt: str, content: str) -> list[dict[str, Any]]:
    if fmt == "csl-json":
        data = json.loads(content)
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise ValueError("CSL JSON must be an object or array")
        return [_record_from_csl(item) for item in data if isinstance(item, dict)]
    if fmt == "ris":
        return _parse_ris(content)
    return _parse_bibtex(content)


def _record_from_csl(item: dict[str, Any]) -> dict[str, Any]:
    authors = []
    for author in item.get("author") or []:
        if not isinstance(author, dict):
            continue
        name = " ".join(part for part in [author.get("given"), author.get("family"), author.get("literal")] if part)
        if name:
            authors.append({"name": name, "role": "author"})
    date_parts = (((item.get("issued") or {}).get("date-parts") or [[None]])[0] or [None])
    year = str(date_parts[0]) if date_parts and date_parts[0] else None
    title = item.get("title") or item.get("shortTitle") or item.get("id") or "Untitled Metadata Item"
    return {
        "title": title,
        "authors": authors,
        "year": year,
        "doi": item.get("DOI") or item.get("doi"),
        "venue": item.get("container-title"),
        "abstract": item.get("abstract"),
    }


def _parse_ris(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    authors: list[dict[str, str]] = []
    for raw_line in content.splitlines():
        if len(raw_line) < 6 or " - " not in raw_line[:6]:
            continue
        tag, value = raw_line[:2], raw_line[6:].strip()
        if tag == "TY":
            current, authors = {}, []
        elif tag in {"TI", "T1"}:
            current["title"] = value
        elif tag == "AU":
            authors.append({"name": value, "role": "author"})
        elif tag in {"PY", "Y1"}:
            current["year"] = _first_year(value)
        elif tag == "DO":
            current["doi"] = value
        elif tag in {"JO", "JF", "T2"}:
            current["venue"] = value
        elif tag == "AB":
            current["abstract"] = value
        elif tag == "ER":
            if current.get("title"):
                current["authors"] = authors
                records.append(current)
            current, authors = {}, []
    if current.get("title"):
        current["authors"] = authors
        records.append(current)
    return records


def _parse_bibtex(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for match in re.finditer(r"@\w+\s*\{\s*[^,]+,(.*?)(?=\n\s*@|\Z)", content, flags=re.S):
        body = match.group(1)
        fields = {name.lower(): value.strip() for name, value in _bibtex_fields(body)}
        title = _clean_bibtex(fields.get("title")) or "Untitled BibTeX Item"
        authors = [
            {"name": _clean_bibtex(author), "role": "author"}
            for author in (_clean_bibtex(fields.get("author")) or "").split(" and ")
            if author.strip()
        ]
        records.append(
            {
                "title": title,
                "authors": authors,
                "year": _first_year(_clean_bibtex(fields.get("year"))),
                "doi": _clean_bibtex(fields.get("doi")),
                "venue": _clean_bibtex(fields.get("journal") or fields.get("booktitle")),
                "abstract": _clean_bibtex(fields.get("abstract")),
            }
        )
    return records


def _bibtex_fields(body: str) -> list[tuple[str, str]]:
    pattern = re.compile(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)", re.S)
    return [(match.group(1), match.group(2)) for match in pattern.finditer(body)]


def _clean_bibtex(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip().strip(",").strip()
    if (text.startswith("{") and text.endswith("}")) or (text.startswith('"') and text.endswith('"')):
        text = text[1:-1]
    return re.sub(r"\s+", " ", text.replace("{", "").replace("}", "")).strip() or None


def _first_year(value: str | None) -> str | None:
    if not value:
        return None
    match = re.search(r"(19|20)\d{2}", value)
    return match.group(0) if match else None


from .agent.router import router as agent_router  # noqa: E402

app.include_router(agent_router)
