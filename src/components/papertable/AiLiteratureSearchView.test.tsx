import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  formatPaperTableRowCitation,
  papertableToBibtex,
  papertableToCsv,
  papertableToMarkdown
} from "../../lib/papertable-citations";
import type { AgentSession, AgentSseEvent, PaperTable, PaperTableRow } from "../../types";

const mockAgentApi = vi.hoisted(() => ({
  listSessions: vi.fn(),
  createSession: vi.fn(),
  updateSession: vi.fn(),
  deleteSession: vi.fn(),
  getSessionMessages: vi.fn(),
  streamTurn: vi.fn(),
  cancelSessionTurn: vi.fn(),
  confirmAction: vi.fn(),
  rejectAction: vi.fn(),
  listSelectableModels: vi.fn(),
  listSessionPapertables: vi.fn(),
  getPapertable: vi.fn(),
  updatePapertable: vi.fn(),
  deletePapertable: vi.fn(),
  deletePapertableRow: vi.fn(),
  importPapertableRow: vi.fn(),
  importPapertableBatch: vi.fn(),
  streamAddPapertableColumns: vi.fn(),
  deletePapertableColumn: vi.fn()
}));

vi.mock("../../lib/agent-api", () => ({
  agentApi: mockAgentApi
}));

import { AiLiteratureSearchView } from "./AiLiteratureSearchView";

const globalSession: AgentSession = {
  id: "sess-ai-1",
  title: "AI 文献检索",
  scopeType: "global",
  scopeId: null,
  scopeLabel: "全局研究助手",
  approvalMode: "inherit",
  effectiveApprovalMode: "confirm",
  modelOverride: "auto",
  pinned: false,
  archived: false,
  messageCount: 0,
  pendingActionCount: 0,
  createdAt: "2026-12-15T00:00:00Z",
  updatedAt: "2026-12-15T00:00:00Z"
};

const sampleTable: PaperTable = {
  id: "pt_abc123",
  sessionId: "sess-ai-1",
  messageId: 101,
  turnId: "turn-1",
  name: "combined_compositional_image_retrieval_2026.papertable",
  title: "2026 年组合图像检索文献",
  rowCount: 2,
  queryMeta: {
    userIntent: "找 2026 年组合图像检索相关论文",
    expandedQueries: ["Compositional Image Retrieval", "Composed Image Retrieval"],
    yearFrom: 2026,
    yearTo: 2026,
    funnel: {
      rawTotal: 25,
      rawBySource: { arxiv: 25 },
      dedupedTotal: 20,
      finalCount: 2,
      relevanceCounts: { "Highly Relevant": 1, "Moderately Relevant": 1, Tangential: 0 },
      withPdfCount: 2
    }
  },
  columns: [
    { key: "paper", label: "Papers", kind: "builtin" },
    { key: "relevance", label: "Relevance", kind: "builtin" },
    { key: "abstract", label: "Abstract", kind: "builtin" }
  ],
  rows: [
    {
      rowId: "arxiv:2601.00011",
      title: "Unbind, Edit, Then Rebind: On Adaptive Editing for Composed Image Retrieval",
      authors: [
        { name: "Xuhang Lou", role: "author" },
        { name: "Jun Li", role: "author" },
        { name: "Alice Chen", role: "author" },
        { name: "Bob Wang", role: "author" }
      ],
      year: 2026,
      source: "arxiv",
      docType: "Preprint",
      isOpenAccess: true,
      venue: "cs.CV",
      doi: "10.48550/arXiv.2601.00011",
      arxivId: "2601.00011v1",
      url: "https://arxiv.org/abs/2601.00011v1",
      pdfUrl: "https://arxiv.org/pdf/2601.00011v1",
      citationCount: null,
      abstract:
        "Composed Image Retrieval aims to retrieve the target image given a reference image and a textual modification. We propose REBIND.",
      localPaperId: null,
      localPaperTitle: null,
      relevance: {
        score: 100,
        tag: "Highly Relevant",
        reasoning: "提出 REBIND 解耦-编辑-重组管线，直接解决组合图像检索任务。"
      }
    },
    {
      rowId: "arxiv:2602.00022",
      title: "CtrlCIR: Condition-Controlled Composed Image Retrieval",
      authors: [{ name: "Junyeong Jang", role: "author" }],
      year: 2026,
      source: "arxiv",
      docType: "Preprint",
      isOpenAccess: true,
      venue: "cs.CV",
      arxivId: "2602.00022v1",
      url: "https://arxiv.org/abs/2602.00022v1",
      pdfUrl: "https://arxiv.org/pdf/2602.00022v1",
      abstract: "Uses explicit conditions to refine composed image retrieval.",
      localPaperId: null,
      localPaperTitle: null,
      relevance: {
        score: 76,
        tag: "Moderately Relevant",
        reasoning: "围绕条件控制改进参考图检索。"
      }
    }
  ],
  suggestions: ["对比分析这 2 篇论文的主要研究方法路线"],
  createdAt: "2026-12-15T00:00:00Z",
  updatedAt: "2026-12-15T00:00:00Z"
};

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
  mockAgentApi.listSessions.mockResolvedValue({ items: [globalSession], total: 1 });
  mockAgentApi.createSession.mockResolvedValue(globalSession);
  mockAgentApi.getSessionMessages.mockResolvedValue({ session: globalSession, messages: [] });
  mockAgentApi.listSessionPapertables.mockResolvedValue({ items: [], total: 0 });
  mockAgentApi.listSelectableModels.mockResolvedValue({ routing: { defaultTier: "balanced", autoRoutingEnabled: true, slots: {}, fallbacks: [] }, providers: [] });
});

