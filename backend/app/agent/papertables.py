from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import uuid
from difflib import SequenceMatcher
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import HTTPException

from .. import discovery as discovery_module
from ..database import json_dump, json_load, now_iso, row_to_dict
from ..llm import LLMError, chat
from .providers import resolve_model_candidates


DEFAULT_PAPERTABLE_COLUMNS: list[dict[str, Any]] = [
    {"key": "paper", "label": "Papers", "kind": "builtin", "width": 380},
    {"key": "relevance", "label": "Relevance", "kind": "builtin", "width": 290},
    {"key": "abstract", "label": "Abstract", "kind": "builtin", "width": 360},
]

PRESET_PAPERTABLE_COLUMNS: dict[str, dict[str, str]] = {
    "method": {
        "key": "method",
        "label": "研究方法 (Method)",
        "description": "提取论文提出的核心模型、算法架构、关键模块或管线名称与机制。",
    },
    "datasets": {
        "key": "datasets",
        "label": "使用数据集 (Datasets)",
        "description": "提取实验中使用的公开/自建数据集或 Benchmark 名称。",
    },
    "metrics": {
        "key": "metrics",
        "label": "评价指标 (Metrics)",
        "description": "提取核心定量评测指标及主要实验数值结论。",
    },
    "contribution": {
        "key": "contribution",
        "label": "核心贡献 (Contribution)",
        "description": "概括论文主要解决的问题痛点与关键创新点。",
    },
    "limitations": {
        "key": "limitations",
        "label": "局限性 (Limitations)",
        "description": "提取文中提到的假设条件、计算复杂度或适用边界不足。",
    },
    "code": {
        "key": "code",
        "label": "代码开源 (Code)",
        "description": "提取摘要或 arXiv 备注中的 GitHub/HuggingFace 开源仓库地址或开源状态。",
    },
}

_PRESET_ALIASES: dict[str, str] = {
    "method": "method",
    "methods": "method",
    "methodology": "method",
    "研究方法": "method",
    "方法": "method",
    "dataset": "datasets",
    "datasets": "datasets",
    "benchmark": "datasets",
    "benchmarks": "datasets",
    "使用数据集": "datasets",
    "数据集": "datasets",
    "metric": "metrics",
    "metrics": "metrics",
    "evaluation": "metrics",
    "评价指标": "metrics",
    "指标": "metrics",
    "contribution": "contribution",
    "contributions": "contribution",
    "核心贡献": "contribution",
    "贡献": "contribution",
    "limitation": "limitations",
    "limitations": "limitations",
    "局限性": "limitations",
    "局限": "limitations",
    "code": "code",
    "github": "code",
    "代码开源": "code",
    "开源代码": "code",
    "代码": "code",
}

_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into",
    "is", "it", "of", "on", "or", "paper", "papers", "research", "study", "the",
    "to", "using", "via", "with", "about", "find", "search", "recent", "latest",
}

_CONFERENCE_HINTS = (
    "cvpr", "iccv", "eccv", "neurips", "nips", "icml", "iclr", "acl", "emnlp",
    "naacl", "aaai", "ijcai", "sigir", "kdd", "www", "mm", "chi", "uist",
    "proceedings", "conference", "workshop", "symposium", "findings",
)

ProgressCallback = Callable[[str, str], Awaitable[None]]


def _compact_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _clean_doi(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.I)
    return text.strip().lower() or None


def _clean_arxiv_id(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.rsplit("/", 1)[-1]
    text = re.sub(r"^arxiv:", "", text, flags=re.I)
    text = text.strip()
    return text or None


def _base_arxiv_id(value: Any) -> str | None:
    cleaned = _clean_arxiv_id(value)
    if not cleaned:
        return None
    return re.sub(r"v\d+$", "", cleaned, flags=re.I).lower() or None


def _extract_arxiv_id(candidate: dict[str, Any]) -> str | None:
    for raw in (candidate.get("arxiv_id"), candidate.get("arxivId"), candidate.get("externalId")):
        cleaned = _clean_arxiv_id(raw)
        if cleaned and re.match(r"^\d{4}\.\d{4,5}(?:v\d+)?$", cleaned, flags=re.I):
            return cleaned
    return discovery_module.extract_arxiv_id(
        doi=candidate.get("doi"),
        urls=[
            candidate.get("url"),
            candidate.get("pdfUrl"),
            *(candidate.get("pdfUrls") or []),
        ],
    )


def _normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (title or "").casefold())


def _clean_search_phrase(query: str) -> str:
    # Remove trailing parenthetical acronym like "Compositional Image Retrieval (CIR)" -> "Compositional Image Retrieval"
    cleaned = re.sub(r"\s*\([A-Z0-9-]{2,12}\)\s*$", "", _compact_text(query))
    return cleaned or _compact_text(query)


def _slugify_table_name(raw_name: str, *, year_from: int | None = None, year_to: int | None = None) -> str:
    base = re.sub(r"\.papertable$", "", _compact_text(raw_name), flags=re.I)
    ascii_slug = re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_")
    if len(ascii_slug) < 4:
        digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:6] if base else uuid.uuid4().hex[:6]
        ascii_slug = f"literature_search_{digest}"
    year_suffix = ""
    if year_from and year_to and year_from == year_to:
        year_suffix = f"_{year_from}"
    elif year_from and not year_to:
        year_suffix = f"_{year_from}"
    if year_suffix and not ascii_slug.endswith(year_suffix):
        ascii_slug = f"{ascii_slug[:48]}{year_suffix}"
    else:
        ascii_slug = ascii_slug[:56]
    return f"{ascii_slug}.papertable"


def _parse_year_int(value: Any) -> int | None:
    text = str(value or "").strip()
    match = re.search(r"\b(19\d{2}|20\d{2})\b", text)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _infer_doc_type(candidate: dict[str, Any]) -> str:
    source = str(candidate.get("source") or "").lower()
    venue = str(candidate.get("venue") or "").strip()
    comment = str(candidate.get("comment") or "").lower()
    venue_lower = venue.lower()

    if any(hint in venue_lower or hint in comment for hint in _CONFERENCE_HINTS):
        return "Conference"
    if source == "arxiv":
        return "Preprint"
    if venue:
        return "Journal"
    return "Article"


def _is_llm_callable(llm_settings: dict[str, Any] | None) -> bool:
    if not isinstance(llm_settings, dict) or not llm_settings:
        return False
    proto = str(llm_settings.get("provider") or "openai_compatible")
    if proto == "ollama":
        return bool(str(llm_settings.get("ollamaModel") or "").strip())
    model = str(llm_settings.get("model") or "").strip()
    base_url = str(llm_settings.get("baseUrl") or "").strip()
    api_key = str(llm_settings.get("apiKey") or "").strip()
    if not model or not base_url:
        return False
    if "api.openai.com" in base_url and not api_key:
        return False
    return True


def _extract_json_payload(raw_text: str) -> Any:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Empty JSON response")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.DOTALL).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError(f"Unable to parse JSON from LLM output: {text[:160]}")


