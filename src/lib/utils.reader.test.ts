import { describe, expect, it } from "vitest";
import type { Annotation, PaperFile } from "../types";
import {
  annotationHighlightRects,
  annotationPageNumber,
  annotationsForFile,
  chooseReaderFileId,
  clampPdfPage,
  clampPdfScale,
  countTextMatches,
  decorateTextLayerSpans,
  escapeHtml,
  flattenHighlightRects,
  pdfBookmarksForFile,
  pdfPageSizingProps,
  pdfTextSearchMatches,
  pdfZoomLabel,
  pdfZoomSelectValue,
  parsedPdfPages,
  readerPageForFile,
  readPdfReaderState,
  renderPdfSearchTextItem,
  rotateHighlightRect,
  textSnippet,
  tightenHighlightRect,
  totalPdfPageCount,
  updatePdfReaderState,
  normalizePdfRotation,
  roundRatio,
  isFiniteRatio
} from "./utils";

function file(overrides: Partial<PaperFile>): PaperFile {
  return {
    id: 1,
    paper_id: 1,
    path: "/tmp/demo.pdf",
    source: "local",
    parse_status: "parsed",
    ...overrides
  };
}

function annotation(overrides: Partial<Annotation>): Annotation {
  return {
    id: 1,
    paper_id: 1,
    text: "highlight",
    color: "#fde047",
    source: "local",
    created_at: "2026-07-07T00:00:00Z",
    updated_at: "2026-07-07T00:00:00Z",
    ...overrides
  };
}

describe("PDF text parsing and search helpers", () => {
  it("splits page markers and falls back to page 1 when markers are absent", () => {
    expect(parsedPdfPages("plain text")).toEqual([{ pageNumber: 1, text: "plain text" }]);
    expect(parsedPdfPages("[Page 2]\nAlpha\n[Page 10]\nBeta")).toEqual([
      { pageNumber: 2, text: "Alpha" },
      { pageNumber: 10, text: "Beta" }
    ]);
  });

  it("searches case-insensitively, treats regex characters literally, and preserves page numbers", () => {
    const matches = pdfTextSearchMatches("[Page 3]\nA+B and a+b\n[Page 4]\nmissing", "a+b");

    expect(matches).toHaveLength(2);
    expect(matches.map((match) => match.pageNumber)).toEqual([3, 3]);
    expect(matches[0]?.snippet).toContain("A+B");
  });

  it("escapes and highlights PDF search text without raw HTML injection", () => {
    expect(escapeHtml(`<script>&"'</script>`)).toBe("&lt;script&gt;&amp;&quot;&#039;&lt;/script&gt;");
    expect(renderPdfSearchTextItem(`<b>Needle</b>`, "needle")).toBe("&lt;b&gt;<mark class=\"pdf-search-mark\">Needle</mark>&lt;/b&gt;");
    expect(countTextMatches("A+B a+b aab", "a+b")).toBe(2);
  });

  it("builds compact snippets with ellipses around long context", () => {
    const text = `${"x".repeat(80)} target ${"y".repeat(90)}`;
    const snippet = textSnippet(text, 80, "target".length);

    expect(snippet.startsWith("...")).toBe(true);
    expect(snippet.endsWith("...")).toBe(true);
    expect(snippet).toContain("target");
  });
});

