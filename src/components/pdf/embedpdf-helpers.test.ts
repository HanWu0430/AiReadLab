import { describe, expect, it, vi } from "vitest";
import { ZoomMode } from "@embedpdf/plugin-stage";
import type { OutlineItem, PdfLinkTarget, PageDestination } from "@embedpdf/engine-core/runtime";
import type { PageInfo } from "@embedpdf/core";
import type { SearchHit } from "@embedpdf/plugin-search";
import {
  applyAnnotationPositionResolutions,
  attachStageShiftWheelPan,
  buildAnnotationVerificationQueries,
  buildEmbedOutlineItems,
  buildNormalizedPositionFromPageRects,
  buildSavedPageHighlightSegments,
  destinationPageNumber,
  extractCitationNumberFromSelection,
  fromEmbedPdfZoomMode,
  hitTestAnnotationAtNormalizedPoint,
  mapSearchHitsToMatches,
  normalizeSpreadMode,
  resolveAnnotationFromSearchHits,
  resolveInitialAnnotationPosition,
  resolveShiftWheelHorizontalDeltaPx,
  toEmbedPdfFlow,
  toEmbedPdfRotation,
  toEmbedPdfZoomSpec
} from "./embedpdf-helpers";
import type { Annotation } from "../../types";

function makeOutlineRef(objectNumber: number, generation = 0): OutlineItem["ref"] {
  return { kind: "objectNumber", objectNumber, generation } as OutlineItem["ref"];
}

function makePageRef(objectNumber: number, generation = 0): PageInfo["ref"] {
  return { kind: "objectNumber", objectNumber, generation } as unknown as PageInfo["ref"];
}