async def _call_llm_json(
    llm_settings: dict[str, Any],
    system_prompt: str,
    user_prompt: str,
) -> Any:
    content, _, _ = await chat(
        llm_settings,
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    return _extract_json_payload(content)


def _resolve_fast_llm_settings(conn: sqlite3.Connection) -> dict[str, Any] | None:
    candidates = resolve_model_candidates(conn, selection="tier:fast")
    for cand in candidates:
        if _is_llm_callable(cand.llm_settings):
            return cand.llm_settings
    return None


async def expand_literature_queries(
    *,
    user_intent: str,
    provided_queries: list[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    target_count: int | None = None,
    table_name: str | None = None,
    llm_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Expand a natural-language literature request into clean English academic queries."""
    clean_intent = _compact_text(user_intent)
    cleaned_provided: list[str] = []
    seen_q: set[str] = set()
    for raw in provided_queries or []:
        q = _compact_text(raw)
        if q and q.casefold() not in seen_q:
            seen_q.add(q.casefold())
            cleaned_provided.append(q)

    # Heuristic extraction of year/target count if omitted
    inferred_year_from = year_from
    inferred_year_to = year_to
    if inferred_year_from is None and inferred_year_to is None:
        year_matches = [int(m) for m in re.findall(r"\b(20[12]\d)\b", clean_intent)]
        if len(year_matches) == 1:
            inferred_year_from = year_matches[0]
            inferred_year_to = year_matches[0]
        elif len(year_matches) >= 2:
            inferred_year_from = min(year_matches)
            inferred_year_to = max(year_matches)

    inferred_count = target_count
    if inferred_count is None:
        cnt_match = re.search(r"(\d{1,2})\s*(?:篇|papers?|results?)", clean_intent, flags=re.I)
        if cnt_match:
            inferred_count = max(1, min(int(cnt_match.group(1)), 40))

    # If the calling LLM already provided multiple English academic queries, trust them directly
    english_provided = [q for q in cleaned_provided if re.search(r"[A-Za-z]{2,}", q)]
    if len(english_provided) >= 2:
        resolved_name = _slugify_table_name(
            table_name or english_provided[0],
            year_from=inferred_year_from,
            year_to=inferred_year_to,
        )
        return {
            "expandedQueries": english_provided[:4],
            "tableName": resolved_name,
            "yearFrom": inferred_year_from,
            "yearTo": inferred_year_to,
            "targetCount": max(1, min(int(inferred_count or 20), 40)),
        }

    # Try fast LLM query expansion when callable
    if _is_llm_callable(llm_settings):
        sys_prompt = (
            "You are an academic literature search query planner. "
            "Given a researcher's request, output ONLY valid JSON (no markdown commentary) with keys:\n"
            '- "expandedQueries": array of 3 to 4 distinct, concise English academic search phrases '
            '(e.g. ["Compositional Image Retrieval", "Composed Image Retrieval", "Image Retrieval with Text Edits"]). '
            "Avoid parentheses or boolean operators unless needed.\n"
            '- "tableName": short snake_case ASCII identifier summarizing the topic (e.g. "compositional_image_retrieval_2026").\n'
            '- "yearFrom": integer or null.\n'
            '- "yearTo": integer or null.\n'
            '- "targetCount": integer between 5 and 30 (default 20).'
        )
        usr_prompt = f"Research request: {clean_intent}"
        if cleaned_provided:
            usr_prompt += f"\nInitial query hint: {', '.join(cleaned_provided)}"
        try:
            parsed = await _call_llm_json(llm_settings, sys_prompt, usr_prompt)
            if isinstance(parsed, dict):
                llm_queries: list[str] = []
                seen_lq: set[str] = set()
                for item in parsed.get("expandedQueries") or []:
                    q = _compact_text(item)
                    if q and q.casefold() not in seen_lq:
                        seen_lq.add(q.casefold())
                        llm_queries.append(q)
                for q in english_provided:
                    if q.casefold() not in seen_lq:
                        seen_lq.add(q.casefold())
                        llm_queries.insert(0, q)
                if llm_queries:
                    y_from = year_from if year_from is not None else parsed.get("yearFrom")
                    y_to = year_to if year_to is not None else parsed.get("yearTo")
                    if y_from is not None:
                        y_from = _parse_year_int(y_from)
                    if y_to is not None:
                        y_to = _parse_year_int(y_to)
                    t_count = target_count if target_count is not None else (parsed.get("targetCount") or inferred_count or 20)
                    try:
                        t_count = max(1, min(int(t_count), 40))
                    except (TypeError, ValueError):
                        t_count = 20
                    raw_name = table_name or str(parsed.get("tableName") or llm_queries[0])
                    return {
                        "expandedQueries": llm_queries[:4],
                        "tableName": _slugify_table_name(raw_name, year_from=y_from, year_to=y_to),
                        "yearFrom": y_from,
                        "yearTo": y_to,
                        "targetCount": t_count,
                    }
        except (LLMError, ValueError, Exception):
            pass

    # Deterministic fallback when LLM expansion is unavailable
    fallback_queries = list(cleaned_provided)
    if not fallback_queries and clean_intent:
        # Prefer extracting ASCII English phrases if mixed Chinese+English, otherwise full intent
        ascii_chunks = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/+ ]{2,}[A-Za-z0-9]", clean_intent)
        cleaned_chunks = [_compact_text(c) for c in ascii_chunks if len(_compact_text(c)) >= 3]
        if cleaned_chunks:
            fallback_queries.extend(cleaned_chunks[:3])
        else:
            fallback_queries.append(clean_intent)

    final_queries: list[str] = []
    seen_fb: set[str] = set()
    for q in fallback_queries:
        cleaned = _clean_search_phrase(q)
        if cleaned and cleaned.casefold() not in seen_fb:
            seen_fb.add(cleaned.casefold())
            final_queries.append(cleaned)
    if not final_queries:
        final_queries = [clean_intent or "academic paper"]

    return {
        "expandedQueries": final_queries[:4],
        "tableName": _slugify_table_name(
            table_name or final_queries[0],
            year_from=inferred_year_from,
            year_to=inferred_year_to,
        ),
        "yearFrom": inferred_year_from,
        "yearTo": inferred_year_to,
        "targetCount": max(1, min(int(inferred_count or 20), 40)),
    }


def _merge_candidate_records(primary: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(primary)
    for field in ("abstract", "pdfUrl", "doi", "arxiv_id", "venue", "comment", "url", "submittedAt", "updatedAt"):
        if not merged.get(field) and incoming.get(field):
            merged[field] = incoming[field]
    if not merged.get("authors") and incoming.get("authors"):
        merged["authors"] = incoming["authors"]
    if not merged.get("year") and incoming.get("year"):
        merged["year"] = incoming["year"]
    if merged.get("citationCount") is None and incoming.get("citationCount") is not None:
        merged["citationCount"] = incoming["citationCount"]
    pdf_urls = discovery_module.collect_pdf_urls(
        merged.get("pdfUrl"),
        *(merged.get("pdfUrls") or []),
        incoming.get("pdfUrl"),
        *(incoming.get("pdfUrls") or []),
        arxiv_id=_extract_arxiv_id(merged) or _extract_arxiv_id(incoming),
    )
    if pdf_urls:
        merged["pdfUrl"] = pdf_urls[0]
        merged["pdfUrls"] = pdf_urls
    if not merged.get("isOpenAccess") and (incoming.get("isOpenAccess") or pdf_urls):
        merged["isOpenAccess"] = True
    if not merged.get("categories") and incoming.get("categories"):
        merged["categories"] = incoming["categories"]
    return merged


def _build_row_id(candidate: dict[str, Any]) -> str:
    doi = _clean_doi(candidate.get("doi"))
    if doi:
        seed = f"doi:{doi}"
    else:
        base_arxiv = _base_arxiv_id(_extract_arxiv_id(candidate))
        if base_arxiv:
            seed = f"arxiv:{base_arxiv}"
        else:
            seed = f"title:{_normalize_title_key(str(candidate.get('title') or ''))}"
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:14]
    return f"row_{digest}"


def _dedupe_and_merge_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    by_doi: dict[str, int] = {}
    by_arxiv: dict[str, int] = {}
    by_title: dict[str, int] = {}
    title_list: list[tuple[str, int]] = []

    for raw in candidates:
        title = _compact_text(raw.get("title"))
        if not title:
            continue
        item = dict(raw)
        item["title"] = title
        doi = _clean_doi(item.get("doi"))
        if doi:
            item["doi"] = doi
        arxiv_id = _extract_arxiv_id(item)
        if arxiv_id:
            item["arxiv_id"] = arxiv_id
        base_arxiv = _base_arxiv_id(arxiv_id)
        norm_title = _normalize_title_key(title)

        match_idx: int | None = None
        if doi and doi in by_doi:
            match_idx = by_doi[doi]
        elif base_arxiv and base_arxiv in by_arxiv:
            match_idx = by_arxiv[base_arxiv]
        elif norm_title and norm_title in by_title:
            match_idx = by_title[norm_title]
        elif len(norm_title) >= 18:
            for existing_norm, idx in title_list:
                if abs(len(existing_norm) - len(norm_title)) > max(8, int(len(norm_title) * 0.2)):
                    continue
                if SequenceMatcher(None, existing_norm, norm_title).ratio() >= 0.92:
                    match_idx = idx
                    break

        if match_idx is not None:
            records[match_idx] = _merge_candidate_records(records[match_idx], item)
            merged_doi = _clean_doi(records[match_idx].get("doi"))
            merged_base_arxiv = _base_arxiv_id(_extract_arxiv_id(records[match_idx]))
            if merged_doi:
                by_doi[merged_doi] = match_idx
            if merged_base_arxiv:
                by_arxiv[merged_base_arxiv] = match_idx
            continue

        idx = len(records)
        records.append(item)
        if doi:
            by_doi[doi] = idx
        if base_arxiv:
            by_arxiv[base_arxiv] = idx
        if norm_title:
            by_title[norm_title] = idx
            title_list.append((norm_title, idx))

    return records


async def recall_and_dedupe_candidates(
    *,
    queries: list[str],
    source: str = "auto",
    arxiv_category: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    target_count: int = 20,
    only_open_access: bool = False,
    only_with_pdf: bool = False,
) -> dict[str, Any]:
    clean_queries = [_clean_search_phrase(q) for q in queries if _clean_search_phrase(q)]
    if not clean_queries and not arxiv_category:
        clean_queries = ["academic paper"]
    effective_source = "auto" if source in {"auto", "all"} else source
    per_query_limit = min(25, max(target_count + 5, 18))
    search_sort = "submitted-desc" if (effective_source in {"auto", "arxiv"} and year_from and year_from >= 2024) else "relevance"

    async def _run_one(q: str) -> dict[str, Any]:
        return await discovery_module.search_discovery(
            q,
            source=effective_source,
            limit=per_query_limit,
            year_from=year_from,
            year_to=year_to,
            arxiv_category=arxiv_category,
            sort=search_sort,
        )

    outcomes = await asyncio.gather(*(_run_one(q) for q in clean_queries[:4]), return_exceptions=True)

    raw_candidates: list[dict[str, Any]] = []
    raw_by_source: dict[str, int] = {}
    errors: list[dict[str, str]] = []
    seen_errors: set[tuple[str, str]] = set()

    for outcome in outcomes:
        if isinstance(outcome, Exception):
            err_key = (effective_source, str(outcome))
            if err_key not in seen_errors:
                seen_errors.add(err_key)
                errors.append({"source": effective_source, "message": str(outcome)})
            continue
        items = outcome.get("results") or outcome.get("items") or []
        for item in items:
            if not isinstance(item, dict):
                continue
            src = str(item.get("source") or effective_source or "unknown")
            raw_by_source[src] = raw_by_source.get(src, 0) + 1
            raw_candidates.append(item)
        for err in outcome.get("errors") or []:
            if isinstance(err, dict):
                src = str(err.get("source") or effective_source)
                msg = str(err.get("message") or "")
                if (src, msg) not in seen_errors:
                    seen_errors.add((src, msg))
                    errors.append({"source": src, "message": msg})

    deduped = _dedupe_and_merge_candidates(raw_candidates)

    filtered: list[dict[str, Any]] = []
    for item in deduped:
        year_int = _parse_year_int(item.get("year") or item.get("submittedAt"))
        if year_from and year_int is not None and year_int < year_from:
            continue
        if year_to and year_int is not None and year_int > year_to:
            continue
        if only_open_access and not item.get("isOpenAccess"):
            continue
        if only_with_pdf and not item.get("pdfUrl"):
            continue
        filtered.append(item)

    caveats: list[str] = []
    if (effective_source in {"auto", "arxiv"} or "arxiv" in raw_by_source) and (year_from or year_to):
        caveats.append("arXiv API 对按上传日期区间直接筛选支持有限，结果中的年份主要依据提交日期过滤，具体版本时间仍以 arXiv 页面为准。")

    return {
        "queries": clean_queries[:4],
        "rawTotal": len(raw_candidates),
        "rawBySource": raw_by_source,
        "dedupedTotal": len(filtered),
        "candidates": filtered,
        "errors": errors,
        "caveats": caveats,
    }


def _heuristic_score_candidate(
    candidate: dict[str, Any],
    *,
    user_intent: str,
    queries: list[str],
    prefer_chinese: bool,
) -> dict[str, Any]:
    title = str(candidate.get("title") or "")
    abstract = str(candidate.get("abstract") or "")
    title_lower = title.lower()
    abstract_lower = abstract.lower()

    phrases = [_compact_text(q).lower() for q in [user_intent, *queries] if _compact_text(q)]
    tokens: list[str] = []
    seen_tok: set[str] = set()
    for phrase in phrases:
        for tok in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}", phrase):
            if tok in _STOP_WORDS or len(tok) < 2 or tok in seen_tok:
                continue
            seen_tok.add(tok)
            tokens.append(tok)

    matched_terms: list[str] = []
    phrase_bonus = 0
    for phrase in phrases:
        if len(phrase) >= 5 and (phrase in title_lower or phrase in abstract_lower):
            phrase_bonus = 24
            break

    title_hits = 0
    abs_hits = 0
    for tok in tokens:
        in_title = tok in title_lower
        in_abs = tok in abstract_lower
        if in_title:
            title_hits += 1
        if in_abs:
            abs_hits += 1
        if (in_title or in_abs) and len(matched_terms) < 4:
            matched_terms.append(tok)

    denom = max(1, min(len(tokens), 5))
    hit_ratio = min(1.0, (title_hits * 1.4 + abs_hits * 0.7) / denom)
    token_score = int(hit_ratio * 42)
    direct_bonus = 18 if (title_hits >= 1 and abs_hits >= 1) else (12 if title_hits >= 1 else (6 if abs_hits >= 1 else 0))
    score = max(35, min(96, 35 + phrase_bonus + direct_bonus + token_score))

    if score >= 80:
        tag = "Highly Relevant"
    elif score >= 55:
        tag = "Moderately Relevant"
    else:
        tag = "Tangential"

    if prefer_chinese:
        if matched_terms:
            reasoning = f"标题与摘要命中核心检索词（{', '.join(matched_terms)}），与检索需求直接相关。"
        else:
            reasoning = "基于候选摘要与检索词的语义及元数据匹配入选。"
    else:
        if matched_terms:
            reasoning = f"Matches key query concepts ({', '.join(matched_terms)}) in title/abstract."
        else:
            reasoning = "Selected based on query metadata and abstract relevance."

    return {"score": score, "tag": tag, "reasoning": reasoning}


async def score_candidates_relevance(
    *,
    user_intent: str,
    queries: list[str],
    candidates: list[dict[str, Any]],
    target_count: int = 20,
    llm_settings: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Score deduplicated candidates against user_intent and return sorted scored items."""
    if not candidates:
        return []

    prefer_chinese = _has_cjk(user_intent)
    # Pre-score with lightweight heuristic if pool is huge so we send top ~45 to LLM
    pool_limit = min(len(candidates), max(target_count * 2, 30), 50)
    if len(candidates) > pool_limit:
        pre_ranked = sorted(
            candidates,
            key=lambda c: _heuristic_score_candidate(
                c, user_intent=user_intent, queries=queries, prefer_chinese=prefer_chinese
            )["score"],
            reverse=True,
        )
        working_pool = pre_ranked[:pool_limit]
    else:
        working_pool = list(candidates)

    scores_by_index: dict[int, dict[str, Any]] = {}

    if _is_llm_callable(llm_settings):
        lang_instruction = (
            "Write `reasoning` in concise natural Chinese (<= 45 Chinese characters)."
            if prefer_chinese
            else "Write `reasoning` in concise natural English (<= 22 words)."
        )
        sys_prompt = (
            "You are a strict academic paper relevance judge.\n"
            "Score each candidate paper from 0 to 100 on how well it addresses the researcher's query.\n"
            "Output ONLY a JSON array where each element has:\n"
            '- "idx": integer matching the candidate index\n'
            '- "score": integer 0..100\n'
            '- "tag": "Highly Relevant" (score >= 80), "Moderately Relevant" (55..79), or "Tangential" (< 55)\n'
            f'- "reasoning": 1 crisp sentence grounded ONLY in the provided title/abstract. {lang_instruction}'
        )
        batch_size = 10
        semaphore = asyncio.Semaphore(4)

        async def _score_batch(start_idx: int, batch: list[dict[str, Any]]) -> None:
            items_payload = []
            for offset, cand in enumerate(batch):
                items_payload.append(
                    {
                        "idx": start_idx + offset,
                        "title": cand.get("title"),
                        "year": cand.get("year"),
                        "venue": cand.get("venue"),
                        "abstract": _compact_text(cand.get("abstract"))[:520] or "(no abstract)",
                    }
                )
            user_prompt = (
                f"Researcher request: {user_intent}\n"
                f"Expanded academic queries: {', '.join(queries)}\n\n"
                f"Candidates JSON:\n{json.dumps(items_payload, ensure_ascii=False)}"
            )
            async with semaphore:
                try:
                    parsed = await _call_llm_json(llm_settings, sys_prompt, user_prompt)
                    if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                        parsed = parsed["items"]
                    if not isinstance(parsed, list):
                        return
                    for entry in parsed:
                        if not isinstance(entry, dict):
                            continue
                        try:
                            idx = int(entry.get("idx"))
                            raw_score = int(round(float(entry.get("score"))))
                        except (TypeError, ValueError):
                            continue
                        if not (start_idx <= idx < start_idx + len(batch)):
                            continue
                        score = max(0, min(100, raw_score))
                        tag = (
                            "Highly Relevant"
                            if score >= 80
                            else ("Moderately Relevant" if score >= 55 else "Tangential")
                        )
                        reasoning = _compact_text(entry.get("reasoning")) or "Matches target research topic."
                        scores_by_index[idx] = {
                            "score": score,
                            "tag": tag,
                            "reasoning": reasoning[:220],
                        }
                except Exception:
                    return

        tasks = [
            _score_batch(i, working_pool[i : i + batch_size])
            for i in range(0, len(working_pool), batch_size)
        ]
        await asyncio.gather(*tasks)

    scored_items: list[dict[str, Any]] = []
    for idx, cand in enumerate(working_pool):
        rel = scores_by_index.get(idx) or _heuristic_score_candidate(
            cand,
            user_intent=user_intent,
            queries=queries,
            prefer_chinese=prefer_chinese,
        )
        scored_items.append({**cand, "_relevance": rel})

    scored_items.sort(
        key=lambda item: (
            int(item["_relevance"]["score"]),
            1 if item.get("abstract") else 0,
            int(item.get("citationCount") or 0),
            _parse_year_int(item.get("year")) or 0,
        ),
        reverse=True,
    )

    above_threshold = [item for item in scored_items if int(item["_relevance"]["score"]) >= 55]
    if above_threshold:
        return above_threshold[:target_count]
    return scored_items[:target_count]


def candidate_to_papertable_row(candidate: dict[str, Any]) -> dict[str, Any]:
    arxiv_id = _extract_arxiv_id(candidate)
    doi = _clean_doi(candidate.get("doi"))
    source = str(candidate.get("source") or "arxiv").strip() or "arxiv"
    url = _compact_text(candidate.get("url")) or (
        f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else (f"https://doi.org/{doi}" if doi else None)
    )
    pdf_urls = discovery_module.collect_pdf_urls(
        candidate.get("pdfUrl"),
        *(candidate.get("pdfUrls") or []),
        arxiv_id=arxiv_id,
    )
    pdf_url = pdf_urls[0] if pdf_urls else None
    authors = [
        {"name": _compact_text(a.get("name")), "role": "author"}
        for a in (candidate.get("authors") or [])
        if isinstance(a, dict) and _compact_text(a.get("name"))
    ]
    year_int = _parse_year_int(candidate.get("year") or candidate.get("submittedAt"))
    rel = candidate.get("_relevance") or {
        "score": 80,
        "tag": "Highly Relevant",
        "reasoning": "与当前检索主题高度相关。",
    }
    return {
        "rowId": _build_row_id(candidate),
        "title": _compact_text(candidate.get("title")) or "Untitled Paper",
        "authors": authors,
        "year": year_int,
        "source": source,
        "docType": _infer_doc_type(candidate),
        "isOpenAccess": bool(candidate.get("isOpenAccess") or pdf_url),
        "venue": _compact_text(candidate.get("venue")) or None,
        "comment": _compact_text(candidate.get("comment")) or None,
        "doi": doi,
        "arxivId": arxiv_id,
        "url": url,
        "pdfUrl": pdf_url,
        "pdfUrls": pdf_urls,
        "citationCount": candidate.get("citationCount") if isinstance(candidate.get("citationCount"), int) else None,
        "abstract": _compact_text(candidate.get("abstract")) or None,
        "submittedAt": _compact_text(candidate.get("submittedAt")) or None,
        "categories": candidate.get("categories") if isinstance(candidate.get("categories"), list) else [],
        "localPaperId": candidate.get("existingPaperId"),
        "localPaperTitle": candidate.get("existingPaperTitle"),
        "relevance": {
            "score": int(rel.get("score") or 0),
            "tag": str(rel.get("tag") or "Moderately Relevant"),
            "reasoning": _compact_text(rel.get("reasoning")),
        },
        "customCells": {},
    }


def refresh_papertable_rows_local_matches(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    paper_rows = conn.execute("SELECT id, title, doi, arxiv_id FROM papers").fetchall()
    by_doi: dict[str, tuple[int, str]] = {}
    by_arxiv_base: dict[str, tuple[int, str]] = {}
    by_title: dict[str, tuple[int, str]] = {}
    for p in paper_rows:
        pid = int(p["id"])
        ptitle = str(p["title"] or "")
        doi = _clean_doi(p["doi"])
        if doi:
            by_doi[doi] = (pid, ptitle)
        arxiv_base = _base_arxiv_id(p["arxiv_id"])
        if arxiv_base:
            by_arxiv_base[arxiv_base] = (pid, ptitle)
        nt = _normalize_title_key(ptitle)
        if nt:
            by_title[nt] = (pid, ptitle)

    updated: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        matched: tuple[int, str] | None = None
        doi = _clean_doi(item.get("doi"))
        arxiv_id = _extract_arxiv_id(item)
        if arxiv_id and not item.get("arxivId"):
            item["arxivId"] = arxiv_id
        pdf_urls = discovery_module.collect_pdf_urls(
            item.get("pdfUrl"),
            *(item.get("pdfUrls") or []),
            arxiv_id=arxiv_id,
        )
        if pdf_urls:
            if not item.get("pdfUrl"):
                item["pdfUrl"] = pdf_urls[0]
            item["pdfUrls"] = pdf_urls
            if not item.get("isOpenAccess"):
                item["isOpenAccess"] = True
        arxiv_base = _base_arxiv_id(arxiv_id)
        nt = _normalize_title_key(str(item.get("title") or ""))
        if doi and doi in by_doi:
            matched = by_doi[doi]
        elif arxiv_base and arxiv_base in by_arxiv_base:
            matched = by_arxiv_base[arxiv_base]
        elif nt and nt in by_title:
            matched = by_title[nt]
        if matched:
            item["localPaperId"] = matched[0]
            item["localPaperTitle"] = matched[1]
        else:
            item["localPaperId"] = None
            item["localPaperTitle"] = None
        updated.append(item)
    return updated


def papertable_row_to_discovery_candidate(row: dict[str, Any]) -> dict[str, Any]:
    arxiv_id = _extract_arxiv_id(row)
    pdf_urls = discovery_module.collect_pdf_urls(
        row.get("pdfUrl"),
        *(row.get("pdfUrls") or []),
        arxiv_id=arxiv_id,
    )
    return {
        "source": row.get("source") or "discovery",
        "externalId": arxiv_id or row.get("doi") or row.get("rowId"),
        "title": row.get("title"),
        "authors": row.get("authors") or [],
        "year": str(row["year"]) if row.get("year") else None,
        "doi": row.get("doi"),
        "arxiv_id": arxiv_id,
        "venue": row.get("venue"),
        "comment": row.get("comment"),
        "abstract": row.get("abstract"),
        "url": row.get("url"),
        "pdfUrl": pdf_urls[0] if pdf_urls else None,
        "pdfUrls": pdf_urls,
        "citationCount": row.get("citationCount"),
        "isOpenAccess": bool(row.get("isOpenAccess") or pdf_urls),
        "submittedAt": row.get("submittedAt"),
        "categories": row.get("categories") or [],
    }


def _papertable_row_to_api(conn: sqlite3.Connection, db_row: sqlite3.Row) -> dict[str, Any]:
    data = row_to_dict(db_row)
    rows = json_load(data.get("rows_json"), [])
    hydrated_rows = refresh_papertable_rows_local_matches(conn, rows if isinstance(rows, list) else [])
    columns = json_load(data.get("columns_json"), DEFAULT_PAPERTABLE_COLUMNS)
    query_meta = json_load(data.get("query_meta_json"), {})
    suggestions = json_load(data.get("suggestions_json"), [])
    return {
        "id": data["id"],
        "sessionId": data["session_id"],
        "messageId": data.get("message_id"),
        "turnId": data.get("turn_id"),
        "name": data["name"],
        "title": data.get("title") or data["name"],
        "rowCount": len(hydrated_rows),
        "queryMeta": query_meta if isinstance(query_meta, dict) else {},
        "columns": columns if isinstance(columns, list) and columns else DEFAULT_PAPERTABLE_COLUMNS,
        "rows": hydrated_rows,
        "suggestions": suggestions if isinstance(suggestions, list) else [],
        "createdAt": data["created_at"],
        "updatedAt": data["updated_at"],
    }


def create_papertable(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    message_id: int | None,
    turn_id: str | None,
    name: str,
    title: str,
    query_meta: dict[str, Any],
    rows: list[dict[str, Any]],
    suggestions: list[str] | None = None,
    columns: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    table_id = f"pt_{uuid.uuid4().hex[:12]}"
    now = now_iso()
    hydrated_rows = refresh_papertable_rows_local_matches(conn, rows)
    clean_name = name if name.lower().endswith(".papertable") else _slugify_table_name(name)
    cols = columns or DEFAULT_PAPERTABLE_COLUMNS
    sugg = [str(s).strip() for s in (suggestions or []) if str(s).strip()][:4]

    conn.execute(
        """
        INSERT INTO agent_papertables(
            id, session_id, message_id, turn_id, name, title,
            query_meta_json, columns_json, rows_json, suggestions_json,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            table_id,
            session_id,
            message_id,
            turn_id,
            clean_name,
            title or clean_name,
            json_dump(query_meta),
            json_dump(cols),
            json_dump(hydrated_rows),
            json_dump(sugg),
            now,
            now,
        ),
    )
    row = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    return _papertable_row_to_api(conn, row)


def list_session_papertables(conn: sqlite3.Connection, session_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM agent_papertables WHERE session_id = ? ORDER BY updated_at DESC, created_at DESC",
        (session_id,),
    ).fetchall()
    return [_papertable_row_to_api(conn, row) for row in rows]


def get_papertable(conn: sqlite3.Connection, table_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="文献表（Papertable）不存在。")
    return _papertable_row_to_api(conn, row)


def update_papertable_meta(conn: sqlite3.Connection, table_id: str, *, name: str | None = None, title: str | None = None) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="文献表（Papertable）不存在。")
    updates: list[str] = []
    params: list[Any] = []
    if name is not None and name.strip():
        updates.append("name = ?")
        params.append(_slugify_table_name(name.strip()))
    if title is not None and title.strip():
        updates.append("title = ?")
        params.append(title.strip()[:120])
    if updates:
        updates.append("updated_at = ?")
        params.append(now_iso())
        params.append(table_id)
        conn.execute(f"UPDATE agent_papertables SET {', '.join(updates)} WHERE id = ?", params)
    updated = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    return _papertable_row_to_api(conn, updated)


def delete_papertable(conn: sqlite3.Connection, table_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="文献表（Papertable）不存在。")
    conn.execute("DELETE FROM agent_papertables WHERE id = ?", (table_id,))
    return {"deleted": True, "id": table_id}


def delete_papertable_row(conn: sqlite3.Connection, table_id: str, row_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="文献表（Papertable）不存在。")
    rows = json_load(row["rows_json"], [])
    if not isinstance(rows, list):
        rows = []
    next_rows = [item for item in rows if isinstance(item, dict) and str(item.get("rowId") or "") != row_id]
    if len(next_rows) == len(rows):
        raise HTTPException(status_code=404, detail="文献行不存在。")
    conn.execute(
        "UPDATE agent_papertables SET rows_json = ?, updated_at = ? WHERE id = ?",
        (json_dump(next_rows), now_iso(), table_id),
    )
    updated = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    return _papertable_row_to_api(conn, updated)


def _build_suggestions(*, user_intent: str, row_count: int, has_pdf_count: int) -> list[str]:
    if row_count <= 0:
        return [
            "放宽年份或关键词范围重新检索",
            "改用更通用的英文学术术语再搜一次",
        ]
    suggestions = [
        f"按研究方法、使用数据集和评价指标提取分析这 {row_count} 篇论文",
        "只保留相关性评分 >= 85 且提供 PDF 的论文",
        f"对比其中评分最高的前 5 篇论文的核心差异",
    ]
    if has_pdf_count == 0:
        suggestions[1] = "只保留相关性评分 >= 85 的高相关论文"
    return suggestions[:3]


def normalize_column_specs(raw_columns: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen_keys: set[str] = {"paper", "relevance", "abstract"}
    for item in raw_columns or []:
        raw_key = ""
        raw_label = ""
        raw_desc = ""
        if isinstance(item, str):
            raw_key = item.strip()
            raw_label = item.strip()
        elif isinstance(item, dict):
            raw_key = str(item.get("key") or "").strip()
            raw_label = str(item.get("label") or raw_key).strip()
            raw_desc = str(item.get("description") or "").strip()
        if not raw_label and not raw_key:
            continue

        alias_hit = _PRESET_ALIASES.get(raw_key.lower()) or _PRESET_ALIASES.get(raw_label.lower())
        if alias_hit and alias_hit in PRESET_PAPERTABLE_COLUMNS:
            preset = PRESET_PAPERTABLE_COLUMNS[alias_hit]
            key = preset["key"]
            label = preset["label"] if (not raw_label or raw_label.lower() in _PRESET_ALIASES) else raw_label
            desc = raw_desc or preset["description"]
        else:
            label = raw_label or raw_key
            slug = re.sub(r"[^a-z0-9]+", "_", (raw_key or label).lower()).strip("_")
            if len(slug) < 2 or slug in {"paper", "relevance", "abstract"}:
                slug = f"col_{hashlib.sha1(label.encode('utf-8')).hexdigest()[:8]}"
            key = slug[:36]
            desc = raw_desc or f"从论文标题、摘要及可用正文中提取「{label}」相关信息。"

        if key in seen_keys:
            continue
        seen_keys.add(key)
        normalized.append(
            {
                "key": key,
                "label": label[:60],
                "kind": "custom",
                "description": desc[:260],
                "width": 250,
            }
        )
    return normalized


def _load_local_paper_excerpts(conn: sqlite3.Connection, paper_ids: list[int]) -> dict[int, str]:
    clean_ids = sorted({int(pid) for pid in paper_ids if pid})
    if not clean_ids:
        return {}
    placeholders = ",".join("?" for _ in clean_ids)
    excerpts: dict[int, str] = {}

    sec_rows = conn.execute(
        f"""
        SELECT paper_id, title, text
        FROM paper_sections
        WHERE paper_id IN ({placeholders})
        ORDER BY paper_id ASC, section_order ASC
        """,
        clean_ids,
    ).fetchall()
    by_paper_sec: dict[int, list[tuple[str, str]]] = {}
    for sr in sec_rows:
        txt = _compact_text(sr["text"])
        if txt:
            by_paper_sec.setdefault(int(sr["paper_id"]), []).append((str(sr["title"] or ""), txt))

    for pid, sec_list in by_paper_sec.items():
        prioritized = [
            f"[{t}] {body[:700]}"
            for t, body in sec_list
            if any(k in t.lower() for k in ("method", "approach", "experiment", "evaluat", "dataset", "result", "conclusion", "limitation", "方法", "实验"))
        ]
        chosen = prioritized if prioritized else [f"[{t}] {body[:700]}" for t, body in sec_list[:4]]
        excerpts[pid] = "\n".join(chosen)[:2400]

    missing_ids = [pid for pid in clean_ids if pid not in excerpts]
    if missing_ids:
        m_ph = ",".join("?" for _ in missing_ids)
        file_rows = conn.execute(
            f"""
            SELECT paper_id, parsed_text
            FROM paper_files
            WHERE paper_id IN ({m_ph}) AND parsed_text IS NOT NULL AND parsed_text != ''
            ORDER BY id ASC
            """,
            missing_ids,
        ).fetchall()
        for fr in file_rows:
            pid = int(fr["paper_id"])
            if pid not in excerpts:
                excerpts[pid] = _compact_text(fr["parsed_text"])[:2400]
    return excerpts


def _heuristic_extract_cell(
    row: dict[str, Any],
    col: dict[str, Any],
    local_excerpt: str = "",
) -> str:
    key = str(col.get("key") or "").lower()
    label = str(col.get("label") or "")
    abstract = _compact_text(row.get("abstract"))
    comment = _compact_text(row.get("comment"))
    corpus = "\n".join(part for part in (comment, abstract, local_excerpt) if part)
    if not corpus:
        return "摘要与正文暂缺"

    if key == "code" or "代码" in label or "code" in label.lower():
        urls = re.findall(r"https?://(?:github\.com|gitlab\.com|huggingface\.co)/[^\s,;)>]+", corpus, flags=re.I)
        if urls:
            return ", ".join(dict.fromkeys(urls[:2]))
        if re.search(r"\b(code|implementation|weights|checkpoint)s?\s+(?:are|is|will be)\s+(?:available|released|open[- ]sourced)\b", corpus, flags=re.I):
            return "文中声明将/已开源代码（未附直链）"
        return "摘要/备注未提及开源链接"

    if key == "datasets" or "数据集" in label or "dataset" in label.lower():
        known = re.findall(
            r"\b(?:Fashion-?IQ|CIRR|CIRCO|ImageNet(?:-1K)?|MS-?COCO|COCO|Flickr30k|MMLU|GSM8K|HotpotQA|BEIR|SQuAD|LAION|WebLI|ChartQA|DocVQA|SciBench|RefCOCO(?:\+|g)?|OVD|LVIS)\b",
            corpus,
        )
        if known:
            return "、".join(dict.fromkeys(known[:6]))
        sent = re.search(r"[^.]*\b(?:datasets?|benchmarks?|evaluated on|experiments on)\b[^.]*\.", corpus, flags=re.I)
        if sent:
            return _compact_text(sent.group(0))[:140]
        return "摘要未明确提及具体数据集"

    if key == "metrics" or "指标" in label or "metric" in label.lower():
        hits = re.findall(
            r"\b(?:Recall@\d+|R@\d+|mAP|NDCG(?:@\d+)?|F1(?:-score)?|Accuracy|Acc|BLEU|ROUGE(?:-[L12])?|IoU|FID|CLIPScore)\b(?:\s*[:=]?\s*\d+(?:\.\d+)?%?)?",
            corpus,
            flags=re.I,
        )
        if hits:
            return "、".join(dict.fromkeys(hits[:6]))
        pct = re.search(r"[^.]*\b\d+(?:\.\d+)?%[^.]*\.", corpus)
        if pct:
            return _compact_text(pct.group(0))[:140]
        return "摘要未列出具体数值指标"

    if key == "limitations" or "局限" in label or "limitation" in label.lower():
        sent = re.search(r"[^.]*\b(?:limitation|however|bottleneck|drawback|challenge|future work|assume|overhead)\b[^.]*\.", corpus, flags=re.I)
        if sent:
            return _compact_text(sent.group(0))[:150]
        return "摘要未明确讨论局限性"

    if key in {"method", "contribution"} or "方法" in label or "贡献" in label:
        sent = re.search(r"[^.]*\b(?:we propose|we introduce|we present|our approach|our framework|novel)\b[^.]*\.", corpus, flags=re.I)
        if sent:
            return _compact_text(sent.group(0))[:160]
        reasoning = _compact_text((row.get("relevance") or {}).get("reasoning"))
        if reasoning:
            return reasoning[:160]

    # Generic sentence snippet fallback
    sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", corpus) if len(s.strip()) >= 20]
    return sentences[0][:150] if sentences else "摘要未明确提及"


async def stream_extract_papertable_columns(
    *,
    conn_factory: Callable[[], sqlite3.Connection],
    table_id: str,
    columns_input: list[Any],
    overwrite: bool = False,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Add custom columns to a Papertable and stream extracted cell batches via SSE."""
    target_cols = normalize_column_specs(columns_input)
    if not target_cols:
        raise HTTPException(status_code=400, detail="请至少指定一个有效的分析列名。")

    with conn_factory() as conn:
        table = get_papertable(conn, table_id)
        fast_llm = _resolve_fast_llm_settings(conn)
        existing_cols: list[dict[str, Any]] = list(table.get("columns") or DEFAULT_PAPERTABLE_COLUMNS)
        existing_by_key = {str(c.get("key")): c for c in existing_cols}

        cols_to_extract: list[dict[str, Any]] = []
        for col in target_cols:
            key = col["key"]
            if key not in existing_by_key:
                existing_cols.append(col)
                existing_by_key[key] = col
                cols_to_extract.append(col)
            elif overwrite:
                existing_by_key[key].update(col)
                cols_to_extract.append(existing_by_key[key])

        rows: list[dict[str, Any]] = list(table.get("rows") or [])
        local_ids = [int(r["localPaperId"]) for r in rows if r.get("localPaperId")]
        local_excerpts = _load_local_paper_excerpts(conn, local_ids)

        pending_rows: list[dict[str, Any]] = []
        for row in rows:
            custom_cells = dict(row.get("customCells") or {})
            row_needs_work = False
            for col in cols_to_extract or target_cols:
                ckey = col["key"]
                prev_cell = custom_cells.get(ckey)
                if overwrite or not isinstance(prev_cell, dict) or prev_cell.get("status") != "ready":
                    custom_cells[ckey] = {"value": "", "status": "pending"}
                    row_needs_work = True
            row["customCells"] = custom_cells
            if row_needs_work:
                pending_rows.append(row)

        now = now_iso()
        conn.execute(
            "UPDATE agent_papertables SET columns_json = ?, rows_json = ?, updated_at = ? WHERE id = ?",
            (json_dump(existing_cols), json_dump(rows), now, table_id),
        )
        initial_table = get_papertable(conn, table_id)

    yield ("papertable_updated", initial_table)

    effective_cols = cols_to_extract or target_cols
    if not pending_rows:
        return

    prefer_chinese = _has_cjk(" ".join(str(c.get("label") or "") for c in effective_cols)) or _has_cjk(
        str((initial_table.get("queryMeta") or {}).get("userIntent") or "")
    )
    use_llm = _is_llm_callable(fast_llm)
    batch_size = 3
    semaphore = asyncio.Semaphore(3)

    async def _extract_batch(batch_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        updates: list[dict[str, Any]] = []
        llm_map: dict[str, dict[str, str]] = {}

        if use_llm and fast_llm is not None:
            col_spec_text = "\n".join(
                f'- "{c["key"]}" ({c["label"]}): {c.get("description") or c["label"]}'
                for c in effective_cols
            )
            lang_note = (
                "Write values concisely in Chinese (<= 85 Chinese characters per cell, keep exact English dataset/method/metric names and URLs)."
                if prefer_chinese
                else "Write values concisely in English (<= 35 words per cell)."
            )
            sys_prompt = (
                "You are an academic information extraction assistant.\n"
                "For each paper, extract strictly factual values for the requested columns using ONLY the provided title, comment, abstract, and PDF excerpt.\n"
                "If a paper does not state the requested info, write \"摘要未提及\" (or \"Not stated\" in English) — NEVER invent metrics or datasets.\n"
                f"{lang_note}\n"
                'Output ONLY a JSON array: [{"rowId": "...", "cells": {"col_key": "extracted value"}}].'
            )
            papers_payload = []
            for r in batch_rows:
                pid = r.get("localPaperId")
                excerpt = local_excerpts.get(int(pid), "") if pid else ""
                papers_payload.append(
                    {
                        "rowId": r["rowId"],
                        "title": r.get("title"),
                        "year": r.get("year"),
                        "venue": r.get("venue"),
                        "comment": r.get("comment") or "",
                        "abstract": _compact_text(r.get("abstract"))[:900] or "(no abstract)",
                        "localPdfExcerpt": excerpt[:1400] if excerpt else "",
                    }
                )
            user_prompt = (
                f"Columns to extract:\n{col_spec_text}\n\n"
                f"Papers JSON:\n{json.dumps(papers_payload, ensure_ascii=False)}"
            )
            async with semaphore:
                try:
                    parsed = await _call_llm_json(fast_llm, sys_prompt, user_prompt)
                    if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                        parsed = parsed["items"]
                    if isinstance(parsed, list):
                        for entry in parsed:
                            if not isinstance(entry, dict):
                                continue
                            rid = str(entry.get("rowId") or "").strip()
                            cells = entry.get("cells")
                            if rid and isinstance(cells, dict):
                                llm_map[rid] = {str(k): _compact_text(v)[:360] for k, v in cells.items()}
                except Exception:
                    llm_map = {}

        for r in batch_rows:
            rid = str(r["rowId"])
            pid = r.get("localPaperId")
            excerpt = local_excerpts.get(int(pid), "") if pid else ""
            row_cells: dict[str, dict[str, str]] = {}
            llm_row = llm_map.get(rid, {})
            for col in effective_cols:
                ckey = col["key"]
                val = llm_row.get(ckey)
                if not val:
                    val = _heuristic_extract_cell(r, col, local_excerpt=excerpt)
                row_cells[ckey] = {"value": val, "status": "ready"}
            updates.append({"rowId": rid, "cells": row_cells})
        return updates

    tasks = [
        asyncio.create_task(_extract_batch(pending_rows[i : i + batch_size]))
        for i in range(0, len(pending_rows), batch_size)
    ]

    for coro in asyncio.as_completed(tasks):
        batch_updates = await coro
        updates_by_row = {u["rowId"]: u["cells"] for u in batch_updates}
        with conn_factory() as conn:
            latest = get_papertable(conn, table_id)
            cur_rows = list(latest.get("rows") or [])
            for r in cur_rows:
                rid = str(r.get("rowId") or "")
                if rid in updates_by_row:
                    cc = dict(r.get("customCells") or {})
                    cc.update(updates_by_row[rid])
                    r["customCells"] = cc
            conn.execute(
                "UPDATE agent_papertables SET rows_json = ?, updated_at = ? WHERE id = ?",
                (json_dump(cur_rows), now_iso(), table_id),
            )
        yield ("papertable_cell_delta", {"tableId": table_id, "updates": batch_updates})

    with conn_factory() as conn:
        final_table = get_papertable(conn, table_id)
    yield ("papertable_updated", final_table)


def delete_papertable_column(conn: sqlite3.Connection, table_id: str, column_key: str) -> dict[str, Any]:
    if column_key in {"paper", "relevance", "abstract"}:
        raise HTTPException(status_code=400, detail="内置基础列不可删除。")
    row = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="文献表（Papertable）不存在。")
    columns = json_load(row["columns_json"], DEFAULT_PAPERTABLE_COLUMNS)
    next_columns = [c for c in columns if isinstance(c, dict) and str(c.get("key")) != column_key]
    if len(next_columns) == len(columns):
        raise HTTPException(status_code=404, detail="指定的自定义列不存在。")
    rows = json_load(row["rows_json"], [])
    for item in rows:
        if isinstance(item, dict) and isinstance(item.get("customCells"), dict):
            item["customCells"].pop(column_key, None)
    conn.execute(
        "UPDATE agent_papertables SET columns_json = ?, rows_json = ?, updated_at = ? WHERE id = ?",
        (json_dump(next_columns), json_dump(rows), now_iso(), table_id),
    )
    updated = conn.execute("SELECT * FROM agent_papertables WHERE id = ?", (table_id,)).fetchone()
    return _papertable_row_to_api(conn, updated)


def filter_papertable_rows(
    conn: sqlite3.Connection,
    *,
    table_id: str,
    min_score: int | None = None,
    max_score: int | None = None,
    relevance_tags: list[str] | None = None,
    sources: list[str] | None = None,
    doc_types: list[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    require_pdf: bool | None = None,
    require_open_access: bool | None = None,
    require_in_library: bool | None = None,
    include_keywords: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
    keep_row_ids: list[str] | None = None,
    remove_row_ids: list[str] | None = None,
    sort_by: str | None = None,
    limit: int | None = None,
    save_as_new_table: bool = False,
    new_table_name: str | None = None,
) -> dict[str, Any]:
    table = get_papertable(conn, table_id)
    rows = list(table.get("rows") or [])
    before_count = len(rows)

    tag_set = {t.strip().lower() for t in (relevance_tags or []) if t.strip()}
    src_set = {s.strip().lower() for s in (sources or []) if s.strip()}
    doc_set = {d.strip().lower() for d in (doc_types or []) if d.strip()}
    inc_kws = [k.strip().lower() for k in (include_keywords or []) if k.strip()]
    exc_kws = [k.strip().lower() for k in (exclude_keywords or []) if k.strip()]
    keep_set = {str(r).strip() for r in (keep_row_ids or []) if str(r).strip()}
    remove_set = {str(r).strip() for r in (remove_row_ids or []) if str(r).strip()}

    def _row_haystack(r: dict[str, Any]) -> str:
        parts = [
            str(r.get("title") or ""),
            str(r.get("abstract") or ""),
            str(r.get("venue") or ""),
            str(r.get("comment") or ""),
            str((r.get("relevance") or {}).get("reasoning") or ""),
            " ".join(str(a.get("name") or "") for a in (r.get("authors") or []) if isinstance(a, dict)),
        ]
        cc = r.get("customCells") or {}
        if isinstance(cc, dict):
            for cell in cc.values():
                if isinstance(cell, dict) and cell.get("value"):
                    parts.append(str(cell["value"]))
        return " ".join(parts).lower()

    filtered: list[dict[str, Any]] = []
    for r in rows:
        rid = str(r.get("rowId") or "")
        if keep_set and rid not in keep_set:
            continue
        if rid in remove_set:
            continue
        rel = r.get("relevance") or {}
        score = int(rel.get("score") or 0)
        tag = str(rel.get("tag") or "").lower()
        if min_score is not None and score < min_score:
            continue
        if max_score is not None and score > max_score:
            continue
        if tag_set and tag not in tag_set:
            continue
        if src_set and str(r.get("source") or "").lower() not in src_set:
            continue
        if doc_set and str(r.get("docType") or "").lower() not in doc_set:
            continue
        row_year = _parse_year_int(r.get("year") or r.get("submittedAt"))
        if year_from is not None and (row_year is None or row_year < year_from):
            continue
        if year_to is not None and (row_year is None or row_year > year_to):
            continue
        if require_pdf is True and not r.get("pdfUrl"):
            continue
        if require_pdf is False and r.get("pdfUrl"):
            continue
        if require_open_access is True and not r.get("isOpenAccess"):
            continue
        if require_in_library is True and not r.get("localPaperId"):
            continue
        if require_in_library is False and r.get("localPaperId"):
            continue
        if inc_kws or exc_kws:
            hay = _row_haystack(r)
            if inc_kws and not any(kw in hay for kw in inc_kws):
                continue
            if exc_kws and any(kw in hay for kw in exc_kws):
                continue
        filtered.append(r)

    if sort_by == "score-desc":
        filtered.sort(key=lambda r: int((r.get("relevance") or {}).get("score") or 0), reverse=True)
    elif sort_by == "year-desc":
        filtered.sort(key=lambda r: _parse_year_int(r.get("year")) or 0, reverse=True)
    elif sort_by == "citations-desc":
        filtered.sort(key=lambda r: int(r.get("citationCount") or 0), reverse=True)

    if limit is not None and limit > 0:
        filtered = filtered[: int(limit)]

    if before_count > 0 and len(filtered) == 0:
        return {
            "ok": False,
            "papertable": table,
            "createdNew": False,
            "beforeCount": before_count,
            "afterCount": 0,
            "removedCount": 0,
            "message": f"按当前条件筛选命中 0 篇论文，已保留原表（{before_count} 篇）未作修改。",
        }

    if save_as_new_table:
        base_name = new_table_name or f"{table['name'].removesuffix('.papertable')}_filtered"
        qmeta = {**(table.get("queryMeta") or {}), "filteredFrom": table["id"]}
        created = create_papertable(
            conn,
            session_id=table["sessionId"],
            message_id=table.get("messageId"),
            turn_id=table.get("turnId"),
            name=_slugify_table_name(base_name),
            title=f"{table.get('title') or table['name']}（筛选）",
            query_meta=qmeta,
            rows=filtered,
            suggestions=table.get("suggestions") or [],
            columns=table.get("columns") or DEFAULT_PAPERTABLE_COLUMNS,
        )
        return {
            "ok": True,
            "papertable": created,
            "createdNew": True,
            "beforeCount": before_count,
            "afterCount": len(filtered),
            "removedCount": before_count - len(filtered),
            "message": f"已生成筛选后的新文献表 {created['name']}（保留 {len(filtered)}/{before_count} 篇）。",
        }

    qmeta = {**(table.get("queryMeta") or {})}
    funnel = dict(qmeta.get("funnel") or {})
    funnel["finalCount"] = len(filtered)
    funnel["withPdfCount"] = sum(1 for r in filtered if r.get("pdfUrl"))
    qmeta["funnel"] = funnel
    conn.execute(
        "UPDATE agent_papertables SET rows_json = ?, query_meta_json = ?, updated_at = ? WHERE id = ?",
        (json_dump(filtered), json_dump(qmeta), now_iso(), table_id),
    )
    updated_table = get_papertable(conn, table_id)
    return {
        "ok": True,
        "papertable": updated_table,
        "createdNew": False,
        "beforeCount": before_count,
        "afterCount": len(filtered),
        "removedCount": before_count - len(filtered),
        "message": f"已筛选更新 {updated_table['name']}：保留 {len(filtered)} 篇，移除 {before_count - len(filtered)} 篇。",
    }


async def run_search_and_rank_pipeline(
    *,
    conn_factory: Callable[[], sqlite3.Connection],
    session_id: str,
    message_id: int | None,
    turn_id: str | None,
    user_intent: str,
    queries: list[str] | None = None,
    source: str = "auto",
    arxiv_category: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    target_count: int = 20,
    only_open_access: bool = False,
    only_with_pdf: bool = False,
    table_name: str | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    with conn_factory() as conn:
        fast_llm = _resolve_fast_llm_settings(conn)

    if on_progress:
        await on_progress("expanding", "正在解析检索意图并扩展英文学术检索词...")

    plan = await expand_literature_queries(
        user_intent=user_intent,
        provided_queries=queries,
        year_from=year_from,
        year_to=year_to,
        target_count=target_count,
        table_name=table_name,
        llm_settings=fast_llm,
    )
    expanded_queries: list[str] = plan["expandedQueries"]
    resolved_year_from = plan["yearFrom"]
    resolved_year_to = plan["yearTo"]
    resolved_count = plan["targetCount"]
    resolved_table_name = plan["tableName"]

    source_desc = "arXiv / OpenAlex / Semantic Scholar" if source in {"auto", "all"} else source
    if on_progress:
        await on_progress(
            "recalling",
            f"正在并发检索 {source_desc}（{len(expanded_queries)} 组扩展检索词）...",
        )

    recall = await recall_and_dedupe_candidates(
        queries=expanded_queries,
        source=source,
        arxiv_category=arxiv_category,
        year_from=resolved_year_from,
        year_to=resolved_year_to,
        target_count=resolved_count,
        only_open_access=only_open_access,
        only_with_pdf=only_with_pdf,
    )
    candidates = recall["candidates"]

    if on_progress:
        await on_progress(
            "scoring",
            f"已召回 {recall['rawTotal']} 篇（去重后 {recall['dedupedTotal']} 篇），正在进行 AI 相关性评分与排序...",
        )

    scored = await score_candidates_relevance(
        user_intent=user_intent,
        queries=expanded_queries,
        candidates=candidates,
        target_count=resolved_count,
        llm_settings=fast_llm,
    )

    rows = [candidate_to_papertable_row(item) for item in scored]
    relevance_counts: dict[str, int] = {
        "Highly Relevant": sum(1 for r in rows if r["relevance"]["tag"] == "Highly Relevant"),
        "Moderately Relevant": sum(1 for r in rows if r["relevance"]["tag"] == "Moderately Relevant"),
        "Tangential": sum(1 for r in rows if r["relevance"]["tag"] == "Tangential"),
    }
    has_pdf_count = sum(1 for r in rows if r.get("pdfUrl"))
    display_title = _compact_text(user_intent)[:64] or resolved_table_name
    query_meta = {
        "userIntent": user_intent,
        "expandedQueries": expanded_queries,
        "source": source,
        "arxivCategory": arxiv_category,
        "yearFrom": resolved_year_from,
        "yearTo": resolved_year_to,
        "targetCount": resolved_count,
        "funnel": {
            "rawTotal": recall["rawTotal"],
            "rawBySource": recall["rawBySource"],
            "dedupedTotal": recall["dedupedTotal"],
            "finalCount": len(rows),
            "relevanceCounts": relevance_counts,
            "withPdfCount": has_pdf_count,
        },
        "errors": recall["errors"],
        "caveats": recall["caveats"],
    }
    suggestions = _build_suggestions(
        user_intent=user_intent,
        row_count=len(rows),
        has_pdf_count=has_pdf_count,
    )

    with conn_factory() as conn:
        papertable = create_papertable(
            conn,
            session_id=session_id,
            message_id=message_id,
            turn_id=turn_id,
            name=resolved_table_name,
            title=display_title,
            query_meta=query_meta,
            rows=rows,
            suggestions=suggestions,
        )

    if on_progress:
        await on_progress("done", f"已生成文献表 {papertable['name']}（{len(rows)} 篇）")

    return papertable
