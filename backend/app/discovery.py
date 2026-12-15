from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

import httpx


class DiscoveryError(RuntimeError):
    pass


async def search_discovery(
    query: str,
    source: str = "auto",
    limit: int = 10,
    year_from: int | None = None,
    year_to: int | None = None,
    arxiv_category: str | None = None,
    sort: str = "submitted-desc",
) -> dict[str, Any]:
    query = _compact_text(query)
    source = source if source in {"auto", "arxiv", "openalex", "semantic_scholar", "crossref"} else "auto"
    arxiv_category = _clean_arxiv_category(arxiv_category)
    if source not in {"auto", "arxiv"}:
        arxiv_category = None
    if len(query) < 2 and not arxiv_category:
        raise DiscoveryError("请输入至少 2 个字符的检索关键词。")
    limit = max(1, min(int(limit or 10), 25))

    candidates: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    sources = ["arxiv"] if source == "auto" and arxiv_category and not query else ["arxiv", "openalex", "semantic_scholar", "crossref"] if source == "auto" else [source]

    async def _run_source(item_source: str) -> tuple[str, list[dict[str, Any]], str | None]:
        try:
            if item_source == "arxiv":
                return item_source, await _search_arxiv(query, limit, year_from, year_to, arxiv_category, sort), None
            if item_source == "openalex":
                return item_source, await _search_openalex(query, limit, year_from, year_to), None
            if item_source == "semantic_scholar":
                return item_source, await _search_semantic_scholar(query, limit, year_from, year_to), None
            if item_source == "crossref":
                return item_source, await _search_crossref(query, limit, year_from, year_to), None
            return item_source, [], None
        except Exception as exc:
            return item_source, [], str(exc)

    source_outcomes = await asyncio.gather(*(_run_source(item_source) for item_source in sources))
    for item_source, items, err in source_outcomes:
        if err:
            errors.append({"source": item_source, "message": err})
        else:
            candidates.extend(items)

    deduped = _dedupe_candidates(candidates)[:limit]
    if not deduped and errors:
        raise DiscoveryError("外部论文检索暂时不可用：" + "；".join(f"{item['source']} {item['message']}" for item in errors))
    return {"query": query, "source": source, "arxivCategory": arxiv_category, "total": len(deduped), "results": deduped, "errors": errors}


async def _search_arxiv(
    query: str,
    limit: int,
    year_from: int | None,
    year_to: int | None,
    arxiv_category: str | None = None,
    sort: str = "submitted-desc",
) -> list[dict[str, Any]]:
    fetch_limit = max(limit, 50 if query else limit)
    candidates: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for search_query, sort_by in _arxiv_search_variants(query, arxiv_category, sort):
        url = (
            "https://export.arxiv.org/api/query"
            f"?search_query={search_query}"
            f"&start=0&max_results={fetch_limit}"
            f"&sortBy={sort_by}&sortOrder=descending"
        )
        if url in seen_urls:
            continue
        seen_urls.add(url)
        xml = await _fetch_text(url)
        candidates.extend(_arxiv_entry_to_candidate(entry) for entry in _arxiv_entries(xml))
    candidates = _dedupe_candidates(candidates)
    if year_from or year_to:
        candidates = [
            candidate
            for candidate in candidates
            if _year_in_range(candidate.get("year"), year_from=year_from, year_to=year_to)
        ]
    return candidates


def _arxiv_search_variants(query: str, arxiv_category: str | None, sort: str) -> list[tuple[str, str]]:
    category_part = _arxiv_query_part(f"cat:{arxiv_category}") if arxiv_category else ""
    variants: list[tuple[str, str]] = []
    if query and _looks_like_arxiv_native_query(query):
        native_query = _arxiv_native_query_with_category(query, arxiv_category)
        variants.append((_arxiv_query_part(native_query), _arxiv_sort_by(sort, prefer_relevance=True)))
        return variants
    if query:
        title_phrase = _arxiv_query_part(f'ti:"{query}"')
        all_phrase = _arxiv_query_part(f'all:"{query}"')
        if category_part:
            variants.append((f"{category_part}+AND+{title_phrase}", "relevance"))
            variants.append((f"{category_part}+AND+{all_phrase}", "relevance"))
        else:
            variants.append((title_phrase, "relevance"))
            variants.append((all_phrase, "relevance"))
        if sort == "submitted-desc":
            submitted_query = f"{category_part}+AND+{all_phrase}" if category_part else all_phrase
            variants.append((submitted_query, "submittedDate"))
    elif category_part:
        variants.append((category_part, "submittedDate"))
    else:
        variants.append((_arxiv_query_part("all:paper"), "submittedDate"))
    return variants


