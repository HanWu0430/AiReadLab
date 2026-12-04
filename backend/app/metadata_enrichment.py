from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import quote

import httpx


class MetadataEnrichmentError(RuntimeError):
    pass


def metadata_seed_from_identifier(value: str) -> dict[str, Any]:
    text = _compact_text(value)
    if not text:
        raise MetadataEnrichmentError("请输入 DOI、arXiv ID 或论文链接。")
    doi_match = re.search(r"(10\.\d{4,9}/[^\s]+)", text, flags=re.I)
    arxiv_match = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", text, flags=re.I)
    if "arxiv.org" in text.lower() and arxiv_match:
        arxiv_id = _clean_arxiv_id(arxiv_match.group(1))
        return {"title": arxiv_id or text, "arxiv_id": arxiv_id}
    if doi_match:
        doi = _clean_doi(doi_match.group(1).rstrip(").,;"))
        return {"title": doi or text, "doi": doi, "arxiv_id": _arxiv_id_from_doi(doi)}
    arxiv_id = _clean_arxiv_id(text)
    if re.fullmatch(r"\d{4}\.\d{4,5}(?:v\d+)?", arxiv_id or ""):
        return {"title": arxiv_id, "arxiv_id": arxiv_id}
    return {"title": text}


async def enrich_metadata_for_paper(paper: dict[str, Any], source: str = "auto") -> dict[str, Any]:
    source = source if source in {"auto", "crossref", "arxiv"} else "auto"
    candidates: list[dict[str, Any]] = []
    if source in {"auto", "arxiv"}:
        arxiv = await _lookup_arxiv(paper)
        if arxiv:
            candidates.append(arxiv)
    if source in {"auto", "crossref"}:
        crossref = await _lookup_crossref(paper)
        if crossref:
            candidates.append(crossref)
    if not candidates:
        raise MetadataEnrichmentError("没有从 DOI、arXiv 或标题检索到可信元数据。")
    candidates.sort(key=lambda item: item.get("confidence", 0), reverse=True)
    return candidates[0]


async def _lookup_crossref(paper: dict[str, Any]) -> dict[str, Any] | None:
    doi = _clean_doi(paper.get("doi"))
    if doi:
        data = await _fetch_json(f"https://api.crossref.org/works/{quote(doi, safe='')}")
        message = data.get("message", {})
        return _crossref_item_to_metadata(message, "crossref", "doi", 1.0)

    title = str(paper.get("title") or "").strip()
    if len(title) < 8:
        return None
    data = await _fetch_json(f"https://api.crossref.org/works?query.title={quote(title)}&rows=1")
    items = (data.get("message", {}) or {}).get("items", [])
    if not items:
        return None
    item = items[0]
    item_title = _first(item.get("title"))
    confidence = _title_similarity(title, item_title)
    score = float(item.get("score") or 0)
    if confidence < 0.72 and score < 60:
        return None
    return _crossref_item_to_metadata(item, "crossref", "title", max(confidence, min(score / 100, 1)))


async def _lookup_arxiv(paper: dict[str, Any]) -> dict[str, Any] | None:
    arxiv_id = _clean_arxiv_id(paper.get("arxiv_id")) or _arxiv_id_from_doi(paper.get("doi"))
    if arxiv_id:
        xml = await _fetch_text(f"https://export.arxiv.org/api/query?id_list={quote(arxiv_id)}&max_results=1")
        entries = _arxiv_entries(xml)
        if entries:
            return _arxiv_entry_to_metadata(entries[0], "arxiv", "arxiv_id", 1.0)

    title = str(paper.get("title") or "").strip()
    if len(title) < 8:
        return None
    query = f'ti:"{title}"'
    xml = await _fetch_text(f"https://export.arxiv.org/api/query?search_query={quote(query)}&max_results=1")
    entries = _arxiv_entries(xml)
    if not entries:
        return None
    metadata = _arxiv_entry_to_metadata(entries[0], "arxiv", "title", 0)
    confidence = _title_similarity(title, metadata.get("title"))
    if confidence < 0.72:
        return None
    metadata["confidence"] = confidence
    return metadata


