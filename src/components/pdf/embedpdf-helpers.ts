import { ZoomMode, type ZoomSpec } from "@embedpdf/plugin-stage";
import type { OutlineItem, PageDestination, PdfLinkTarget, PdfRotation } from "@embedpdf/engine-core/runtime";
import type { SearchHit } from "@embedpdf/plugin-search";
import type { PageInfo } from "@embedpdf/core";
import type { Paper } from "../../types";
import type {
  LocalAnnotationPosition,
  LocalHighlightRect,
  PdfOutlineItem,
  PdfSearchMatch,
  PdfSpreadMode,
  PdfViewMode
} from "../../ui-types";
import {
  annotationHighlightRects,
  flattenHighlightRects,
  normalizePdfRotation,
  roundRatio,
  tightenHighlightRect
} from "../../lib/utils";

export type SavedHighlightGeometryMode = "legacy-dom" | "pdfium-text" | "area";

export type SavedAnnotationPositionWithMeta = LocalAnnotationPosition & {
  geometry?: SavedHighlightGeometryMode;
};

export type NormalizedPageRectInput = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export function toEmbedPdfZoomSpec(viewMode: PdfViewMode, scale: number): ZoomSpec {
  if (viewMode === "auto") {
    return { mode: ZoomMode.Automatic };
  }
  if (viewMode === "fit-width") {
    return { mode: ZoomMode.FitWidth };
  }
  if (viewMode === "fit-page") {
    return { mode: ZoomMode.FitPage };
  }
  return { level: Math.max(0.5, Math.min(4, Number(scale.toFixed(2)))) };
}

export function fromEmbedPdfZoomMode(mode: string): PdfViewMode {
  if (mode === "automatic") {
    return "auto";
  }
  if (mode === "fit-width") {
    return "fit-width";
  }
  if (mode === "fit-page") {
    return "fit-page";
  }
  return "custom";
}

export function toEmbedPdfRotation(rotation: number): PdfRotation {
  return normalizePdfRotation(rotation) as PdfRotation;
}

export function toEmbedPdfFlow(pageLayout: "single" | "continuous"): "continuous" | "paged" {
  return pageLayout === "single" ? "paged" : "continuous";
}

export function normalizeSpreadMode(value?: string | null): PdfSpreadMode {
  if (value === "odd" || value === "even") {
    return value;
  }
  return "none";
}

/**
 * Convert PDF-point rectangles (top-left origin, y-down) on a page into
 * `pdf-text-selection-v1` normalized [0..1] coordinates.
 */
export function buildNormalizedPositionFromPageRects(
  rects: readonly NormalizedPageRectInput[],
  pageNumber: number,
  pageSize: { width: number; height: number },
  geometry: SavedHighlightGeometryMode = "pdfium-text"
): SavedAnnotationPositionWithMeta | null {
  if (pageSize.width <= 0 || pageSize.height <= 0 || rects.length === 0) {
    return null;
  }
  const normalized: LocalHighlightRect[] = [];
  for (const rect of rects) {
    const left = Math.max(0, Math.min(rect.x, pageSize.width));
    const top = Math.max(0, Math.min(rect.y, pageSize.height));
    const right = Math.max(0, Math.min(rect.x + rect.width, pageSize.width));
    const bottom = Math.max(0, Math.min(rect.y + rect.height, pageSize.height));
    const width = right - left;
    const height = bottom - top;
    if (width <= 0.25 || height <= 0.25) {
      continue;
    }
    normalized.push({
      x: roundRatio(left / pageSize.width),
      y: roundRatio(top / pageSize.height),
      width: roundRatio(width / pageSize.width),
      height: roundRatio(height / pageSize.height)
    });
  }
  if (normalized.length === 0) {
    return null;
  }
  return {
    schema: "pdf-text-selection-v1",
    pageNumber,
    pageWidth: Math.round(pageSize.width),
    pageHeight: Math.round(pageSize.height),
    rects: normalized,
    geometry
  };
}

export function extractCitationNumberFromSelection(text: string): string | null {
  const trimmed = text.trim();
  if (!trimmed || trimmed.length > 36) {
    return null;
  }
  const bracketed = /^\[?\s*(\d{1,4})(?:\s*[,\-–—]\s*\d{1,4})*\s*\]?$/.exec(trimmed);
  if (!bracketed) {
    return null;
  }
  return bracketed[1] ?? null;
}

export type EmbedOutlineEntry = PdfOutlineItem & {
  refKey: string;
};

export function destinationPageNumber(
  target: PdfLinkTarget<PageDestination> | null | undefined,
  pageIndexByObjectNumber: ReadonlyMap<number, number>
): number | null {
  if (!target || target.kind !== "goto") {
    return null;
  }
  const index = pageIndexByObjectNumber.get(target.destination.page.objectNumber);
  return typeof index === "number" ? index + 1 : null;
}

