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
  fileHash?: string | null;
};

type SavedAnnotationItem = NonNullable<Paper["annotations"]>[number];

export type AnnotationAlignmentStatus = "verified" | "reanchored" | "stale" | "pending";

export type AnnotationPositionResolution = {
  annotationId: number;
  status: AnnotationAlignmentStatus;
  pageNumber: number | null;
  position: SavedAnnotationPositionWithMeta | null;
};

export const MIN_REANCHOR_COMPACT_CHARS = 12;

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
  geometry: SavedHighlightGeometryMode = "pdfium-text",
  fileHash?: string | null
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
  const trimmedHash = typeof fileHash === "string" ? fileHash.trim() : "";
  return {
    schema: "pdf-text-selection-v1",
    pageNumber,
    pageWidth: Math.round(pageSize.width),
    pageHeight: Math.round(pageSize.height),
    rects: normalized,
    geometry,
    ...(trimmedHash ? { fileHash: trimmedHash } : {})
  };
}

export function parseSavedAnnotationPosition(position: unknown): SavedAnnotationPositionWithMeta | null {
  if (!position || typeof position !== "object") {
    return null;
  }
  const candidate = position as Partial<SavedAnnotationPositionWithMeta>;
  if (
    candidate.schema !== "pdf-text-selection-v1" ||
    typeof candidate.pageNumber !== "number" ||
    !Number.isFinite(candidate.pageNumber) ||
    candidate.pageNumber < 1 ||
    !Array.isArray(candidate.rects)
  ) {
    return null;
  }
  return candidate as SavedAnnotationPositionWithMeta;
}

export function buildAnnotationVerificationQueries(text: string): string[] {
  const trimmed = text.trim();
  if (!trimmed) {
    return [];
  }
  const queries = [trimmed];
  if (/-\s+/.test(trimmed)) {
    const dehyphenated = trimmed.replace(/-\s+/g, "");
    if (dehyphenated && dehyphenated !== trimmed) {
      queries.push(dehyphenated);
    }
  }
  return queries;
}

type RectSetSummary = {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  centerX: number;
  centerY: number;
  totalArea: number;
};

function summarizeRectSet(rects: readonly LocalHighlightRect[]): RectSetSummary {
  let minX = Number.POSITIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;
  let totalArea = 0;

  for (const rect of rects) {
    const right = rect.x + rect.width;
    const bottom = rect.y + rect.height;
    if (rect.x < minX) minX = rect.x;
    if (rect.y < minY) minY = rect.y;
    if (right > maxX) maxX = right;
    if (bottom > maxY) maxY = bottom;
    totalArea += Math.max(0, rect.width) * Math.max(0, rect.height);
  }

  return {
    minX,
    minY,
    maxX,
    maxY,
    centerX: (minX + maxX) / 2,
    centerY: (minY + maxY) / 2,
    totalArea
  };
}

function computeRectSetsIntersectionArea(
  aRects: readonly LocalHighlightRect[],
  bRects: readonly LocalHighlightRect[]
): number {
  let total = 0;
  for (const a of aRects) {
    for (const b of bRects) {
      const left = Math.max(a.x, b.x);
      const right = Math.min(a.x + a.width, b.x + b.width);
      const top = Math.max(a.y, b.y);
      const bottom = Math.min(a.y + a.height, b.y + b.height);
      if (right > left && bottom > top) {
        total += (right - left) * (bottom - top);
      }
    }
  }
  return total;
}

