import { READ_STATUS_OPTIONS } from "../constants";
import type { FacetOption, Paper, PaperFacets } from "../types";
import { paperAnnotationCount, paperAvailableFileCount, paperFileCount } from "./utils";

export type LibraryViewMode = "table" | "list";
export type LibrarySortKey = "updated-desc" | "year-desc" | "year-asc" | "title-asc" | "annotations-desc";
export type LibraryFileFilter = "all" | "available" | "remote" | "without" | "missing";

export type PaperFileBadgeInfo = {
  fileCount: number;
  availableFileCount: number;
  remoteFileCount: number;
  missingFileCount: number;
  annotationCount: number;
  showRemoteDownload: boolean;
  fileLabel: string;
  tone: "available" | "remote" | "missing" | "empty";
};

export type MergedStatusFacet = {
  value: string;
  label: string;
  count: number;
};

/**
 * Derive unified file and annotation badge metadata for a library paper row.
 */
export function paperFileBadgeInfo(paper: Paper): PaperFileBadgeInfo {
  const fileCount = paperFileCount(paper);
  const availableFileCount = paperAvailableFileCount(paper);
  const annotationCount = paperAnnotationCount(paper);
  const remoteFileCount = paper.remote_file_count ?? 0;
  const missingFileCount = paper.missing_file_count ?? 0;
  const showRemoteDownload = remoteFileCount > 0 && availableFileCount === 0;

  if (showRemoteDownload) {
    return {
      fileCount,
      availableFileCount,
      remoteFileCount,
      missingFileCount,
      annotationCount,
      showRemoteDownload,
      fileLabel: `${remoteFileCount} 云端未下载`,
      tone: "remote"
    };
  }
  if (availableFileCount > 0) {
    return {
      fileCount,
      availableFileCount,
      remoteFileCount,
      missingFileCount,
      annotationCount,
      showRemoteDownload,
      fileLabel: `${availableFileCount} PDF`,
      tone: "available"
    };
  }
  if (missingFileCount > 0) {
    return {
      fileCount,
      availableFileCount,
      remoteFileCount,
      missingFileCount,
      annotationCount,
      showRemoteDownload,
      fileLabel: `${missingFileCount} 文件丢失`,
      tone: "missing"
    };
  }
  if (fileCount > 0) {
    return {
      fileCount,
      availableFileCount,
      remoteFileCount,
      missingFileCount,
      annotationCount,
      showRemoteDownload,
      fileLabel: `${fileCount} 文件`,
      tone: "available"
    };
  }
  return {
    fileCount,
    availableFileCount,
    remoteFileCount,
    missingFileCount,
    annotationCount,
    showRemoteDownload,
    fileLabel: "无 PDF",
    tone: "empty"
  };
}

/**
 * Sort papers without mutating the source array; "updated-desc" preserves server ranking.
 */
export function sortLibraryPapers(papers: Paper[], sortBy: LibrarySortKey): Paper[] {
  if (sortBy === "updated-desc") {
    return papers;
  }
  const copy = [...papers];
  if (sortBy === "title-asc") {
    return copy.sort((a, b) => (a.title || "").localeCompare(b.title || "", "zh-Hans-CN", { numeric: true, sensitivity: "base" }));
  }
  if (sortBy === "annotations-desc") {
    return copy.sort((a, b) => {
      const diff = paperAnnotationCount(b) - paperAnnotationCount(a);
      return diff !== 0 ? diff : b.id - a.id;
    });
  }
  return copy.sort((a, b) => {
    const yearA = Number.parseInt(String(a.year ?? ""), 10);
    const yearB = Number.parseInt(String(b.year ?? ""), 10);
    const validA = Number.isFinite(yearA);
    const validB = Number.isFinite(yearB);
    if (!validA && !validB) {
      return b.id - a.id;
    }
    if (!validA) {
      return 1;
    }
    if (!validB) {
      return -1;
    }
    if (yearA !== yearB) {
      return sortBy === "year-desc" ? yearB - yearA : yearA - yearB;
    }
    return b.id - a.id;
  });
}

/**
 * Always surface canonical reading statuses in order alongside their live facet counts.
 */
export function mergedStatusFacets(facets: PaperFacets | null): MergedStatusFacet[] {
  const countsByValue = new Map<string, number>();
  for (const item of facets?.readStatuses ?? []) {
    countsByValue.set(item.value, item.count);
  }
  const known = new Set<string>();
  const rows: MergedStatusFacet[] = READ_STATUS_OPTIONS.map((option) => {
    known.add(option.value);
    return {
      value: option.value,
      label: option.label,
      count: countsByValue.get(option.value) ?? 0
    };
  });
  for (const item of facets?.readStatuses ?? []) {
    if (!known.has(item.value)) {
      rows.push({
        value: item.value,
        label: item.value,
        count: item.count
      });
    }
  }
  return rows;
}

/**
 * Format facet option list with stable ordering and optional search filter.
 */
export function filterFacetOptions(options: FacetOption[] | undefined, keyword: string): FacetOption[] {
  const list = options ?? [];
  const clean = keyword.trim().toLocaleLowerCase();
  if (!clean) {
    return list;
  }
  return list.filter((option) => option.value.toLocaleLowerCase().includes(clean));
}

/**
 * Toggle a string value inside an immutable array (preserving insertion order).
 */
export function toggleStringItem(list: string[], value: string): string[] {
  const trimmed = value.trim();
  if (!trimmed) {
    return list;
  }
  const lower = trimmed.toLocaleLowerCase();
  const exists = list.some((item) => item.trim().toLocaleLowerCase() === lower);
  if (exists) {
    return list.filter((item) => item.trim().toLocaleLowerCase() !== lower);
  }
  return [...list, trimmed];
}
