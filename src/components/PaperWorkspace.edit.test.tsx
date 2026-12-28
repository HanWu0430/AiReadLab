import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Paper } from "../types";
import type { AnnotationPositionResolution } from "./pdf/embedpdf-helpers";

const { apiMock, goToPageSpy } = vi.hoisted(() => ({
  goToPageSpy: vi.fn(),
  apiMock: {
    fileUrl: vi.fn((fileId: number) => `/api/files/${fileId}`),
    listPaperSections: vi.fn(async () => ({ paper_id: 1, file_id: 10, sections: [] })),
    listReportVersions: vi.fn(async () => []),
    getPaperKnowledgeStatus: vi.fn(async () => null),
    updateAnnotation: vi.fn(async () => ({ ok: true }))
  }
}));

vi.mock("../api", () => ({
  api: apiMock
}));

vi.mock("./pdf/EmbedPdfReader", () => {
  const defaultState = {
    ready: true,
    currentPage: 1,
    totalPages: 5,
    zoomLevel: 1,
    viewMode: "auto",
    outline: [],
    searchMatches: [],
    activeSearchIndex: 0,
    canJumpBack: false,
    jumpBackPage: null,
    loadingSlow: false
  };
  const actions = {
    goToPage: goToPageSpy,
    setZoomSpec: vi.fn(),
    zoomStep: vi.fn(),
    previousSearchHit: vi.fn(),
    nextSearchHit: vi.fn(),
    goToSearchHit: vi.fn(),
    goToOutlineItem: vi.fn(),
    jumpBack: vi.fn(),
    setTool: vi.fn(),
    clearSelection: vi.fn(),
    renderPageThumbnail: vi.fn(async () => null)
  };
  return {
    DEFAULT_BRIDGE_STATE: defaultState,
    NOOP_ACTIONS: actions,
    EmbedPdfSessionProvider: ({ children }: { children: unknown }) => <>{children}</>,
    EmbedPdfBridgeSync: () => null,
    EmbedPdfThumbnailList: () => null,
    EmbedPdfStage: ({
      annotations,
      onEditAnnotation,
      onAnnotationAlignmentsChange
    }: {
      annotations: NonNullable<Paper["annotations"]>;
      onEditAnnotation: (annotation: NonNullable<Paper["annotations"]>[number]) => void;
      onAnnotationAlignmentsChange?: (alignments: Record<number, AnnotationPositionResolution>) => void;
    }) => (
      <div data-testid="mock-embedpdf-stage">
        {annotations[0] && (
          <button type="button" onClick={() => onEditAnnotation(annotations[0])}>
            编辑详情
          </button>
        )}
        <button
          type="button"
          onClick={() =>
            onAnnotationAlignmentsChange?.({
              [annotations[0].id]: {
                annotationId: annotations[0].id,
                status: "stale",
                pageNumber: 1,
                position: {
                  schema: "pdf-text-selection-v1",
                  pageNumber: 1,
                  pageWidth: 600,
                  pageHeight: 800,
                  geometry: "legacy-dom",
                  rects: []
                }
              },
              ...(annotations[1]
                ? {
                    [annotations[1].id]: {
                      annotationId: annotations[1].id,
                      status: "reanchored",
                      pageNumber: 3,
                      position: {
                        schema: "pdf-text-selection-v1",
                        pageNumber: 3,
                        pageWidth: 600,
                        pageHeight: 800,
                        geometry: "pdfium-text",
                        fileHash: "hash-current",
                        rects: [{ x: 0.1, y: 0.4, width: 0.3, height: 0.02 }]
                      }
                    }
                  }
                : {})
            })
          }
        >
          触发校验结果
        </button>
      </div>
    )
  };
});

import { PaperWorkspace } from "./PaperWorkspace";