function areRectSetsAligned(
  storedRects: readonly LocalHighlightRect[],
  candidateRects: readonly LocalHighlightRect[]
): boolean {
  if (storedRects.length === 0 || candidateRects.length === 0) {
    return false;
  }
  const storedSummary = summarizeRectSet(storedRects);
  const candidateSummary = summarizeRectSet(candidateRects);
  const minArea = Math.min(storedSummary.totalArea, candidateSummary.totalArea);
  if (minArea <= 0) {
    return false;
  }
  const intersection = computeRectSetsIntersectionArea(storedRects, candidateRects);
  const overlapRatio = intersection / minArea;
  const minYDelta = Math.abs(storedSummary.minY - candidateSummary.minY);
  const maxYDelta = Math.abs(storedSummary.maxY - candidateSummary.maxY);
  const centerYDelta = Math.abs(storedSummary.centerY - candidateSummary.centerY);
  const horizontalOverlap =
    Math.min(storedSummary.maxX, candidateSummary.maxX) > Math.max(storedSummary.minX, candidateSummary.minX);

  return (
    overlapRatio >= 0.45 &&
    minYDelta <= 0.015 &&
    maxYDelta <= 0.015 &&
    centerYDelta <= 0.012 &&
    horizontalOverlap
  );
}

/**
 * Determine synchronously whether a saved annotation can be trusted as-is,
 * must be treated as stale immediately (e.g. area box under a different PDF hash),
 * or requires live PDF text search verification ("pending").
 */
export function resolveInitialAnnotationPosition(
  annotation: SavedAnnotationItem,
  options: { activeFileHash?: string | null; searchSupported?: boolean } = {}
): AnnotationPositionResolution {
  const pos = parseSavedAnnotationPosition(annotation.position);
  const fallbackPage =
    pos ? Math.trunc(pos.pageNumber) : typeof annotation.page_number === "number" ? annotation.page_number : null;

  if (!pos || pos.rects.length === 0) {
    return {
      annotationId: annotation.id,
      status: "verified",
      pageNumber: fallbackPage,
      position: pos
    };
  }

  const savedHash = typeof pos.fileHash === "string" ? pos.fileHash.trim() : "";
  const liveHash = typeof options.activeFileHash === "string" ? options.activeFileHash.trim() : "";
  const hashMatches = Boolean(savedHash && liveHash && savedHash === liveHash);
  const hashMismatches = Boolean(savedHash && liveHash && savedHash !== liveHash);

  if (hashMatches) {
    return {
      annotationId: annotation.id,
      status: "verified",
      pageNumber: Math.trunc(pos.pageNumber),
      position: pos
    };
  }

  if (pos.geometry === "area") {
    return hashMismatches
      ? {
          annotationId: annotation.id,
          status: "stale",
          pageNumber: Math.trunc(pos.pageNumber),
          position: { ...pos, rects: [] }
        }
      : {
          annotationId: annotation.id,
          status: "verified",
          pageNumber: Math.trunc(pos.pageNumber),
          position: pos
        };
  }

  if (!annotation.text?.trim() || options.searchSupported === false) {
    return hashMismatches
      ? {
          annotationId: annotation.id,
          status: "stale",
          pageNumber: Math.trunc(pos.pageNumber),
          position: { ...pos, rects: [] }
        }
      : {
          annotationId: annotation.id,
          status: "verified",
          pageNumber: Math.trunc(pos.pageNumber),
          position: pos
        };
  }

  return {
    annotationId: annotation.id,
    status: "pending",
    pageNumber: Math.trunc(pos.pageNumber),
    position: { ...pos, rects: [] }
  };
}

/**
 * Resolve a saved text annotation against live PDFium search hits:
 * - Keeps original rects ("verified") when text still sits at the stored spot.
 * - Updates page & rects ("reanchored") when text moved cleanly within the PDF.
 * - Clears rects ("stale") when text no longer exists or is ambiguous after moving.
 */
