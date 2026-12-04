import { describe, expect, it } from "vitest";
import { ZoomMode } from "@embedpdf/plugin-stage";
import type { OutlineItem, PdfLinkTarget, PageDestination } from "@embedpdf/engine-core/runtime";
import type { PageInfo } from "@embedpdf/core";
import type { SearchHit } from "@embedpdf/plugin-search";
import {
  buildEmbedOutlineItems,
  buildNormalizedPositionFromPageRects,
  buildSavedPageHighlightSegments,
  destinationPageNumber,
  extractCitationNumberFromSelection,
  fromEmbedPdfZoomMode,
  hitTestAnnotationAtNormalizedPoint,
  mapSearchHitsToMatches,
  normalizeSpreadMode,
  toEmbedPdfFlow,
  toEmbedPdfRotation,
  toEmbedPdfZoomSpec
} from "./embedpdf-helpers";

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
});