def _looks_like_arxiv_native_query(query: str) -> bool:
    return bool(
        re.search(r"\b(?:ti|au|abs|co|jr|cat|rn|id|all|submittedDate):", query)
        or re.search(r"\b(?:AND|OR|ANDNOT)\b", query)
    )


def _arxiv_native_query_with_category(query: str, arxiv_category: str | None) -> str:
    query = _compact_text(query)
    if not arxiv_category or re.search(r"\bcat:", query):
        return query
    return f"cat:{arxiv_category} AND ({query})"


def _arxiv_sort_by(sort: str, prefer_relevance: bool = False) -> str:
    if sort == "relevance" or prefer_relevance:
        return "relevance"
    return "submittedDate"


def _arxiv_query_part(value: str) -> str:
    return quote(_compact_text(value), safe=':+"()[]*').replace("%20", "+")


async def _search_openalex(query: str, limit: int, year_from: int | None, year_to: int | None) -> list[dict[str, Any]]:
    filters: list[str] = []
    if year_from:
        filters.append(f"from_publication_date:{int(year_from)}-01-01")
    if year_to:
        filters.append(f"to_publication_date:{int(year_to)}-12-31")
    filter_part = f"&filter={quote(','.join(filters))}" if filters else ""
    url = f"https://api.openalex.org/works?search={quote(query)}&per-page={limit}{filter_part}"
    data = await _fetch_json(url)
    return [_openalex_work_to_candidate(item) for item in data.get("results") or []]


async def _search_semantic_scholar(query: str, limit: int, year_from: int | None, year_to: int | None) -> list[dict[str, Any]]:
    fields = "title,authors,year,venue,abstract,externalIds,url,citationCount,isOpenAccess,openAccessPdf"
    year_part = ""
    if year_from and year_to:
        year_part = f"&year={int(year_from)}-{int(year_to)}"
    elif year_from:
        year_part = f"&year={int(year_from)}-"
    elif year_to:
        year_part = f"&year=-{int(year_to)}"
    url = f"https://api.semanticscholar.org/graph/v1/paper/search?query={quote(query)}&limit={limit}&fields={quote(fields)}{year_part}"
    data = await _fetch_json(url)
    return [_semantic_paper_to_candidate(item) for item in data.get("data") or []]


async def _search_crossref(query: str, limit: int, year_from: int | None, year_to: int | None) -> list[dict[str, Any]]:
    filters: list[str] = []
    if year_from:
        filters.append(f"from-pub-date:{int(year_from)}-01-01")
    if year_to:
        filters.append(f"until-pub-date:{int(year_to)}-12-31")
    filter_part = f"&filter={quote(','.join(filters))}" if filters else ""
    url = f"https://api.crossref.org/works?query={quote(query)}&rows={limit}{filter_part}&sort=relevance"
    data = await _fetch_json(url)
    items = ((data.get("message") or {}).get("items") or []) if isinstance(data.get("message"), dict) else []
    return [_crossref_item_to_candidate(item) for item in items]


async def _fetch_text(url: str) -> str:
    headers = {"User-Agent": "PaperReadAgent/0.1 (mailto:local@example.invalid)"}
    async with httpx.AsyncClient(timeout=20, headers=headers, trust_env=False) as client:
        response = await client.get(url)
    if response.status_code >= 400:
        raise DiscoveryError(f"HTTP {response.status_code}")
    return response.text


