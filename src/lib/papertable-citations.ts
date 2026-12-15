import type { Author, PaperTable, PaperTableRow } from "../types";
import { csvCell } from "./utils";

export type CitationFormat = "bibtex" | "gbt7714" | "apa" | "mla";

function authorNames(authors: Author[] | undefined): string[] {
  return (authors ?? []).map((a) => (a?.name ?? "").trim()).filter(Boolean);
}

function splitNameParts(fullName: string): { first: string; last: string } {
  const clean = fullName.trim().replace(/\s+/g, " ");
  if (!clean) {
    return { first: "", last: "" };
  }
  if (clean.includes(",")) {
    const [last, first] = clean.split(",", 2).map((p) => p.trim());
    return { first: first || "", last: last || "" };
  }
  const parts = clean.split(" ");
  if (parts.length === 1) {
    return { first: "", last: parts[0] };
  }
  return {
    first: parts.slice(0, -1).join(" "),
    last: parts[parts.length - 1]
  };
}

function initialsFromFirst(first: string): string {
  return first
    .split(/[\s-]+/)
    .filter(Boolean)
    .map((p) => `${p[0].toUpperCase()}.`)
    .join(" ");
}

function formatGbtAuthor(fullName: string): string {
  // For CJK names keep intact; for Latin names use SURNAME F I
  if (/[\u4e00-\u9fff]/.test(fullName)) {
    return fullName.trim();
  }
  const { first, last } = splitNameParts(fullName);
  const initials = first
    .split(/[\s-]+/)
    .filter(Boolean)
    .map((p) => p[0].toUpperCase())
    .join(" ");
  return [last.toUpperCase(), initials].filter(Boolean).join(" ");
}

function formatApaAuthor(fullName: string): string {
  if (/[\u4e00-\u9fff]/.test(fullName)) {
    return fullName.trim();
  }
  const { first, last } = splitNameParts(fullName);
  const initials = initialsFromFirst(first);
  return initials ? `${last}, ${initials}` : last;
}

function buildBibtexKey(row: PaperTableRow): string {
  const names = authorNames(row.authors);
  const firstLast = names[0] ? splitNameParts(names[0]).last.toLowerCase().replace(/[^a-z0-9]/g, "") : "paper";
  const year = row.year ? String(row.year) : "nd";
  const titleWord = (row.title || "work")
    .toLowerCase()
    .split(/\s+/)
    .map((w) => w.replace(/[^a-z0-9]/g, ""))
    .find((w) => w.length >= 4) ?? "ref";
  return `${firstLast || "paper"}${year}${titleWord}`;
}

export function formatPaperTableRowCitation(row: PaperTableRow, format: CitationFormat): string {
  const names = authorNames(row.authors);
  const yearText = row.year ? String(row.year) : "n.d.";
  const title = (row.title || "Untitled").trim();
  const venue = (row.venue || (row.source === "arxiv" ? "arXiv" : "Preprint")).trim();
  const link = row.doi ? `https://doi.org/${row.doi}` : row.url || row.pdfUrl || "";

  if (format === "bibtex") {
    const key = buildBibtexKey(row);
    const entryType = row.docType === "Conference" ? "inproceedings" : "article";
    const lines: string[] = [`@${entryType}{${key},`, `  title = {${title}},`];
    if (names.length > 0) {
      lines.push(`  author = {${names.join(" and ")}},`);
    }
    if (row.year) {
      lines.push(`  year = {${row.year}},`);
    }
    if (row.docType === "Conference" && row.venue) {
      lines.push(`  booktitle = {${row.venue}},`);
    } else if (row.venue && row.source !== "arxiv") {
      lines.push(`  journal = {${row.venue}},`);
    } else if (row.arxivId) {
      lines.push(`  journal = {arXiv preprint arXiv:${row.arxivId}},`);
    }
    if (row.doi) {
      lines.push(`  doi = {${row.doi}},`);
    }
    if (row.arxivId) {
      lines.push(`  eprint = {${row.arxivId}},`);
      lines.push("  archivePrefix = {arXiv},");
    }
    if (link) {
      lines.push(`  url = {${link}},`);
    }
    lines.push("}");
    return lines.join("\n");
  }

  if (format === "gbt7714") {
    const gbtAuthors =
      names.length === 0
        ? "Anonymous"
        : names.length <= 3
          ? names.map(formatGbtAuthor).join(", ")
          : `${names.slice(0, 3).map(formatGbtAuthor).join(", ")}, et al`;
    const typeCode = row.docType === "Conference" ? "[C/OL]" : "[J/OL]";
    const sourcePart = row.arxivId
      ? `arXiv preprint arXiv:${row.arxivId}`
      : venue;
    return `${gbtAuthors}. ${title}${typeCode}. ${sourcePart}, ${yearText}${link ? `. ${link}` : ""}.`;
  }

  if (format === "apa") {
    let apaAuthors = "Anonymous";
    if (names.length === 1) {
      apaAuthors = formatApaAuthor(names[0]);
    } else if (names.length > 1 && names.length <= 20) {
      const mapped = names.map(formatApaAuthor);
      apaAuthors = `${mapped.slice(0, -1).join(", ")}, & ${mapped[mapped.length - 1]}`;
    } else if (names.length > 20) {
      const mapped = names.slice(0, 19).map(formatApaAuthor);
      apaAuthors = `${mapped.join(", ")}, ... ${formatApaAuthor(names[names.length - 1])}`;
    }
    const sourcePart = row.arxivId ? `arXiv:${row.arxivId}` : venue;
    return `${apaAuthors} (${yearText}). ${title}. ${sourcePart}.${link ? ` ${link}` : ""}`;
  }

  // MLA
  let mlaAuthors = "Anonymous";
  if (names.length === 1) {
    const { first, last } = splitNameParts(names[0]);
    mlaAuthors = first ? `${last}, ${first}` : last;
  } else if (names.length === 2) {
    const firstAuthor = splitNameParts(names[0]);
    const head = firstAuthor.first ? `${firstAuthor.last}, ${firstAuthor.first}` : firstAuthor.last;
    mlaAuthors = `${head}, and ${names[1]}`;
  } else if (names.length >= 3) {
    const firstAuthor = splitNameParts(names[0]);
    const head = firstAuthor.first ? `${firstAuthor.last}, ${firstAuthor.first}` : firstAuthor.last;
    mlaAuthors = `${head}, et al`;
  }
  return `${mlaAuthors}. "${title}." ${venue}, ${yearText}${link ? `, ${link}` : ""}.`;
}