function makePaper(): Paper {
  return {
    id: 1,
    title: "VISOR Test Paper",
    authors: [{ name: "Alice" }],
    year: "2027",
    source: "local",
    read_status: "reading",
    tags: [],
    collections: [],
    files: [
      {
        id: 10,
        paper_id: 1,
        path: "/tmp/visor.pdf",
        original_name: "visor.pdf",
        mime_type: "application/pdf",
        file_hash: "hash-current",
        page_count: 5,
        source: "upload",
        parse_status: "done",
        parsed_text: "Page 1 content\nExisting training-free reformulations"
      }
    ],
    sections: [],
    annotations: [
      {
        id: 101,
        paper_id: 1,
        file_id: 10,
        text: "Existing training-free reformulations rely on ungrounded difference scaling.",
        translation: "现有的无需训练的重构方法依赖无根据的差异缩放。",
        note: "这里说的不对",
        page_number: 1,
        color: "#facc15",
        source: "local",
        created_at: "2026-12-20T00:00:00Z",
        updated_at: "2026-12-20T00:00:00Z",
        position: {
          schema: "pdf-text-selection-v1",
          pageNumber: 1,
          pageWidth: 600,
          pageHeight: 800,
          geometry: "legacy-dom",
          rects: [{ x: 0.1, y: 0.2, width: 0.3, height: 0.04 }]
        }
      },
      {
        id: 102,
        paper_id: 1,
        file_id: 10,
        text: "Outperforming frozen PDV-F by +7.06 pp on CIRCO and +2.36 pp on FashionIQ.",
        page_number: 1,
        color: "#38bdf8",
        source: "local",
        created_at: "2026-12-20T00:01:00Z",
        updated_at: "2026-12-20T00:01:00Z",
        position: {
          schema: "pdf-text-selection-v1",
          pageNumber: 1,
          pageWidth: 600,
          pageHeight: 800,
          geometry: "legacy-dom",
          rects: [{ x: 0.1, y: 0.5, width: 0.35, height: 0.02 }]
        }
      }
    ]
  };
}

describe("PaperWorkspace annotation edit reveal & alignment UI", () => {
  beforeEach(() => {
    window.localStorage.clear();
    goToPageSpy.mockClear();
    apiMock.updateAnnotation.mockClear();
  });

  afterEach(() => {
    cleanup();
    window.localStorage.clear();
  });

  it("expands a collapsed or focus-mode right panel and shows the edit form even under an active filter", async () => {
    window.localStorage.setItem("paper-agent.assistantCollapsed", "true");
    window.localStorage.setItem("paper-agent.readerFocusMode", "true");

    const user = userEvent.setup();
    const onRefresh = vi.fn(async () => {});
    const setMessage = vi.fn();

    render(<PaperWorkspace paper={makePaper()} onRefresh={onRefresh} setMessage={setMessage} />);

    const workspace = document.querySelector(".workspace")!;
    expect(workspace).toHaveClass("assistant-collapsed");
    expect(workspace).toHaveClass("reader-focus-mode");

    // Apply a color filter that does NOT match annotation #101 (#facc15)
    await user.click(screen.getByTitle("筛选颜色 #38bdf8"));
    expect(screen.queryByText(/Existing training-free reformulations/)).not.toBeInTheDocument();

    // Switch tab away to metadata before triggering edit from PDF popover
    await user.click(screen.getByRole("button", { name: "文献信息" }));
    expect(document.querySelector(".annotation-edit-form")).toBeNull();

    // Spy on scrollIntoView to confirm edited card is scrolled into view
    const scrollIntoViewSpy = vi.fn();
    HTMLElement.prototype.scrollIntoView = scrollIntoViewSpy;

    // Click "编辑详情" from the PDF stage popover handler
    await user.click(screen.getByRole("button", { name: "编辑详情" }));

    expect(workspace).not.toHaveClass("assistant-collapsed");
    expect(workspace).not.toHaveClass("reader-focus-mode");
    expect(window.localStorage.getItem("paper-agent.assistantCollapsed")).toBe("false");
    expect(window.localStorage.getItem("paper-agent.readerFocusMode")).toBe("false");

    const editForm = await waitFor(() => document.querySelector(".annotation-card.editing .annotation-edit-form"));
    expect(editForm).not.toBeNull();
    expect(within(editForm as HTMLElement).getByDisplayValue("这里说的不对")).toBeInTheDocument();
    await waitFor(() => expect(scrollIntoViewSpy).toHaveBeenCalled());
  });

  it("displays stale and re-anchored alignment statuses and routes jumpToAnnotation accordingly", async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn(async () => {});
    const setMessage = vi.fn();

    render(<PaperWorkspace paper={makePaper()} onRefresh={onRefresh} setMessage={setMessage} />);

    await user.click(screen.getByRole("button", { name: "触发校验结果" }));

    expect(await screen.findByText("位置已过期")).toBeInTheDocument();
    expect(screen.getByText("已重定位")).toBeInTheDocument();
    expect(screen.getByText("第 3 页 · 本地")).toBeInTheDocument();

    const cards = Array.from(document.querySelectorAll<HTMLElement>(".lg-annotation-card"));
    expect(cards).toHaveLength(2);

    // Jump on stale annotation warns user that misaligned highlight was hidden
    await user.click(within(cards[0]).getByRole("button", { name: "定位" }));
    expect(setMessage).toHaveBeenCalledWith(expect.stringContaining("已隐藏错位高亮"));

    // Jump on re-anchored annotation navigates to updated page 3
    await user.click(within(cards[1]).getByRole("button", { name: "定位" }));
    expect(goToPageSpy).toHaveBeenCalledWith(3, expect.objectContaining({ behavior: "smooth" }));
  });
});