describe("papertable citation formatters", () => {
  it("formats BibTeX, GB/T 7714, APA, MLA and table exports", () => {
    const row = sampleTable.rows[0];
    const bib = formatPaperTableRowCitation(row, "bibtex");
    expect(bib).toContain("@article{lou2026unbind");
    expect(bib).toContain("eprint = {2601.00011v1}");

    const gbt = formatPaperTableRowCitation(row, "gbt7714");
    expect(gbt).toContain("LOU X, LI J, CHEN A, et al.");
    expect(gbt).toContain("[J/OL]");

    const apa = formatPaperTableRowCitation(row, "apa");
    expect(apa).toContain("Lou, X., Li, J., Chen, A., & Wang, B. (2026).");

    const mla = formatPaperTableRowCitation(row, "mla");
    expect(mla).toContain("Lou, Xuhang, et al.");

    expect(papertableToBibtex(sampleTable.rows)).toContain("@article{jang2026ctrlcir");
    expect(papertableToCsv(sampleTable)).toContain("relevance_score");
    expect(papertableToMarkdown(sampleTable)).toContain("Unbind, Edit, Then Rebind");

    const tableWithCustomCols: PaperTable = {
      ...sampleTable,
      columns: [...sampleTable.columns, { key: "datasets", label: "使用数据集 (Datasets)", kind: "custom" }],
      rows: [
        {
          ...sampleTable.rows[0],
          customCells: { datasets: { value: "Fashion-IQ, CIRR", status: "ready" } }
        },
        sampleTable.rows[1]
      ]
    };
    expect(papertableToCsv(tableWithCustomCols)).toContain("使用数据集 (Datasets)");
    expect(papertableToCsv(tableWithCustomCols)).toContain("Fashion-IQ, CIRR");
    expect(papertableToMarkdown(tableWithCustomCols)).toContain("- 使用数据集 (Datasets)：Fashion-IQ, CIRR");
  });
});