describe("embedpdf-helpers", () => {
  it("maps viewMode and scale cleanly to/from EmbedPDF ZoomSpec", () => {
    expect(toEmbedPdfZoomSpec("auto", 1)).toEqual({ mode: ZoomMode.Automatic });
    expect(toEmbedPdfZoomSpec("fit-width", 1)).toEqual({ mode: ZoomMode.FitWidth });
    expect(toEmbedPdfZoomSpec("fit-page", 1)).toEqual({ mode: ZoomMode.FitPage });
    expect(toEmbedPdfZoomSpec("custom", 1.75)).toEqual({ level: 1.75 });
    expect(toEmbedPdfZoomSpec("custom", 10)).toEqual({ level: 4 });
    expect(toEmbedPdfZoomSpec("custom", 0.1)).toEqual({ level: 0.5 });

    expect(fromEmbedPdfZoomMode("automatic")).toBe("auto");
    expect(fromEmbedPdfZoomMode("fit-width")).toBe("fit-width");
    expect(fromEmbedPdfZoomMode("fit-page")).toBe("fit-page");
    expect(fromEmbedPdfZoomMode("custom")).toBe("custom");
  });

  it("normalizes spread, flow, and rotation settings", () => {
    expect(normalizeSpreadMode("odd")).toBe("odd");
    expect(normalizeSpreadMode("even")).toBe("even");
    expect(normalizeSpreadMode("other")).toBe("none");
    expect(toEmbedPdfFlow("single")).toBe("paged");
    expect(toEmbedPdfFlow("continuous")).toBe("continuous");
    expect(toEmbedPdfRotation(270)).toBe(270);
    expect(toEmbedPdfRotation(450)).toBe(90);
  });

  it("builds normalized pdf-text-selection-v1 positions from PDF point rects", () => {
    const pos = buildNormalizedPositionFromPageRects(
      [
        { x: 100, y: 200, width: 300, height: 20 },
        { x: -10, y: 780, width: 200, height: 50 }
      ],
      3,
      { width: 600, height: 800 },
      "pdfium-text"
    );
    expect(pos).toEqual({
      schema: "pdf-text-selection-v1",
      pageNumber: 3,
      pageWidth: 600,
      pageHeight: 800,
      geometry: "pdfium-text",
      rects: [
        { x: 0.16667, y: 0.25, width: 0.5, height: 0.025 },
        { x: 0, y: 0.975, width: 0.31667, height: 0.025 }
      ]
    });

    expect(buildNormalizedPositionFromPageRects([], 1, { width: 600, height: 800 })).toBeNull();
    expect(buildNormalizedPositionFromPageRects([{ x: 0, y: 0, width: 0.1, height: 10 }], 1, { width: 600, height: 800 })).toBeNull();
  });

  it("extracts citation numbers from bracketed or single-number selections", () => {
    expect(extractCitationNumberFromSelection("[12]")).toBe("12");
    expect(extractCitationNumberFromSelection("[1, 2, 5]")).toBe("1");
    expect(extractCitationNumberFromSelection("7")).toBe("7");
    expect(extractCitationNumberFromSelection("Attention Is All You Need")).toBeNull();
    expect(extractCitationNumberFromSelection("")).toBeNull();
  });

  it("maps EmbedPDF outline items with hierarchical depths and resolved pages", () => {
    const p1 = makePageRef(10);
    const p2 = makePageRef(20);
    const pages = [
      { index: 0, ref: p1, size: { width: 600, height: 800 } },
      { index: 2, ref: p2, size: { width: 600, height: 800 } }
    ] as unknown as PageInfo[];

    const rRoot = makeOutlineRef(100);
    const rChild = makeOutlineRef(101);
    const target1: PdfLinkTarget<PageDestination> = { kind: "goto", destination: { page: p1 } as unknown as PageDestination };
    const target2: PdfLinkTarget<PageDestination> = { kind: "goto", destination: { page: p2 } as unknown as PageDestination };

    const items: OutlineItem[] = [
      { ref: rRoot, title: "1 Introduction", parent: undefined, target: target1 } as unknown as OutlineItem,
      { ref: rChild, title: "1.1 Motivation", parent: rRoot, target: target2 } as unknown as OutlineItem
    ];

    expect(destinationPageNumber(target2, new Map([[20, 2]]))).toBe(3);
    expect(buildEmbedOutlineItems(items, pages)).toEqual([
      { id: "outline-100-0", refKey: "100", title: "1 Introduction", pageNumber: 1, depth: 0 },
      { id: "outline-101-1", refKey: "101", title: "1.1 Motivation", pageNumber: 3, depth: 1 }
    ]);
  });

  it("maps native SearchHit entries into PdfSearchMatch objects", () => {
    const hits = [
      {
        pageIndex: 4,
        start: 120,
        end: 132,
        snippet: { before: "...we study ", match: "transformers", after: " on graphs..." }
      }
    ] as unknown as SearchHit[];
    expect(mapSearchHitsToMatches(hits)).toEqual([
      {
        pageNumber: 5,
        index: 120,
        snippet: "...we study transformers on graphs...",
        hitIndex: 0
      }
    ]);
  });

  it("builds saved highlight segments preserving pdfium-text and area rects without darkening overlaps", () => {
    const annotations = [
      {
        id: 1,
        paper_id: 1,
        file_id: 1,
        source: "local",
        text: "text span",
        color: "#fde047",
        page_number: 2,
        position: {
          schema: "pdf-text-selection-v1",
          pageNumber: 2,
          geometry: "pdfium-text",
          rects: [{ x: 0.1, y: 0.2, width: 0.4, height: 0.03 }]
        }
      },
      {
        id: 2,
        paper_id: 1,
        file_id: 1,
        source: "local",
        text: "figure",
        color: "#38bdf8",
        page_number: 2,
        position: {
          schema: "pdf-text-selection-v1",
          pageNumber: 2,
          geometry: "area",
          rects: [{ x: 0.2, y: 0.4, width: 0.5, height: 0.25 }]
        }
      }
    ] as Parameters<typeof buildSavedPageHighlightSegments>[0];

    const segments = buildSavedPageHighlightSegments(annotations, 2);
    expect(segments).toEqual([
      {
        annotationId: 1,
        rect: { x: 0.1, y: 0.2, width: 0.4, height: 0.03 },
        color: "#fde047",
        isArea: false
      },
      {
        annotationId: 2,
        rect: { x: 0.2, y: 0.4, width: 0.5, height: 0.25 },
        color: "#38bdf8",
        isArea: true
      }
    ]);

    expect(hitTestAnnotationAtNormalizedPoint(annotations, 2, 0.25, 0.21)?.id).toBe(1);
    expect(hitTestAnnotationAtNormalizedPoint(annotations, 2, 0.35, 0.5)?.id).toBe(2);
    expect(hitTestAnnotationAtNormalizedPoint(annotations, 2, 0.9, 0.9)).toBeNull();
  });

  it("resolves Shift+wheel horizontal deltas across macOS pre-swapped and unswapped browsers", () => {
    // macOS AppKit pre-swaps Shift+vertical wheel into deltaX (deltaY === 0)
    expect(
      resolveShiftWheelHorizontalDeltaPx({
        deltaX: 100,
        deltaY: 0,
        deltaMode: 0,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        altKey: false
      })
    ).toBe(100);

    // Windows/Linux keeps vertical mouse wheel in deltaY when Shift is pressed
    expect(
      resolveShiftWheelHorizontalDeltaPx({
        deltaX: 0,
        deltaY: -120,
        deltaMode: 0,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        altKey: false
      })
    ).toBe(-120);

    // Line-mode and page-mode deltas scale to CSS pixels
    expect(
      resolveShiftWheelHorizontalDeltaPx(
        {
          deltaX: 0,
          deltaY: 3,
          deltaMode: 1,
          shiftKey: true,
          ctrlKey: false,
          metaKey: false,
          altKey: false
        },
        900
      )
    ).toBe(120);
    expect(
      resolveShiftWheelHorizontalDeltaPx(
        {
          deltaX: -1,
          deltaY: 0,
          deltaMode: 2,
          shiftKey: true,
          ctrlKey: false,
          metaKey: false,
          altKey: false
        },
        1000
      )
    ).toBe(-850);

    // Ignore events without Shift, with zoom/alt modifiers, or with zero delta
    expect(
      resolveShiftWheelHorizontalDeltaPx({
        deltaX: 0,
        deltaY: 100,
        shiftKey: false,
        ctrlKey: false,
        metaKey: false,
        altKey: false
      })
    ).toBeNull();
    expect(
      resolveShiftWheelHorizontalDeltaPx({
        deltaX: 100,
        deltaY: 0,
        shiftKey: true,
        ctrlKey: true,
        metaKey: false,
        altKey: false
      })
    ).toBeNull();
    expect(
      resolveShiftWheelHorizontalDeltaPx({
        deltaX: 0,
        deltaY: 100,
        shiftKey: true,
        ctrlKey: false,
        metaKey: true,
        altKey: false
      })
    ).toBeNull();
    expect(
      resolveShiftWheelHorizontalDeltaPx({
        deltaX: 0,
        deltaY: 0,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        altKey: false
      })
    ).toBeNull();
  });

  it("intercepts Shift+wheel in capture phase to scroll horizontally without hitting EmbedPDF's wheel handler", () => {
    const host = document.createElement("div");
    const stageChild = document.createElement("div");
    const textNode = document.createTextNode("paper text");
    stageChild.appendChild(textNode);
    const popover = document.createElement("div");
    popover.className = "epdf-floating-card";
    host.appendChild(stageChild);
    host.appendChild(popover);
    document.body.appendChild(host);

    const embedPdfWheelSpy = vi.fn();
    stageChild.addEventListener("wheel", embedPdfWheelSpy);

    const scrollBy = vi.fn();
    let scrollableX = true;
    const detach = attachStageShiftWheelPan(host, {
      scrollBy,
      getViewportSize: () => ({ width: 800, height: 600 }),
      getScrollMetrics: () => ({ scrollableX })
    });

    // macOS Shift+wheel (deltaX non-zero, deltaY === 0)
    const macEvent = new WheelEvent("wheel", {
      deltaX: 96,
      deltaY: 0,
      shiftKey: true,
      bubbles: true,
      cancelable: true
    });
    stageChild.dispatchEvent(macEvent);
    expect(scrollBy).toHaveBeenCalledWith({ left: 96, behavior: "instant" });
    expect(macEvent.defaultPrevented).toBe(true);
    expect(embedPdfWheelSpy).not.toHaveBeenCalled();

    // Windows/Linux Shift+wheel (deltaX === 0, deltaY non-zero), even when target is a Text node
    const winEvent = new WheelEvent("wheel", {
      deltaX: 0,
      deltaY: -120,
      shiftKey: true,
      bubbles: true,
      cancelable: true
    });
    textNode.dispatchEvent(winEvent);
    expect(scrollBy).toHaveBeenLastCalledWith({ left: -120, behavior: "instant" });
    expect(winEvent.defaultPrevented).toBe(true);
    expect(embedPdfWheelSpy).not.toHaveBeenCalled();

    // Ctrl+wheel zoom passes straight through to EmbedPDF
    const zoomEvent = new WheelEvent("wheel", {
      deltaY: -100,
      ctrlKey: true,
      bubbles: true,
      cancelable: true
    });
    stageChild.dispatchEvent(zoomEvent);
    expect(embedPdfWheelSpy).toHaveBeenCalledTimes(1);
    expect(scrollBy).toHaveBeenCalledTimes(2);

    // Floating annotation popover keeps its own wheel behavior
    const popoverWheelSpy = vi.fn();
    popover.addEventListener("wheel", popoverWheelSpy);
    const popoverEvent = new WheelEvent("wheel", {
      deltaY: 80,
      shiftKey: true,
      bubbles: true,
      cancelable: true
    });
    popover.dispatchEvent(popoverEvent);
    expect(popoverWheelSpy).toHaveBeenCalledTimes(1);
    expect(popoverEvent.defaultPrevented).toBe(false);
    expect(scrollBy).toHaveBeenCalledTimes(2);

    // When page fits horizontally, still stop EmbedPDF from swapping macOS deltaX to vertical scroll
    scrollableX = false;
    const fitEvent = new WheelEvent("wheel", {
      deltaX: 80,
      deltaY: 0,
      shiftKey: true,
      bubbles: true,
      cancelable: true
    });
    stageChild.dispatchEvent(fitEvent);
    expect(fitEvent.defaultPrevented).toBe(true);
    expect(embedPdfWheelSpy).toHaveBeenCalledTimes(1);
    expect(scrollBy).toHaveBeenCalledTimes(2);

    detach();
    host.remove();
  });
});