describe("PDF reader math and bounds helpers", () => {
  it("normalizes rotations and ratio values", () => {
    expect(normalizePdfRotation(-90)).toBe(270);
    expect(normalizePdfRotation(45)).toBe(90);
    expect(normalizePdfRotation(360)).toBe(0);
    expect(normalizePdfRotation(Number.NaN)).toBe(0);
    expect(roundRatio(1.234567)).toBe(1);
    expect(roundRatio(-0.1)).toBe(0);
    expect(isFiniteRatio(0.5)).toBe(true);
    expect(isFiniteRatio(1.1)).toBe(false);
  });

  it("rotates highlight rectangles for 0/90/180/270 degrees", () => {
    const rect = { x: 0.1, y: 0.2, width: 0.3, height: 0.4 };

    expect(rotateHighlightRect(rect, 0)).toEqual(rect);
    expect(rotateHighlightRect(rect, 90)).toEqual({ x: 0.4, y: 0.1, width: 0.4, height: 0.3 });
    expect(rotateHighlightRect(rect, 180)).toEqual({ x: 0.6, y: 0.4, width: 0.3, height: 0.4 });
    expect(rotateHighlightRect(rect, 270)).toEqual({ x: 0.2, y: 0.6, width: 0.4, height: 0.3 });
  });

  it("clamps page/scale and returns stable zoom labels and sizing props", () => {
    expect(clampPdfPage(-1, 20)).toBe(1);
    expect(clampPdfPage(99, 20)).toBe(20);
    expect(clampPdfScale()).toBe(1.05);
    expect(clampPdfScale(10)).toBe(4);
    expect(clampPdfScale(0.1)).toBe(0.5);
    expect(pdfZoomLabel("auto", 1.2)).toBe("自动缩放");
    expect(pdfZoomLabel("custom", 1.25)).toBe("125%");
    expect(pdfZoomSelectValue(1.25)).toBe("1.25");
    expect(pdfZoomSelectValue(1.05)).toBe("1.05");
    expect(pdfPageSizingProps("fit-width", 1.5, 720)).toEqual({ width: 720 });
    expect(pdfPageSizingProps("fit-page", 1.5, undefined, 900)).toEqual({ height: 900 });
    expect(pdfPageSizingProps("custom", 1.5)).toEqual({ scale: 1.5 });
    expect(totalPdfPageCount(undefined, 12, 3)).toBe(12);
    expect(totalPdfPageCount(4.8, 12, 3)).toBe(12);
  });
});

describe("PDF reader state and file helpers", () => {
  it("chooses a local PDF before Mendeley remote placeholders", () => {
    const files = [
      file({ id: 1, path: "mendeley-api://remote", source: "mendeley-api", parse_status: "remote" }),
      file({ id: 2, path: "/tmp/local.pdf", source: "local", parse_status: "parsed" })
    ];

    expect(chooseReaderFileId(files, 1)).toBe(2);
    expect(chooseReaderFileId(files, 2)).toBe(2);
  });

  it("sanitizes stored PDF reader state", () => {
    window.localStorage.setItem(
      "paper-agent.pdfReaderState.5",
      JSON.stringify({
        fileId: 2,
        page: 4,
        scale: 1.234,
        viewMode: "fit-width",
        pageLayout: "continuous",
        rotation: 450,
        filePages: { "2": 8, bad: -1 },
        bookmarks: {
          "2": [
            { id: "b", page: 3, label: "B", createdAt: "2026-01-02" },
            { id: "a", page: 1, label: "A", createdAt: "2026-01-01" },
            { id: "bad", page: 0, label: "Bad", createdAt: "2026-01-03" }
          ],
          bad: "not-array"
        }
      })
    );

    expect(readPdfReaderState(5)).toEqual({
      fileId: 2,
      page: 4,
      scale: 1.234,
      viewMode: "fit-width",
      pageLayout: "continuous",
      rotation: 90,
      filePages: { "2": 8 },
      bookmarks: {
        "2": [
          { id: "a", page: 1, label: "A", createdAt: "2026-01-01" },
          { id: "b", page: 3, label: "B", createdAt: "2026-01-02" }
        ]
      }
    });
  });

  it("updates reader state and reads pages/bookmarks for a file", () => {
    updatePdfReaderState(7, (current) => ({
      ...current,
      filePages: { "10": 6 },
      bookmarks: { "10": [{ id: "b", page: 2, label: "Second", createdAt: "2026-01-02" }] }
    }));

    const state = readPdfReaderState(7);
    expect(readerPageForFile(state, 10)).toBe(6);
    expect(pdfBookmarksForFile(state, 10)).toEqual([{ id: "b", page: 2, label: "Second", createdAt: "2026-01-02" }]);
    expect(readerPageForFile(state, 11)).toBeUndefined();
    expect(pdfBookmarksForFile(state, 11)).toEqual([]);
  });
});