export function papertableToBibtex(rows: PaperTableRow[]): string {
  return rows.map((row) => formatPaperTableRowCitation(row, "bibtex")).join("\n\n");
}

export function papertableToCsv(table: PaperTable): string {
  const customColumns = (table.columns ?? []).filter((col) => col.kind === "custom");
  const header = [
    "rank",
    "title",
    "authors",
    "year",
    "source",
    "doc_type",
    "venue",
    "relevance_score",
    "relevance_tag",
    "relevance_reasoning",
    "doi",
    "arxiv_id",
    "url",
    "pdf_url",
    "open_access",
    "in_library_id",
    "abstract",
    ...customColumns.map((col) => col.label || col.key)
  ];
  const lines = table.rows.map((row, idx) => [
    idx + 1,
    row.title,
    authorNames(row.authors).join("; "),
    row.year ?? "",
    row.source,
    row.docType,
    row.venue ?? "",
    row.relevance?.score ?? "",
    row.relevance?.tag ?? "",
    row.relevance?.reasoning ?? "",
    row.doi ?? "",
    row.arxivId ?? "",
    row.url ?? "",
    row.pdfUrl ?? "",
    row.isOpenAccess ? "true" : "false",
    row.localPaperId ?? "",
    row.abstract ?? "",
    ...customColumns.map((col) => row.customCells?.[col.key]?.value ?? "")
  ]);
  return [header, ...lines].map((cols) => cols.map(csvCell).join(",")).join("\r\n");
}

export function papertableToMarkdown(table: PaperTable): string {
  const customColumns = (table.columns ?? []).filter((col) => col.kind === "custom");
  const lines: string[] = [`# ${table.title || table.name}`, ""];
  const qmeta = table.queryMeta;
  if (qmeta?.expandedQueries?.length) {
    lines.push(`- 检索扩展词：${qmeta.expandedQueries.join(" | ")}`);
  }
  if (qmeta?.funnel) {
    lines.push(
      `- 检索漏斗：原始召回 ${qmeta.funnel.rawTotal} 篇，去重后 ${qmeta.funnel.dedupedTotal} 篇，最终入选 ${qmeta.funnel.finalCount} 篇`
    );
  }
  lines.push("");
  table.rows.forEach((row, idx) => {
    lines.push(`## ${idx + 1}. ${row.title}`);
    lines.push(`- 年份 / 来源：${row.year ?? "?"} · ${row.source} · ${row.docType}`);
    lines.push(`- 作者：${authorNames(row.authors).join(", ") || "未知"}`);
    lines.push(
      `- 相关性：${row.relevance?.score ?? "-"}/100 (${row.relevance?.tag ?? "-"}) — ${row.relevance?.reasoning ?? ""}`
    );
    if (row.doi) lines.push(`- DOI：https://doi.org/${row.doi}`);
    if (row.arxivId) lines.push(`- arXiv：${row.arxivId}`);
    if (row.pdfUrl) lines.push(`- PDF：${row.pdfUrl}`);
    if (row.url) lines.push(`- 链接：${row.url}`);
    customColumns.forEach((col) => {
      const val = row.customCells?.[col.key]?.value;
      if (val) {
        lines.push(`- ${col.label}：${val}`);
      }
    });
    if (row.abstract) {
      lines.push("");
      lines.push(row.abstract);
    }
    lines.push("");
  });
  return lines.join("\n");
}