function makePageInfo(index: number, width = 600, height = 800): Pick<PageInfo, "index" | "size"> {
  return {
    index,
    size: { width, height }
  };
}

function makeSearchHit(
  pageIndex: number,
  rects: Array<{ x: number; y: number; width: number; height: number }>
): SearchHit {
  return {
    page: { kind: "objectNumber", objectNumber: pageIndex + 10, generation: 0 } as SearchHit["page"],
    pageIndex,
    start: 0,
    count: 24,
    segments: rects.map((rect) => ({ rect }))
  } as unknown as SearchHit;
}

function makeAnnotation(overrides: Partial<Annotation> = {}): Annotation {
  return {
    id: 1,
    paper_id: 1,
    file_id: 10,
    text: "Existing training-free reformulations either rely on ungrounded difference scaling.",
    color: "#facc15",
    source: "local",
    created_at: "2026-12-20T00:00:00Z",
    updated_at: "2026-12-20T00:00:00Z",
    ...overrides
  };
}

describe("annotation position fileHash tracking, verification, and re-anchoring", () => {
  it("stores fileHash only when provided and keeps legacy object shape when omitted", () => {
    const withoutHash = buildNormalizedPositionFromPageRects(
      [{ x: 60, y: 80, width: 120, height: 16 }],
      1,
      { width: 600, height: 800 },
      "pdfium-text"
    );
    expect(withoutHash).not.toBeNull();
    expect("fileHash" in (withoutHash ?? {})).toBe(false);

    const withHash = buildNormalizedPositionFromPageRects(
      [{ x: 60, y: 80, width: 120, height: 16 }],
      1,
      { width: 600, height: 800 },
      "pdfium-text",
      "sha256-abc"
    );
    expect(withHash?.fileHash).toBe("sha256-abc");
  });

  it("fast-paths matching fileHash and flags mismatched area annotations as stale", () => {
    const matched = makeAnnotation({
      id: 1,
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "pdfium-text",
        fileHash: "hash-v2",
        rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.02 }]
      }
    });
    expect(resolveInitialAnnotationPosition(matched, { activeFileHash: "hash-v2" }).status).toBe("verified");

    const legacyText = makeAnnotation({
      id: 2,
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "legacy-dom",
        rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.02 }]
      }
    });
    const pending = resolveInitialAnnotationPosition(legacyText, { activeFileHash: "hash-v2" });
    expect(pending.status).toBe("pending");
    expect(pending.position?.rects).toEqual([]);

    const areaMovedPdf = makeAnnotation({
      id: 3,
      text: "[区域框选 · 第 2 页]",
      page_number: 2,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 2,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "area",
        fileHash: "hash-v1",
        rects: [{ x: 0.2, y: 0.3, width: 0.4, height: 0.2 }]
      }
    });
    const staleArea = resolveInitialAnnotationPosition(areaMovedPdf, { activeFileHash: "hash-v2" });
    expect(staleArea.status).toBe("stale");
    expect(staleArea.position?.rects).toEqual([]);
  });

  it("verifies unchanged locations across legacy-dom and pdfium-text coordinates", () => {
    const pages = [makePageInfo(0, 600, 800)];
    const legacyAnn = makeAnnotation({
      id: 10,
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "legacy-dom",
        // Slightly taller DOM line box around y = 160..176 (0.20..0.22)
        rects: [{ x: 0.1, y: 0.198, width: 0.3, height: 0.022 }]
      }
    });
    const hits = [makeSearchHit(0, [{ x: 60, y: 162, width: 178, height: 12 }])];
    const resolution = resolveAnnotationFromSearchHits(legacyAnn, hits, pages, { activeFileHash: "hash-v2" });
    expect(resolution.status).toBe("verified");
    expect(resolution.position?.rects).toEqual([{ x: 0.1, y: 0.198, width: 0.3, height: 0.022 }]);
  });

  it("re-anchors moved passages to new coordinates and pages and picks the nearest match", () => {
    const pages = [makePageInfo(0, 600, 800), makePageInfo(1, 600, 800)];
    const shiftedAnn = makeAnnotation({
      id: 11,
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "pdfium-text",
        fileHash: "hash-v1",
        rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.015 }]
      }
    });
    const hits = [
      // Page 2 is farther than shifted spot on page 1
      makeSearchHit(1, [{ x: 60, y: 100, width: 180, height: 12 }]),
      // Page 1 shifted down from y=0.20 to y=0.35 (280px / 800px)
      makeSearchHit(0, [{ x: 60, y: 280, width: 180, height: 12 }])
    ];
    const resolved = resolveAnnotationFromSearchHits(shiftedAnn, hits, pages, { activeFileHash: "hash-v2" });
    expect(resolved.status).toBe("reanchored");
    expect(resolved.pageNumber).toBe(1);
    expect(resolved.position?.geometry).toBe("pdfium-text");
    expect(resolved.position?.fileHash).toBe("hash-v2");
    expect(resolved.position?.rects[0]?.y).toBeCloseTo(0.35, 3);
  });

  it("marks missing or ambiguous short highlights as stale so wrong text is never highlighted", () => {
    const pages = [makePageInfo(0, 600, 800)];
    const rewrittenAnn = makeAnnotation({
      id: 12,
      text: "Across four heterogeneous frozen retrievers, VISOR achieves strong gains.",
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "legacy-dom",
        rects: [{ x: 0.52, y: 0.85, width: 0.4, height: 0.08 }]
      }
    });
    const staleRes = resolveAnnotationFromSearchHits(rewrittenAnn, [], pages, {
      activeFileHash: "hash-v2",
      hasExtractableText: true
    });
    expect(staleRes.status).toBe("stale");
    expect(staleRes.position?.rects).toEqual([]);

    // Applying stale resolution removes highlight segments and blocks stale click hit-testing
    const applied = applyAnnotationPositionResolutions([rewrittenAnn], { [rewrittenAnn.id]: staleRes });
    expect(buildSavedPageHighlightSegments(applied, 1)).toEqual([]);
    expect(hitTestAnnotationAtNormalizedPoint(applied, 1, 0.6, 0.88)).toBeNull();

    // Ambiguous short token (< 12 compact chars) with multiple hits elsewhere stays stale instead of jumping blindly
    const shortToken = makeAnnotation({
      id: 13,
      text: "CIRR",
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "pdfium-text",
        fileHash: "hash-v1",
        rects: [{ x: 0.1, y: 0.1, width: 0.05, height: 0.015 }]
      }
    });
    const ambiguousHits = [
      makeSearchHit(0, [{ x: 300, y: 200, width: 30, height: 12 }]),
      makeSearchHit(0, [{ x: 300, y: 400, width: 30, height: 12 }])
    ];
    expect(
      resolveAnnotationFromSearchHits(shortToken, ambiguousHits, pages, { activeFileHash: "hash-v2" }).status
    ).toBe("stale");
  });

  it("preserves legacy highlights on scanned PDFs without text layers while building hyphen fallbacks", () => {
    expect(buildAnnotationVerificationQueries("multi- dimensional reference")).toEqual([
      "multi- dimensional reference",
      "multidimensional reference"
    ]);
    const pages = [makePageInfo(0, 600, 800)];
    const scannedAnn = makeAnnotation({
      id: 14,
      page_number: 1,
      position: {
        schema: "pdf-text-selection-v1",
        pageNumber: 1,
        pageWidth: 600,
        pageHeight: 800,
        geometry: "legacy-dom",
        rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.02 }]
      }
    });
    const scannedRes = resolveAnnotationFromSearchHits(scannedAnn, [], pages, {
      hasExtractableText: false
    });
    expect(scannedRes.status).toBe("verified");
    expect(scannedRes.position?.rects).toHaveLength(1);
  });
});

