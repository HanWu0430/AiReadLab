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
    pdf_urls = _collect_pdf_urls(pdf_url, arxiv_id=arxiv_id)
    pdf_url = pdf_urls[0] if pdf_urls else None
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
        "pdfUrls": pdf_urls,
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
    open_access = item.get("open_access") or {}
    locations = [loc for loc in (item.get("locations") or []) if isinstance(loc, dict)]
    source = primary_location.get("source") or {}
    venue = source.get("display_name") or (item.get("host_venue") or {}).get("display_name")
    authors = []
    for authorship in item.get("authorships") or []:
        author = authorship.get("author") or {}
        name = _compact_text(author.get("display_name"))
        if name:
            authors.append({"name": name, "role": "author"})
    abstract = _abstract_from_inverted_index(item.get("abstract_inverted_index"))
    candidate_urls: list[Any] = [
        best_oa_location.get("pdf_url"),
        best_oa_location.get("landing_page_url"),
        primary_location.get("pdf_url"),
        primary_location.get("landing_page_url"),
        open_access.get("oa_url"),
    ]
    for loc in locations:
        candidate_urls.append(loc.get("pdf_url"))
        candidate_urls.append(loc.get("landing_page_url"))
    arxiv_id = _arxiv_id_from_ids(doi=doi, ids=item.get("ids"), urls=candidate_urls)
    pdf_urls = _extract_openalex_pdf_urls(item, arxiv_id=arxiv_id)
    return {
        "source": "openalex",
        "externalId": item.get("id"),
        "title": _compact_text(item.get("display_name") or item.get("title")),
        "authors": authors,
        "year": str(item.get("publication_year") or "") or None,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "venue": _compact_text(venue) or None,
        "abstract": abstract,
        "url": item.get("doi") or item.get("id"),
        "pdfUrl": pdf_urls[0] if pdf_urls else None,
        "pdfUrls": pdf_urls,
        "citationCount": item.get("cited_by_count"),
        "isOpenAccess": bool(open_access.get("is_oa") or pdf_urls),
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
    link_pdf_urls = [
        link.get("URL")
        for link in link_items
        if isinstance(link, dict) and ("pdf" in _compact_text(link.get("content-type")).casefold() or _looks_like_pdf_url(link.get("URL")))
    ]
    arxiv_id = _arxiv_id_from_ids(doi=doi, urls=[item.get("URL"), *link_pdf_urls])
    pdf_urls = _collect_pdf_urls(*link_pdf_urls, arxiv_id=arxiv_id)
    return {
        "source": "crossref",
        "externalId": item.get("DOI") or item.get("URL"),
        "title": _first(item.get("title")),
        "authors": authors,
        "year": str(date_parts[0]) if date_parts else None,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "venue": _first(item.get("container-title")) or item.get("publisher"),
        "abstract": _strip_markup(item.get("abstract")),
        "url": item.get("URL") or (f"https://doi.org/{doi}" if doi else None),
        "pdfUrl": pdf_urls[0] if pdf_urls else None,
        "pdfUrls": pdf_urls,
        "citationCount": item.get("is-referenced-by-count"),
        "isOpenAccess": bool(pdf_urls),
    }


def _semantic_paper_to_candidate(item: dict[str, Any]) -> dict[str, Any]:
    external_ids = item.get("externalIds") or {}
    doi = _clean_doi(external_ids.get("DOI"))
    open_access_pdf = item.get("openAccessPdf") or {}
    arxiv_id = _clean_arxiv_id(external_ids.get("ArXiv")) or _arxiv_id_from_ids(
        doi=doi,
        urls=[item.get("url"), open_access_pdf.get("url")],
    )
    pdf_urls = _collect_pdf_urls(open_access_pdf.get("url"), arxiv_id=arxiv_id)
    return {
        "source": "semantic_scholar",
        "externalId": item.get("paperId"),
        "title": _compact_text(item.get("title")),
        "authors": [{"name": _compact_text(author.get("name")), "role": "author"} for author in item.get("authors") or [] if _compact_text(author.get("name"))],
        "year": str(item.get("year") or "") or None,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "venue": _compact_text(item.get("venue")) or None,
        "abstract": _compact_text(item.get("abstract")) or None,
        "url": item.get("url") or open_access_pdf.get("url"),
        "pdfUrl": pdf_urls[0] if pdf_urls else None,
        "pdfUrls": pdf_urls,
        "citationCount": item.get("citationCount"),
        "isOpenAccess": bool(item.get("isOpenAccess") or pdf_urls),
    }


def _dedupe_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    by_doi: dict[str, int] = {}
    by_arxiv: dict[str, int] = {}
    by_title: dict[str, int] = {}
    for candidate in candidates:
        title = _compact_text(candidate.get("title"))
        if not title:
            continue
        item = dict(candidate)
        item["title"] = title
        doi = _clean_doi(item.get("doi"))
        arxiv_id = _clean_arxiv_id(item.get("arxiv_id"))
        base_arxiv = re.sub(r"v\d+$", "", arxiv_id, flags=re.I).casefold() if arxiv_id else None
        title_key = title.casefold()

        existing_idx: int | None = None
        if doi and doi in by_doi:
            existing_idx = by_doi[doi]
        elif base_arxiv and base_arxiv in by_arxiv:
            existing_idx = by_arxiv[base_arxiv]
        elif title_key in by_title:
            existing_idx = by_title[title_key]

        if existing_idx is not None:
            merged = _merge_discovery_candidate(deduped[existing_idx], item)
            deduped[existing_idx] = merged
            idx = existing_idx
        else:
            idx = len(deduped)
            deduped.append(item)

        merged_doi = _clean_doi(deduped[idx].get("doi"))
        merged_arxiv = _clean_arxiv_id(deduped[idx].get("arxiv_id"))
        merged_base_arxiv = re.sub(r"v\d+$", "", merged_arxiv, flags=re.I).casefold() if merged_arxiv else None
        if merged_doi:
            by_doi[merged_doi] = idx
        if merged_base_arxiv:
            by_arxiv[merged_base_arxiv] = idx
        by_title[deduped[idx]["title"].casefold()] = idx
    return deduped


def _merge_discovery_candidate(primary: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(primary)
    for field in ("doi", "arxiv_id", "venue", "comment", "abstract", "url", "year", "submittedAt", "updatedAt"):
        if not merged.get(field) and incoming.get(field):
            merged[field] = incoming[field]
    if not merged.get("authors") and incoming.get("authors"):
        merged["authors"] = incoming["authors"]
    if not merged.get("categories") and incoming.get("categories"):
        merged["categories"] = incoming["categories"]
    if merged.get("citationCount") is None and incoming.get("citationCount") is not None:
        merged["citationCount"] = incoming["citationCount"]
    pdf_urls = _collect_pdf_urls(
        merged.get("pdfUrl"),
        *(merged.get("pdfUrls") or []),
        incoming.get("pdfUrl"),
        *(incoming.get("pdfUrls") or []),
        arxiv_id=merged.get("arxiv_id"),
    )
    if pdf_urls:
        merged["pdfUrl"] = pdf_urls[0]
        merged["pdfUrls"] = pdf_urls
    if incoming.get("isOpenAccess") or pdf_urls:
        merged["isOpenAccess"] = True
    return merged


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


def _arxiv_id_from_ids(
    doi: Any = None,
    ids: Any = None,
    urls: list[Any] | None = None,
) -> str | None:
    if isinstance(ids, dict):
        arxiv_raw = ids.get("arxiv")
        if arxiv_raw:
            parsed = _extract_arxiv_id_from_text(arxiv_raw, allow_bare=True)
            if parsed:
                return parsed
    parsed = _extract_arxiv_id_from_text(doi)
    if parsed:
        return parsed
    for url in urls or []:
        parsed = _extract_arxiv_id_from_text(url)
        if parsed:
            return parsed
    return None


def _extract_arxiv_id_from_text(value: Any, allow_bare: bool = False) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    doi_match = re.search(r"arxiv\.([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)", text, flags=re.I)
    if doi_match:
        return doi_match.group(1)
    url_match = re.search(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)(?:\.pdf)?", text, flags=re.I)
    if url_match:
        return url_match.group(1)
    old_url_match = re.search(r"arxiv\.org/(?:abs|pdf)/([a-z-]+(?:\.[a-z]{2})?/[0-9]{7}(?:v\d+)?)(?:\.pdf)?", text, flags=re.I)
    if old_url_match:
        return old_url_match.group(1)
    if allow_bare:
        cleaned = _clean_arxiv_id(text)
        if cleaned and re.fullmatch(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[a-z]{2})?/[0-9]{7})(?:v\d+)?", cleaned, flags=re.I):
            return cleaned
    return None


def _clean_http_url(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text or not re.match(r"^https?://", text, flags=re.I):
        return None
    if re.match(r"^http://arxiv\.org/", text, flags=re.I):
        text = "https://" + text[len("http://"):]
    return text


def _looks_like_pdf_url(value: Any) -> bool:
    url = _clean_http_url(value)
    if not url:
        return False
    without_query = url.split("#", 1)[0].split("?", 1)[0].casefold()
    return without_query.endswith(".pdf") or "arxiv.org/pdf/" in without_query


def _arxiv_pdf_url(arxiv_id: Any) -> str | None:
    cleaned = _clean_arxiv_id(arxiv_id)
    if not cleaned:
        return None
    return f"https://arxiv.org/pdf/{cleaned}"


def _collect_pdf_urls(*raw_urls: Any, arxiv_id: Any = None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    has_arxiv_pdf = False
    for raw in raw_urls:
        url = _clean_http_url(raw)
        if not url:
            continue
        key = url.casefold()
        if key in seen:
            continue
        seen.add(key)
        if "arxiv.org/pdf/" in key:
            has_arxiv_pdf = True
        result.append(url)
    fallback_arxiv = _arxiv_pdf_url(arxiv_id)
    if fallback_arxiv and not has_arxiv_pdf and fallback_arxiv.casefold() not in seen:
        result.append(fallback_arxiv)
    return result


def _extract_openalex_pdf_urls(item: dict[str, Any], arxiv_id: str | None = None) -> list[str]:
    best_oa = item.get("best_oa_location") or {}
    primary = item.get("primary_location") or {}
    open_access = item.get("open_access") or {}
    locations = [loc for loc in (item.get("locations") or []) if isinstance(loc, dict)]

    oa_location_pdfs = [loc.get("pdf_url") for loc in locations if loc.get("is_oa") and loc.get("pdf_url")]
    other_location_pdfs = [loc.get("pdf_url") for loc in locations if not loc.get("is_oa") and loc.get("pdf_url")]

    pdf_like_fallbacks: list[Any] = []
    for candidate_url in (
        open_access.get("oa_url"),
        best_oa.get("landing_page_url"),
        primary.get("landing_page_url"),
        *(loc.get("landing_page_url") for loc in locations),
    ):
        if _looks_like_pdf_url(candidate_url):
            pdf_like_fallbacks.append(candidate_url)

    return _collect_pdf_urls(
        best_oa.get("pdf_url"),
        primary.get("pdf_url"),
        *oa_location_pdfs,
        *other_location_pdfs,
        *pdf_like_fallbacks,
        arxiv_id=arxiv_id,
    )


def _clean_arxiv_id(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = re.sub(r"\.pdf$", "", text, flags=re.I)
    if "arxiv.org/" in text.casefold():
        parsed = _extract_arxiv_id_from_text(text)
        if parsed:
            return parsed
    text = re.sub(r"^arxiv:", "", text, flags=re.I)
    if re.fullmatch(r"[a-z-]+(?:\.[a-z]{2})?/[0-9]{7}(?:v\d+)?", text, flags=re.I):
        return text
    text = text.rsplit("/", 1)[-1]
    text = re.sub(r"^arxiv:", "", text, flags=re.I)
    return text or None


extract_arxiv_id = _arxiv_id_from_ids
collect_pdf_urls = _collect_pdf_urls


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