async def _fetch_json(url: str) -> dict[str, Any]:
    headers = {"User-Agent": "PaperReadAgent/0.1 (mailto:local@example.invalid)"}
    async with httpx.AsyncClient(timeout=20, headers=headers, trust_env=False) as client:
        response = await client.get(url)
    if response.status_code >= 400:
        raise DiscoveryError(f"HTTP {response.status_code}")
    return response.json()


def _arxiv_entries(xml: str) -> list[ET.Element]:
    root = ET.fromstring(xml)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    return root.findall("atom:entry", ns)


def _arxiv_entry_to_candidate(entry: ET.Element) -> dict[str, Any]:
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    entry_id = _compact_text(entry.findtext("atom:id", default="", namespaces=ns))
    arxiv_id = _clean_arxiv_id(entry_id)
    published = _compact_text(entry.findtext("atom:published", default="", namespaces=ns))
    updated = _compact_text(entry.findtext("atom:updated", default="", namespaces=ns))
    pdf_url = None
    for link in entry.findall("atom:link", ns):
        if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
            pdf_url = link.attrib.get("href")
            break
    categories = [node.attrib.get("term", "") for node in entry.findall("atom:category", ns) if node.attrib.get("term")]
    primary_category = entry.find("arxiv:primary_category", ns)
    venue = primary_category.attrib.get("term") if primary_category is not None else (categories[0] if categories else None)
    doi = _clean_doi(entry.findtext("arxiv:doi", default="", namespaces=ns))
    comment = _compact_text(entry.findtext("arxiv:comment", default="", namespaces=ns)) or None
    authors = []
    for author in entry.findall("atom:author", ns):
        name = _compact_text(author.findtext("atom:name", default="", namespaces=ns))
        if name:
            authors.append({"name": name, "role": "author"})
    return {
        "source": "arxiv",
        "externalId": arxiv_id or entry_id,
        "title": _compact_text(entry.findtext("atom:title", default="", namespaces=ns)),
        "authors": authors,
        "year": published[:4] if published else None,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "venue": venue,
        "comment": comment,
        "abstract": _compact_text(entry.findtext("atom:summary", default="", namespaces=ns)) or None,
        "url": entry_id,
        "pdfUrl": pdf_url,
        "citationCount": None,
        "isOpenAccess": True,
        "submittedAt": published or None,
        "updatedAt": updated or None,
        "categories": categories,
    }


def _openalex_work_to_candidate(item: dict[str, Any]) -> dict[str, Any]:
    doi = _clean_doi(item.get("doi"))
    primary_location = item.get("primary_location") or {}
    best_oa_location = item.get("best_oa_location") or {}
    source = primary_location.get("source") or {}
    venue = source.get("display_name") or (item.get("host_venue") or {}).get("display_name")
    authors = []
    for authorship in item.get("authorships") or []:
        author = authorship.get("author") or {}
        name = _compact_text(author.get("display_name"))
        if name:
            authors.append({"name": name, "role": "author"})
    abstract = _abstract_from_inverted_index(item.get("abstract_inverted_index"))
    return {
        "source": "openalex",
        "externalId": item.get("id"),
        "title": _compact_text(item.get("display_name") or item.get("title")),
        "authors": authors,
        "year": str(item.get("publication_year") or "") or None,
        "doi": doi,
        "arxiv_id": _arxiv_id_from_ids(doi=doi),
        "venue": _compact_text(venue) or None,
        "abstract": abstract,
        "url": item.get("doi") or item.get("id"),
        "pdfUrl": best_oa_location.get("pdf_url") or primary_location.get("pdf_url"),
        "citationCount": item.get("cited_by_count"),
        "isOpenAccess": bool((item.get("open_access") or {}).get("is_oa")),
    }