async def _fetch_json(url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "PaperReadAgent/0.1 (mailto:local@example.invalid)"}, trust_env=False) as client:
        response = await client.get(url)
    if response.status_code >= 400:
        raise MetadataEnrichmentError(f"元数据服务请求失败：{response.status_code}")
    return response.json()


async def _fetch_text(url: str) -> str:
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "PaperReadAgent/0.1"}, trust_env=False) as client:
        response = await client.get(url)
    if response.status_code >= 400:
        raise MetadataEnrichmentError(f"元数据服务请求失败：{response.status_code}")
    return response.text


def _crossref_item_to_metadata(item: dict[str, Any], source: str, matched_by: str, confidence: float) -> dict[str, Any]:
    title = _first(item.get("title"))
    authors = []
    for author in item.get("author") or []:
        name = " ".join(part for part in [author.get("given"), author.get("family")] if part).strip()
        if name:
            authors.append({"name": name, "role": "author"})
    date_parts = ((item.get("published-print") or item.get("published-online") or item.get("issued") or {}).get("date-parts") or [[]])[0]
    year = str(date_parts[0]) if date_parts else None
    venue = _first(item.get("container-title")) or item.get("publisher")
    abstract = _strip_markup(item.get("abstract"))
    return {
        "source": source,
        "matchedBy": matched_by,
        "confidence": confidence,
        "title": title,
        "authors": authors,
        "year": year,
        "doi": _clean_doi(item.get("DOI")),
        "venue": venue,
        "abstract": abstract,
    }


def _arxiv_entries(xml: str) -> list[ET.Element]:
    root = ET.fromstring(xml)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    return root.findall("atom:entry", ns)


def _arxiv_entry_to_metadata(entry: ET.Element, source: str, matched_by: str, confidence: float) -> dict[str, Any]:
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    title = _compact_text(entry.findtext("atom:title", default="", namespaces=ns))
    summary = _compact_text(entry.findtext("atom:summary", default="", namespaces=ns))
    published = entry.findtext("atom:published", default="", namespaces=ns)
    year = published[:4] if published else None
    authors = []
    for author in entry.findall("atom:author", ns):
        name = _compact_text(author.findtext("atom:name", default="", namespaces=ns))
        if name:
            authors.append({"name": name, "role": "author"})
    doi = _clean_doi(entry.findtext("arxiv:doi", default="", namespaces=ns))
    journal_ref = _compact_text(entry.findtext("arxiv:journal_ref", default="", namespaces=ns))
    arxiv_id = _clean_arxiv_id(entry.findtext("atom:id", default="", namespaces=ns).rsplit("/", 1)[-1])
    return {
        "source": source,
        "matchedBy": matched_by,
        "confidence": confidence,
        "title": title,
        "authors": authors,
        "year": year,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "venue": journal_ref,
        "abstract": summary,
    }


def _first(value: Any) -> str | None:
    if isinstance(value, list) and value:
        return _compact_text(value[0])
    if isinstance(value, str):
        return _compact_text(value)
    return None


def _compact_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _strip_markup(value: Any) -> str | None:
    if not value:
        return None
    return _compact_text(re.sub(r"<[^>]+>", " ", str(value)))


def _clean_doi(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = re.sub(r"^https?://(dx\.)?doi\.org/", "", text, flags=re.I)
    return text.strip().lower() or None


def _clean_arxiv_id(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.rsplit("/", 1)[-1]
    text = re.sub(r"^arxiv:", "", text, flags=re.I)
    return text or None


def _arxiv_id_from_doi(value: Any) -> str | None:
    doi = _clean_doi(value)
    if not doi:
        return None
    match = re.search(r"arxiv\.([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)", doi, flags=re.I)
    return match.group(1) if match else None


def _title_similarity(left: Any, right: Any) -> float:
    return SequenceMatcher(None, _compact_text(left).lower(), _compact_text(right).lower()).ratio()