describe("annotation geometry helpers", () => {
  it("extracts page numbers from explicit page or position formats", () => {
    expect(annotationPageNumber(annotation({ page_number: 5 }))).toBe(5);
    expect(annotationPageNumber(annotation({ position: { pageNumber: 6 } }))).toBe(6);
    expect(annotationPageNumber(annotation({ position: { pageIndex: 6 } }))).toBe(7);
    expect(annotationPageNumber(annotation({}))).toBeNull();
  });

  it("filters annotations by file and only returns valid highlight rects for the target page", () => {
    const annotations = [
      annotation({ id: 1, file_id: 2 }),
      annotation({
        id: 2,
        file_id: 3,
        position: {
          schema: "pdf-text-selection-v1",
          pageNumber: 4,
          pageWidth: 100,
          pageHeight: 100,
          rects: [
            { x: 0.1, y: 0.2, width: 0.3, height: 0.4 },
            { x: 2, y: 0, width: 1, height: 1 },
            { x: 0.1, y: 0.2, width: 0, height: 0.4 }
          ]
        }
      })
    ];

    expect(annotationsForFile(annotations, 2).map((item) => item.id)).toEqual([1]);
    expect(annotationsForFile(annotations)).toHaveLength(2);
    expect(annotationHighlightRects(annotations[1], 4)).toEqual([{ x: 0.1, y: 0.2, width: 0.3, height: 0.4 }]);
    expect(annotationHighlightRects(annotations[1], 5)).toEqual([]);
  });

  it("decorates citation markers split across text layer spans", () => {
    const layer = document.createElement("div");
    for (const text of ["since the 1970s [", "17", "], fashion retrieval ["]) {
      const span = document.createElement("span");
      span.textContent = text;
      layer.appendChild(span);
    }
    const end = document.createElement("div");
    end.className = "endOfContent";
    layer.appendChild(end);
    const changed = decorateTextLayerSpans(layer, "", null);
    expect(changed).toBe(true);
    const markers = layer.querySelectorAll(".pdf-citation-marker");
    expect(markers.length).toBeGreaterThan(0);
    for (const marker of Array.from(markers)) {
      expect(marker.getAttribute("data-citation")).toBe("17");
    }
    const joined = Array.from(layer.children).map((span) => span.textContent).join("");
    expect(joined).toBe("since the 1970s [17], fashion retrieval [");
  });

  it("decorates search hits across spans and keeps citation hits marked", () => {
    const layer = document.createElement("div");
    for (const text of ["query de", "composition, hybrid"]) {
      const span = document.createElement("span");
      span.textContent = text;
      layer.appendChild(span);
    }
    const end = document.createElement("div");
    end.className = "endOfContent";
    layer.appendChild(end);
    const changed = decorateTextLayerSpans(layer, "decomposition", null);
    expect(changed).toBe(true);
    expect(layer.querySelectorAll(".pdf-search-mark").length).toBeGreaterThan(0);
    // 再次执行不会产生重复标记（幂等）
    const before = layer.innerHTML;
    decorateTextLayerSpans(layer, "decomposition", null);
    expect(layer.innerHTML).toBe(before);
  });

  it("tightens highlight rects to hug the text with spacing between lines", () => {
    const rect = { x: 0.1, y: 0.2, width: 0.5, height: 0.1 };
    const tightened = tightenHighlightRect(rect);
    expect(tightened.height).toBeCloseTo(0.068, 6);
    // Vertically centered inside the original line box (gaps above and below).
    expect(tightened.y).toBeCloseTo(0.216, 6);
    expect(tightened.y + tightened.height).toBeCloseTo(rect.y + rect.height - tightened.y + rect.y, 6);
    // Small horizontal inset so the color hugs the text and not the empty margin.
    expect(tightened.width).toBeCloseTo(0.5 * (1 - 0.004 * 2), 6);
    expect(tightened.x).toBeCloseTo(0.1 + 0.5 * 0.004, 6);
  });

  it("keeps tightening compatible with rotation and flattening", () => {
    const rect = { x: 0.1, y: 0.2, width: 0.5, height: 0.1 };
    const rotated = rotateHighlightRect(tightenHighlightRect(rect), 90);
    expect(rotated.width).toBeCloseTo(0.068, 6);
    expect(rotated.height).toBeCloseTo(0.5 * (1 - 0.004 * 2), 6);
    const segments = flattenHighlightRects([
      { rect: tightenHighlightRect(rect), color: "#ef4444" },
      { rect: tightenHighlightRect({ ...rect }), color: "#3b82f6" }
    ]);
    expect(segments).toHaveLength(1);
    expect(segments[0].color).toBe("#ef4444");
  });

  it("flattens overlapping highlight rects without stacking colors", () => {
    const rect = { x: 0.1, y: 0.2, width: 0.4, height: 0.08 };
    const segments = flattenHighlightRects([
      { rect, color: "#ef4444" },
      { rect: { ...rect }, color: "#3b82f6" }
    ]);
    // Exact duplicate: only the topmost entry survives and nothing overlaps.
    expect(segments).toHaveLength(1);
    expect(segments[0].color).toBe("#ef4444");
    expect(segments[0].rect).toEqual(rect);
  });

  it("keeps separate rectangles fully intact when they do not overlap", () => {
    const segments = flattenHighlightRects([
      { rect: { x: 0.1, y: 0.1, width: 0.2, height: 0.05 }, color: "#ef4444" },
      { rect: { x: 0.4, y: 0.1, width: 0.2, height: 0.05 }, color: "#3b82f6" }
    ]);
    expect(segments).toHaveLength(2);
    expect(segments.map((segment) => segment.color)).toEqual(["#ef4444", "#3b82f6"]);
  });

  it("splits partially overlapping rectangles so every region draws once", () => {
    const segments = flattenHighlightRects([
      { rect: { x: 0, y: 0, width: 0.5, height: 0.3 }, color: "#ef4444" },
      { rect: { x: 0.25, y: 0, width: 0.5, height: 0.3 }, color: "#3b82f6" }
    ]);
    const totalArea = segments.reduce((sum, segment) => sum + segment.rect.width * segment.rect.height, 0);
    // Union is 0.75 x 0.3; the overlapped left half of the second rect is cut
    // away entirely, leaving red 0-0.5 and blue 0.5-0.75.
    expect(totalArea).toBeCloseTo(0.225, 6);
    expect(segments).toHaveLength(2);
    expect(segments[0]).toMatchObject({ color: "#ef4444", rect: { x: 0, y: 0, width: 0.5, height: 0.3 } });
    expect(segments[1]).toMatchObject({ color: "#3b82f6", rect: { x: 0.5, y: 0, width: 0.25, height: 0.3 } });
    expect(segments[0].rect.width * segments[0].rect.height + segments[1].rect.width * segments[1].rect.height).toBeCloseTo(0.225, 6);
  });

  it("collapses nested same-text highlights into the topmost color only", () => {
    const lineRects = [
      { x: 0.2, y: 0.3, width: 0.6, height: 0.05 },
      { x: 0.2, y: 0.35, width: 0.6, height: 0.05 },
      { x: 0.2, y: 0.4, width: 0.6, height: 0.05 }
    ];
    const segments = flattenHighlightRects([
      ...lineRects.map((rect) => ({ rect, color: "#ef4444" })),
      ...lineRects.slice(1).map((rect) => ({ rect, color: "#3b82f6" })),
      ...lineRects.slice(2).map((rect) => ({ rect, color: "#22c55e" }))
    ]);
    // The duplicated lower-priority highlights are fully covered by the topmost
    // one: no pixel region is drawn twice, so colors cannot stack and darken.
    expect(segments).toHaveLength(3);
    expect(segments.map((segment) => segment.color)).toEqual(["#ef4444", "#ef4444", "#ef4444"]);
    for (let i = 0; i < segments.length; i += 1) {
      for (let j = i + 1; j < segments.length; j += 1) {
        const a = segments[i].rect;
        const b = segments[j].rect;
        const overlapX = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
        const overlapY = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
        expect(overlapX <= 0 || overlapY <= 0).toBe(true);
      }
    }
    const yValues = segments.map((segment) => segment.rect.y).sort((l, r) => l - r);
    expect(yValues).toEqual([0.3, 0.35, 0.4]);
  });
});