def _crossref_item_to_candidate(item: dict[str, Any]) -> dict[str, Any]:
    doi = _clean_doi(item.get("DOI"))
    authors = []
    for author in item.get("author") or []:
        name = _compact_text(" ".join(part for part in [author.get("given"), author.get("family")] if part))
        if name:
            authors.append({"name": name, "role": "author"})
    date_parts = ((item.get("published-print") or item.get("published-online") or item.get("issued") or {}).get("date-parts") or [[]])[0]
    link_items = item.get("link") or []
    pdf_url = next(
        (
            link.get("URL")
            for link in link_items
            if isinstance(link, dict) and ("pdf" in _compact_text(link.get("content-type")).casefold() or _compact_text(link.get("URL")).casefold().endswith(".pdf"))
        ),
        None,
    )
    return {
        "source": "crossref",
        "externalId": item.get("DOI") or item.get("URL"),
        "title": _first(item.get("title")),
        "authors": authors,
        "year": str(date_parts[0]) if date_parts else None,
        "doi": doi,
        "arxiv_id": _arxiv_id_from_ids(doi=doi),
        "venue": _first(item.get("container-title")) or item.get("publisher"),
        "abstract": _strip_markup(item.get("abstract")),
        "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else None),
        "pdfUrl": pdf_url,
        "citationCount": item.get("is-referenced-by-count"),
        "isOpenAccess": bool(pdf_url),
    }


def _semantic_paper_to_candidate(item: dict[str, Any]) -> dict[str, Any]:
    external_ids = item.get("externalIds") or {}
    doi = _clean_doi(external_ids.get("DOI"))
    open_access_pdf = item.get("openAccessPdf") or {}
    return {
        "source": "semantic_scholar",
        "externalId": item.get("paperId"),
        "title": _compact_text(item.get("title")),
        "authors": [{"name": _compact_text(author.get("name")), "role": "author"} for author in item.get("authors") or [] if _compact_text(author.get("name"))],
        "year": str(item.get("year") or "") or None,
        "doi": doi,
        "arxiv_id": _compact_text(external_ids.get("ArXiv")) or _arxiv_id_from_ids(doi=doi),
        "venue": _compact_text(item.get("venue")) or None,
        "abstract": _compact_text(item.get("abstract")) or None,
        "url": item.get("url") or open_access_pdf.get("url"),
        "pdfUrl": open_access_pdf.get("url"),
        "citationCount": item.get("citationCount"),
        "isOpenAccess": bool(item.get("isOpenAccess") or open_access_pdf.get("url")),
    }


def _dedupe_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        title = _compact_text(candidate.get("title"))
        if not title:
            continue
        key = (candidate.get("doi") or candidate.get("arxiv_id") or title).casefold()
        if key in seen:
            continue
        seen.add(key)
        candidate["title"] = title
        deduped.append(candidate)
    return deduped


def _abstract_from_inverted_index(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    tokens: list[tuple[int, str]] = []
    for word, positions in value.items():
        if not isinstance(positions, list):
            continue
        for position in positions:
            try:
                tokens.append((int(position), str(word)))
            except (TypeError, ValueError):
                continue
    if not tokens:
        return None
    return _compact_text(" ".join(word for _, word in sorted(tokens)))


def _clean_doi(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = re.sub(r"^https?://(dx\.)?doi\.org/", "", text, flags=re.I)
    return text.strip().lower() or None


def _arxiv_id_from_ids(doi: Any = None) -> str | None:
    text = str(doi or "")
    match = re.search(r"arxiv\.([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)", text, flags=re.I)
    return match.group(1) if match else None


def _clean_arxiv_id(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.rsplit("/", 1)[-1]
    text = re.sub(r"^arxiv:", "", text, flags=re.I)
    return text or None


def _clean_arxiv_category(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if not re.fullmatch(r"[a-z-]+(?:\.[A-Z]{2})?", text):
        raise DiscoveryError("arXiv 分类格式不正确。")
    return text


def _first(value: Any) -> str | None:
    if isinstance(value, list) and value:
        return _compact_text(value[0])
    if isinstance(value, str):
        return _compact_text(value)
    return None


def _strip_markup(value: Any) -> str | None:
    if not value:
        return None
    return _compact_text(re.sub(r"<[^>]+>", " ", str(value)))


def _year_in_range(value: Any, year_from: int | None, year_to: int | None) -> bool:
    try:
        year = int(str(value or "")[:4])
    except ValueError:
        return False
    if year_from and year < year_from:
        return False
    if year_to and year > year_to:
        return False
    return True


def _compact_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()