export function buildEmbedOutlineItems(
  items: readonly OutlineItem[],
  pages: readonly PageInfo[]
): EmbedOutlineEntry[] {
  if (items.length === 0) {
    return [];
  }
  const pageIndexByObjectNumber = new Map<number, number>();
  pages.forEach((page) => {
    pageIndexByObjectNumber.set(page.ref.objectNumber, page.index);
  });

  const depthByKey = new Map<string, number>();
  const result: EmbedOutlineEntry[] = [];
  for (const item of items) {
    if (result.length >= 250) {
      break;
    }
    const key = String(item.ref.objectNumber ?? result.length);
    const parentKey = item.parent ? String(item.parent.objectNumber) : null;
    const parentDepth = parentKey ? depthByKey.get(parentKey) : undefined;
    const depth = parentDepth !== undefined ? Math.min(parentDepth + 1, 6) : 0;
    depthByKey.set(key, depth);
    result.push({
      id: `outline-${key}-${result.length}`,
      refKey: key,
      title: item.title?.trim() || "未命名目录项",
      pageNumber: destinationPageNumber(item.target, pageIndexByObjectNumber),
      depth
    });
  }
  return result;
}

export function mapSearchHitsToMatches(hits: readonly SearchHit[]): PdfSearchMatch[] {
  return hits.slice(0, 200).map((hit, hitIndex) => {
    const snippet = hit.snippet
      ? `${hit.snippet.before}${hit.snippet.match}${hit.snippet.after}`.replace(/\s+/g, " ").trim()
      : `第 ${hit.pageIndex + 1} 页匹配`;
    return {
      pageNumber: hit.pageIndex + 1,
      index: hit.start,
      snippet,
      hitIndex
    };
  });
}

export type RenderedSavedHighlightSegment = {
  annotationId: number;
  rect: LocalHighlightRect;
  color: string;
  isArea: boolean;
};

export function buildSavedPageHighlightSegments(
  annotations: NonNullable<Paper["annotations"]>,
  pageNumber: number
): RenderedSavedHighlightSegment[] {
  const entries: Array<{ annotationId: number; rect: LocalHighlightRect; color: string; isArea: boolean }> = [];
  for (const annotation of annotations) {
    const rects = annotationHighlightRects(annotation, pageNumber);
    if (rects.length === 0) {
      continue;
    }
    const pos = annotation.position as { geometry?: string } | undefined;
    const geometry = pos?.geometry;
    const isArea = geometry === "area";
    for (const rect of rects) {
      const adjusted = geometry === "pdfium-text" || isArea ? rect : tightenHighlightRect(rect);
      entries.push({
        annotationId: annotation.id,
        rect: adjusted,
        color: annotation.color,
        isArea
      });
    }
  }
  // Keep area borders separate and flatten text highlights so colors never stack darker.
  const textEntries = entries.filter((entry) => !entry.isArea);
  const areaEntries = entries.filter((entry) => entry.isArea);

  const flatText = flattenHighlightRects(textEntries.map((e) => ({ rect: e.rect, color: e.color })));
  const mappedText: RenderedSavedHighlightSegment[] = flatText.map((seg) => {
    const owner = textEntries.find((entry) => rectsOverlapApprox(entry.rect, seg.rect) && entry.color === seg.color);
    return {
      annotationId: owner?.annotationId ?? textEntries[0]?.annotationId ?? 0,
      rect: seg.rect,
      color: seg.color,
      isArea: false
    };
  });
  return [...mappedText, ...areaEntries];
}

function rectsOverlapApprox(a: LocalHighlightRect, b: LocalHighlightRect): boolean {
  const left = Math.max(a.x, b.x);
  const right = Math.min(a.x + a.width, b.x + b.width);
  const top = Math.max(a.y, b.y);
  const bottom = Math.min(a.y + a.height, b.y + b.height);
  return right > left && bottom > top;
}

/**
 * Find the topmost (newest-first) saved annotation whose rect covers a normalized
 * [0..1] point on `pageNumber`. Used for click-to-inspect without blocking text drag.
 */
export function hitTestAnnotationAtNormalizedPoint(
  annotations: NonNullable<Paper["annotations"]>,
  pageNumber: number,
  nx: number,
  ny: number
): NonNullable<Paper["annotations"]>[number] | null {
  if (!Number.isFinite(nx) || !Number.isFinite(ny)) {
    return null;
  }
  for (const annotation of annotations) {
    const rects = annotationHighlightRects(annotation, pageNumber);
    const hit = rects.some(
      (rect) =>
        nx >= rect.x - 0.004 &&
        nx <= rect.x + rect.width + 0.004 &&
        ny >= rect.y - 0.004 &&
        ny <= rect.y + rect.height + 0.004
    );
    if (hit) {
      return annotation;
    }
  }
  return null;
}