describe("AiLiteratureSearchView", () => {
  it("streams search, renders Papertable canvas, opens Detail SlideOver, Cite dialog, and imports row", async () => {
    const user = userEvent.setup();
    const onLibraryChanged = vi.fn(async () => {});
    const onOpenPaper = vi.fn(async () => {});
    const setMessage = vi.fn();

    const importedTable: PaperTable = {
      ...sampleTable,
      rows: [
        { ...sampleTable.rows[0], localPaperId: 42, localPaperTitle: sampleTable.rows[0].title },
        sampleTable.rows[1]
      ]
    };

    mockAgentApi.streamTurn.mockImplementation(
      async (_sessionId: string, _payload: unknown, onEvent: (evt: AgentSseEvent) => void) => {
        onEvent({
          event: "turn_start",
          data: { sessionId: globalSession.id, turnId: "turn-1", userMessageId: 100, assistantMessageId: 101, approvalMode: "confirm" }
        });
        onEvent({ event: "status", data: { phase: "expanding", text: "正在扩展学术检索词..." } });
        onEvent({ event: "papertable_created", data: sampleTable });
        onEvent({ event: "delta", data: { text: "检索结果：arXiv 25 篇，筛选 2 篇。" } });
        onEvent({ event: "suggestions", data: { items: sampleTable.suggestions } });
        onEvent({
          event: "turn_done",
          data: { sessionId: globalSession.id, turnId: "turn-1", assistantMessageId: 101, status: "completed", papertableCount: 1 }
        });
      }
    );

    // After stream finishes, reload returns persisted message & table
    mockAgentApi.getSessionMessages.mockResolvedValue({
      session: globalSession,
      messages: [
        {
          id: 100,
          sessionId: globalSession.id,
          turnId: "turn-1",
          role: "user",
          content: "帮我找 2026 年组合图像检索论文",
          citations: [],
          status: "completed",
          toolCalls: [],
          actions: [],
          createdAt: "2026-12-15T00:00:00Z"
        },
        {
          id: 101,
          sessionId: globalSession.id,
          turnId: "turn-1",
          role: "assistant",
          content: "检索结果：arXiv 25 篇，筛选 2 篇。",
          citations: [],
          papertables: [
            {
              id: sampleTable.id,
              sessionId: sampleTable.sessionId,
              messageId: 101,
              turnId: "turn-1",
              name: sampleTable.name,
              title: sampleTable.title,
              rowCount: 2,
              createdAt: sampleTable.createdAt,
              updatedAt: sampleTable.updatedAt
            }
          ],
          suggestions: sampleTable.suggestions,
          status: "completed",
          toolCalls: [],
          actions: [],
          createdAt: "2026-12-15T00:00:00Z"
        }
      ]
    });
    mockAgentApi.listSessionPapertables.mockResolvedValue({ items: [sampleTable], total: 1 });
    mockAgentApi.importPapertableRow.mockResolvedValue({
      importResult: {
        paper: { id: 42, title: sampleTable.rows[0].title },
        created: true,
        appliedFields: ["title"]
      },
      papertable: importedTable
    });
    mockAgentApi.deletePapertableRow.mockResolvedValue({
      ...importedTable,
      rowCount: 1,
      rows: [importedTable.rows[0]]
    });

    render(
      <AiLiteratureSearchView
        onLibraryChanged={onLibraryChanged}
        onOpenPaper={onOpenPaper}
        setMessage={setMessage}
      />
    );

    const textarea = await screen.findByPlaceholderText(/描述想找的研究方向/);
    await user.type(textarea, "帮我找 2026 年组合图像检索论文");
    await user.click(screen.getByRole("button", { name: "发送检索请求" }));

    // Verify table renders in right canvas and artifact card renders in chat
    expect(await screen.findByText("Papers (2)")).toBeInTheDocument();
    expect(screen.getByText("100/100")).toBeInTheDocument();
    expect(screen.getByText("Highly Relevant")).toBeInTheDocument();
    expect(screen.getByText("对比分析这 2 篇论文的主要研究方法路线")).toBeInTheDocument();

    // Filter to Highly Relevant only
    await user.click(screen.getByRole("button", { name: /高度相关/ }));
    expect(screen.getByText("Papers (1)")).toBeInTheDocument();
    expect(screen.queryByText(/CtrlCIR/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /全部/ }));
    expect(screen.getByText("Papers (2)")).toBeInTheDocument();

    // Click paper title to open Figure 2 Slide-Over Detail Drawer
    await user.click(screen.getByRole("button", { name: /^Unbind, Edit, Then Rebind/ }));
    const drawer = await screen.findByTestId("papertable-detail-drawer");
    expect(within(drawer).getByText("Preprint")).toBeInTheDocument();
    expect(within(drawer).getByText("Details")).toBeInTheDocument();
    expect(within(drawer).getByText("... +1 more")).toBeInTheDocument();

    // Expand remaining author
    await user.click(within(drawer).getByRole("button", { name: "... +1 more" }));
    expect(within(drawer).getByText(/Bob Wang/)).toBeInTheDocument();

    // Save to Library from detail drawer
    await user.click(within(drawer).getByRole("button", { name: "Save to Library" }));
    await waitFor(() => expect(mockAgentApi.importPapertableRow).toHaveBeenCalledWith("pt_abc123", "arxiv:2601.00011", { downloadPdf: false, buildKnowledge: true }));
    expect(await within(drawer).findByRole("button", { name: "打开精读" })).toBeInTheDocument();

    // Open Cite popover from drawer and switch to GB/T 7714
    await user.click(within(drawer).getByRole("button", { name: "Cite" }));
    const citeDialog = await screen.findByRole("dialog", { name: "生成规范引文" });
    await user.click(within(citeDialog).getByRole("tab", { name: "GB/T 7714" }));
    expect(within(citeDialog).getByText(/LOU X, LI J, CHEN A, et al\./)).toBeInTheDocument();
    await user.click(within(citeDialog).getByRole("button", { name: "关闭引文弹窗" }));

    // Close detail drawer and open local paper from table badge
    await user.click(within(drawer).getByRole("button", { name: "关闭论文详情" }));
    expect(screen.queryByTestId("papertable-detail-drawer")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /已在库中 · 打开精读/ }));
    expect(onOpenPaper).toHaveBeenCalledWith(42, sampleTable.rows[0].title);

    // Delete second row from table
    await user.click(screen.getByRole("button", { name: /移除 CtrlCIR/ }));
    await waitFor(() => expect(mockAgentApi.deletePapertableRow).toHaveBeenCalledWith("pt_abc123", "arxiv:2602.00022"));
    expect(await screen.findByText("Papers (1)")).toBeInTheDocument();

    // Open "+ Add columns" dialog and stream new custom columns
    const withNewColsPending: PaperTable = {
      ...importedTable,
      rowCount: 1,
      rows: [
        {
          ...importedTable.rows[0],
          customCells: {
            method: { value: "", status: "pending" },
            datasets: { value: "", status: "pending" }
          }
        }
      ],
      columns: [
        ...importedTable.columns,
        { key: "method", label: "研究方法 (Method)", kind: "custom" },
        { key: "datasets", label: "使用数据集 (Datasets)", kind: "custom" }
      ]
    };
    const withNewColsDone: PaperTable = {
      ...withNewColsPending,
      rows: [
        {
          ...withNewColsPending.rows[0],
          customCells: {
            method: { value: "REBIND pipeline", status: "ready" },
            datasets: { value: "Fashion-IQ, CIRR", status: "ready" }
          }
        }
      ]
    };

    mockAgentApi.streamAddPapertableColumns.mockImplementation(
      async (_tableId: string, _payload: unknown, onEvent: (evt: unknown) => void) => {
        onEvent({ event: "papertable_updated", data: withNewColsPending });
        onEvent({
          event: "papertable_cell_delta",
          data: {
            tableId: "pt_abc123",
            updates: [
              {
                rowId: "arxiv:2601.00011",
                cells: {
                  method: { value: "REBIND pipeline", status: "ready" },
                  datasets: { value: "Fashion-IQ, CIRR", status: "ready" }
                }
              }
            ]
          }
        });
        onEvent({ event: "papertable_updated", data: withNewColsDone });
        onEvent({ event: "done", data: { tableId: "pt_abc123" } });
      }
    );
    mockAgentApi.deletePapertableColumn.mockResolvedValue({
      ...importedTable,
      rowCount: 1,
      rows: [importedTable.rows[0]]
    });

    await user.click(screen.getByRole("button", { name: /\+ Add columns/ }));
    const addDialog = await screen.findByTestId("add-columns-dialog");
    await user.click(within(addDialog).getByRole("button", { name: /开始抽取/ }));

    expect(await screen.findByText("REBIND pipeline")).toBeInTheDocument();
    expect(screen.getByText("Fashion-IQ, CIRR")).toBeInTheDocument();

    // Detail slide-over also renders extracted custom fields
    await user.click(screen.getByRole("button", { name: /^Unbind, Edit, Then Rebind/ }));
    const refreshedDrawer = await screen.findByTestId("papertable-detail-drawer");
    expect(within(refreshedDrawer).getByText("AI 结构化抽取字段")).toBeInTheDocument();
    expect(within(refreshedDrawer).getByText("Fashion-IQ, CIRR")).toBeInTheDocument();
    await user.click(within(refreshedDrawer).getByRole("button", { name: "关闭论文详情" }));

    // Delete custom column
    await user.click(screen.getByRole("button", { name: /移除列 使用数据集/ }));
    await waitFor(() => expect(mockAgentApi.deletePapertableColumn).toHaveBeenCalledWith("pt_abc123", "datasets"));
  });

  it("downloads PDF when clicking inline bookmark icon on a row with pdfUrl or arxivId", async () => {
    const user = userEvent.setup();
    const openAlexRowWithArxiv: PaperTableRow = {
      rowId: "row_align",
      title: "Scaling Up Visual and Vision-Language Representation Learning With Noisy Text Supervision",
      authors: [{ name: "Chao Jia", role: "author" }],
      year: 2021,
      source: "openalex",
      docType: "Conference",
      isOpenAccess: true,
      venue: "ICML",
      doi: "10.48550/arxiv.2102.05918",
      arxivId: "2102.05918",
      pdfUrl: null,
      citationCount: 7307,
      abstract: "ALIGN dual encoder.",
      relevance: { score: 95, tag: "Highly Relevant", reasoning: "Core vision-language baseline." },
      customCells: {}
    };
    const tableWithOpenAlex: PaperTable = {
      ...sampleTable,
      rowCount: 1,
      rows: [openAlexRowWithArxiv]
    };

    mockAgentApi.listSessionPapertables.mockResolvedValue({ items: [tableWithOpenAlex], total: 1 });
    mockAgentApi.importPapertableRow.mockResolvedValue({
      importResult: {
        paper: { id: 99, title: openAlexRowWithArxiv.title },
        created: true,
        appliedFields: ["title"],
        downloadedFile: { id: 7, originalName: "2102.05918.pdf", status: "downloaded" }
      },
      papertable: {
        ...tableWithOpenAlex,
        rows: [{ ...openAlexRowWithArxiv, localPaperId: 99, localPaperTitle: openAlexRowWithArxiv.title }]
      }
    });

    const onLibraryChanged = vi.fn().mockResolvedValue(undefined);
    const onOpenPaper = vi.fn().mockResolvedValue(undefined);
    const setMessage = vi.fn();

    render(
      <AiLiteratureSearchView
        onLibraryChanged={onLibraryChanged}
        onOpenPaper={onOpenPaper}
        setMessage={setMessage}
      />
    );

    const saveBtn = await screen.findByRole("button", { name: /保存 Scaling Up Visual/ });
    await user.click(saveBtn);

    await waitFor(() =>
      expect(mockAgentApi.importPapertableRow).toHaveBeenCalledWith("pt_abc123", "row_align", {
        downloadPdf: true,
        buildKnowledge: true
      })
    );
    expect(setMessage).toHaveBeenCalledWith(expect.stringContaining("并下载 PDF"));
  });

  it("stops an active literature search stream without leaving spinner or error", async () => {
    const user = userEvent.setup();
    mockAgentApi.cancelSessionTurn.mockResolvedValue({ cancelled: true, sessionId: globalSession.id, cancelledTurns: 1 });
    mockAgentApi.streamTurn.mockImplementation(
      async (_sid, _payload, onEvent: (evt: unknown) => void, signal?: AbortSignal) => {
        onEvent({
          event: "turn_start",
          data: { sessionId: globalSession.id, turnId: "t-pt-stop", userMessageId: 1, assistantMessageId: 2, approvalMode: "confirm" }
        });
        await new Promise<void>((_resolve, reject) => {
          signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
        });
      }
    );
    mockAgentApi.getSessionMessages
      .mockResolvedValueOnce({ session: globalSession, messages: [] })
      .mockResolvedValueOnce({
        session: { ...globalSession, messageCount: 2 },
        messages: [
          { id: 1, sessionId: globalSession.id, turnId: "t-pt-stop", role: "user", content: "检索论文", citations: [], status: "completed", toolCalls: [], actions: [], createdAt: "2026-12-03T00:00:00Z" },
          { id: 2, sessionId: globalSession.id, turnId: "t-pt-stop", role: "assistant", content: "", citations: [], status: "streaming", toolCalls: [], actions: [], createdAt: "2026-12-03T00:00:00Z" }
        ]
      });

    render(
      <AiLiteratureSearchView
        onLibraryChanged={vi.fn().mockResolvedValue(undefined)}
        onOpenPaper={vi.fn().mockResolvedValue(undefined)}
        setMessage={vi.fn()}
      />
    );

    const input = await screen.findByPlaceholderText(/描述想找的研究方向/);
    await user.type(input, "检索论文{Enter}");

    await user.click(await screen.findByRole("button", { name: "停止生成" }));

    expect(await screen.findByText("已手动停止本次生成。")).toBeInTheDocument();
    expect(document.querySelector(".agent-streaming-status")).toBeNull();
    await waitFor(() => expect(mockAgentApi.cancelSessionTurn).toHaveBeenCalledWith(globalSession.id));
  });
});