export function resolveAnnotationFromSearchHits(
  annotation: SavedAnnotationItem,
  hits: readonly SearchHit[],
  pages: readonly Pick<PageInfo, "index" | "size">[],
  options: { activeFileHash?: string | null; hasExtractableText?: boolean; searchSupported?: boolean } = {}
): AnnotationPositionResolution {
  const initial = resolveInitialAnnotationPosition(annotation, options);
  if (initial.status !== "pending") {
    return initial;
  }

  const pos = parseSavedAnnotationPosition(annotation.position);
  if (!pos) {
    return initial;
  }

  const savedHash = typeof pos.fileHash === "string" ? pos.fileHash.trim() : "";
  const liveHash = typeof options.activeFileHash === "string" ? options.activeFileHash.trim() : "";
  const hashMismatches = Boolean(savedHash && liveHash && savedHash !== liveHash);
  const storedPage = Math.trunc(pos.pageNumber);
  const storedRects = pos.rects;

  const pageByIndex = new Map<number, Pick<PageInfo, "index" | "size">>();
  for (const page of pages) {
    pageByIndex.set(page.index, page);
  }

  const candidates: Array<{
    pageNumber: number;
    position: SavedAnnotationPositionWithMeta;
    summary: RectSetSummary;
  }> = [];

  for (const hit of hits) {
    const pageInfo = pageByIndex.get(hit.pageIndex);
    if (!pageInfo || pageInfo.size.width <= 0 || pageInfo.size.height <= 0) {
      continue;
    }
    const candidatePage = hit.pageIndex + 1;
    const candidatePos = buildNormalizedPositionFromPageRects(
      hit.segments.map((seg) => seg.rect),
      candidatePage,
      pageInfo.size,
      "pdfium-text",
      liveHash || null
    );
    if (!candidatePos || candidatePos.rects.length === 0) {
      continue;
    }
    candidates.push({
      pageNumber: candidatePage,
      position: candidatePos,
      summary: summarizeRectSet(candidatePos.rects)
    });
  }

  if (candidates.length === 0) {
    if (!hashMismatches && options.hasExtractableText === false && pos.geometry !== "pdfium-text") {
      return {
        annotationId: annotation.id,
        status: "verified",
        pageNumber: storedPage,
        position: pos
      };
    }
    return {
      annotationId: annotation.id,
      status: "stale",
      pageNumber: storedPage,
      position: { ...pos, rects: [] }
    };
  }

  const alignedCandidate = candidates.find(
    (candidate) => candidate.pageNumber === storedPage && areRectSetsAligned(storedRects, candidate.position.rects)
  );
  if (alignedCandidate) {
    return {
      annotationId: annotation.id,
      status: "verified",
      pageNumber: storedPage,
      position: pos
    };
  }

  const compactLength = (annotation.text || "").replace(/\s+/g, "").length;
  if (candidates.length > 1 && compactLength < MIN_REANCHOR_COMPACT_CHARS) {
    return {
      annotationId: annotation.id,
      status: "stale",
      pageNumber: storedPage,
      position: { ...pos, rects: [] }
    };
  }

  const storedSummary = summarizeRectSet(storedRects);
  let best = candidates[0];
  let bestScore = Number.POSITIVE_INFINITY;
  for (const candidate of candidates) {
    const pageDist = Math.abs(candidate.pageNumber - storedPage);
    const spatialDist = Math.hypot(
      candidate.summary.centerX - storedSummary.centerX,
      (candidate.summary.centerY - storedSummary.centerY) * 1.5
    );
    const score = pageDist * 10 + spatialDist;
    if (score < bestScore) {
      bestScore = score;
      best = candidate;
    }
  }

  return {
    annotationId: annotation.id,
    status: "reanchored",
    pageNumber: best.pageNumber,
    position: best.position
  };
}

export function applyAnnotationPositionResolutions(
  annotations: NonNullable<Paper["annotations"]>,
  resolutions: Readonly<Record<number, AnnotationPositionResolution>>
): NonNullable<Paper["annotations"]> {
  return annotations.map((annotation) => {
    const resolved = resolutions[annotation.id];
    if (!resolved) {
      return annotation;
    }
    const nextPage = resolved.pageNumber ?? annotation.page_number;
    const nextPosition = resolved.position ?? annotation.position;
    if (nextPage === annotation.page_number && nextPosition === annotation.position) {
      return annotation;
    }
    return {
      ...annotation,
      page_number: nextPage,
      position: nextPosition
    };
  });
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

export type WheelDeltaSample = {
  deltaX: number;
  deltaY: number;
  deltaMode?: number;
  shiftKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
};

export type StageShiftWheelTarget = {
  scrollBy: (options: { left?: number; top?: number; behavior?: "smooth" | "instant" }) => void;
  getViewportSize: () => { width: number; height: number };
  getScrollMetrics?: () => { scrollableX: boolean };
};

const WHEEL_LINE_HEIGHT_PX = 40;
const WHEEL_PAGE_FALLBACK_PX = 480;
const SHIFT_WHEEL_EXCLUDED_SELECTOR =
  ".epdf-floating-card, .epdf-link-preview-card, input, textarea, select, [contenteditable]:not([contenteditable='false'])";

/**
 * Resolve horizontal scroll delta (in CSS px) for a `Shift + wheel` gesture.
 * Returns `null` when the wheel event should be left to EmbedPDF's default
 * handler (no Shift, zoom modifier pressed, or zero delta).
 *
 * On macOS, AppKit pre-swaps `Shift + vertical wheel` into `deltaX` (`deltaY === 0`),
 * whereas EmbedPDF's built-in handler unconditionally swaps `deltaX`/`deltaY` again
 * whenever `shiftKey` is true, turning it back into vertical scroll. Picking the
 * dominant non-zero axis works uniformly whether the OS pre-swapped or not.
 */
export function resolveShiftWheelHorizontalDeltaPx(
  sample: WheelDeltaSample,
  viewportWidth = 0
): number | null {
  if (!sample.shiftKey || sample.ctrlKey || sample.metaKey || sample.altKey) {
    return null;
  }
  const rawDelta =
    Math.abs(sample.deltaX) >= Math.abs(sample.deltaY) ? sample.deltaX : sample.deltaY;
  if (!Number.isFinite(rawDelta) || rawDelta === 0) {
    return null;
  }
  const mode = sample.deltaMode ?? 0;
  if (mode === 1) {
    return rawDelta * WHEEL_LINE_HEIGHT_PX;
  }
  if (mode === 2) {
    const pageSpan =
      Number.isFinite(viewportWidth) && viewportWidth > 0
        ? Math.max(200, viewportWidth * 0.85)
        : WHEEL_PAGE_FALLBACK_PX;
    return rawDelta * pageSpan;
  }
  return rawDelta;
}

/**
 * Attach a capture-phase wheel handler to the PDF stage host so `Shift + wheel`
 * pans horizontally across all platforms without EmbedPDF double-swapping macOS
 * `deltaX` back into vertical scroll. Returns a cleanup function.
 */
export function attachStageShiftWheelPan(
  host: HTMLElement,
  stage: StageShiftWheelTarget
): () => void {
  const handleWheelCapture = (event: WheelEvent) => {
    if (!event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }
    const targetElement =
      event.target instanceof Element
        ? event.target
        : event.target instanceof Node
          ? event.target.parentElement
          : null;
    if (targetElement?.closest(SHIFT_WHEEL_EXCLUDED_SELECTOR)) {
      return;
    }
    const viewportWidth = stage.getViewportSize().width || host.clientWidth;
    const deltaPx = resolveShiftWheelHorizontalDeltaPx(event, viewportWidth);
    if (deltaPx === null) {
      return;
    }
    if (event.cancelable) {
      event.preventDefault();
    }
    event.stopPropagation();
    const metrics =
      typeof stage.getScrollMetrics === "function" ? stage.getScrollMetrics() : null;
    if (!metrics || metrics.scrollableX) {
      stage.scrollBy({ left: deltaPx, behavior: "instant" });
    }
  };
  host.addEventListener("wheel", handleWheelCapture, { passive: false, capture: true });
  return () => host.removeEventListener("wheel", handleWheelCapture, { capture: true });
}
