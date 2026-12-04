// Web 黄金路径 smoke：在 jsdom 中真实渲染 App，mock 掉后端 API 与 EmbedPDF WASM 引擎，
// 走通 文献库 -> 打开论文 -> 发现 -> 研究 -> 设置 的主要工作台入口。
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, beforeEach } from "vitest";
const holder = vi.hoisted(() => ({ apiMock: null as ReturnType<typeof import("./test/smoke-fixtures")["makeApiMock"]> | null }));

vi.mock("./api", async () => {
  const { makeApiMock } = await import("./test/smoke-fixtures");
  holder.apiMock = makeApiMock();
  return { api: holder.apiMock, API_BASE: "http://127.0.0.1:8765" };
});

// EmbedPDF 依赖 PDFium WASM 与 Web Worker，在 jsdom 中替换为轻量占位组件。
vi.mock("./components/pdf/EmbedPdfReader", () => {
  const DEFAULT_BRIDGE_STATE = {
    ready: false,
    loadingSlow: false,
    currentPage: 1,
    totalPages: null,
    zoomLevel: 1,
    viewMode: "auto" as const,
    activeTool: "pointer" as const,
    outlineItems: [],
    outlineLoading: false,
    searchMatches: [],
    searchStatus: "idle",
    activeSearchHitIndex: -1,
    canJumpBack: false,
    jumpBackPage: null
  };
  const NOOP_ACTIONS = {
    goToPage: () => {},
    previousPage: () => {},
    nextPage: () => {},
    zoomIn: () => {},
    zoomOut: () => {},
    applyZoomOption: () => {},
    setActiveTool: () => {},
    jumpBack: () => {},
    searchNext: () => {},
    searchPrevious: () => {},
    goToSearchHit: () => {},
    activateOutlineItem: () => {},
    clearSelection: () => {},
    recordJumpPoint: () => {}
  };
  return {
    DEFAULT_BRIDGE_STATE,
    NOOP_ACTIONS,
    EmbedPdfSessionProvider: ({ children }: { children?: React.ReactNode }) => (
      <div data-testid="embedpdf-session">{children}</div>
    ),
    EmbedPdfBridgeSync: () => null,
    EmbedPdfThumbnailList: ({ pageCount }: { pageCount: number }) => (
      <div data-testid="embedpdf-thumbnails">{pageCount}</div>
    ),
    EmbedPdfStage: ({ fileUrl }: { fileUrl: string | null }) => (
      <div className="pdf-stage epdf-stage-host" data-tour-id="reader-pdf" data-testid="embedpdf-stage">
        {fileUrl ? "pdf-ready" : "pdf-empty"}
      </div>
    )
  };
});

import App from "./App";

const apiMock = new Proxy({} as NonNullable<typeof holder.apiMock>, {
  get: (_target, prop) => holder.apiMock?.[prop as keyof NonNullable<typeof holder.apiMock>]
});

beforeEach(() => {
  // 跳过新手引导，直接进入工作台。
  window.localStorage.setItem(
    "paper-agent.onboarding.v1.status",
    JSON.stringify({ version: 1, state: "completed", mode: "brief", completedAt: "2026-07-07T00:00:00Z" })
  );
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
  // jsdom 未实现 scrollTo；PaperWorkspace 挂载时会调用。
  window.HTMLElement.prototype.scrollTo = vi.fn() as unknown as typeof window.HTMLElement.prototype.scrollTo;
  apiMock.getSettings.mockResolvedValue({ provider: "openai_compatible", model: "gpt-4.1-mini", workspaceMode: "knowledge" });
});

describe("App web smoke", () => {
  it("loads the library home with demo data", async () => {
    render(<App />);
    expect(await screen.findByText("Agentic RAG for Literature Review")).toBeInTheDocument();
    expect(apiMock.listPapers).toHaveBeenCalled();
    expect(apiMock.getLibraryHealth).toHaveBeenCalled();
  });

  it("opens a paper into its own workspace tab", async () => {
    const user = userEvent.setup();
    render(<App />);
    const card = await screen.findByRole("button", { name: /Agentic RAG for Literature Review/ });
    await user.click(card);
    await waitFor(() => expect(apiMock.getPaper).toHaveBeenCalledWith(1));
    // 打开后应出现论文工作区标签
    const tabs = await screen.findAllByText("Agentic RAG for Literature Review");
    expect(tabs.length).toBeGreaterThan(1);
  });

  it("navigates across discovery, AI assistant and settings without explicit knowledge base tab", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review");

    // 显式的「研究 / 知识库 / 加主题」界面已移除，保持低门槛纯净入口
    expect(screen.queryByRole("button", { name: "研究" })).not.toBeInTheDocument();
    expect(screen.queryByText("知识库深搜")).not.toBeInTheDocument();
    expect(screen.queryByText("查看知识块")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "加主题" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "发现" }));
    expect(await screen.findByText("外部文献发现")).toBeInTheDocument();

    const sidebar = document.querySelector<HTMLElement>(".left-sidebar")!;
    await user.click(within(sidebar).getByRole("button", { name: "AI 助手" }));
    expect(await screen.findByTestId("agent-drawer")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "设置" }));
    expect(await screen.findByText("基础设置")).toBeInTheDocument();
  });

  it("keeps settings category jumps inside the settings content scroller", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review");

    await user.click(screen.getByRole("button", { name: "设置" }));
    const settingsContent = document.querySelector<HTMLElement>(".settings-content");
    expect(settingsContent).not.toBeNull();
    const contentScrollTo = vi.fn();
    settingsContent!.scrollTo = contentScrollTo;
    const scrollIntoView = vi.mocked(window.HTMLElement.prototype.scrollIntoView);
    scrollIntoView.mockClear();

    await user.click(screen.getByRole("button", { name: /AI 服务/ }));

    expect(contentScrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: "smooth" }));
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it("applies footer saves without closing and only closes after saving from the exit reminder", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review");

    await user.click(screen.getByRole("button", { name: "设置" }));
    await user.selectOptions(await screen.findByLabelText("界面字号"), "medium");
    await user.click(screen.getByRole("button", { name: "保存设置" }));

    await waitFor(() => expect(apiMock.saveSettings).toHaveBeenCalled());
    expect(screen.getByRole("heading", { name: "设置" })).toBeInTheDocument();
    expect(screen.getByText("当前已保存")).toBeInTheDocument();
    expect(document.documentElement.dataset.uiFontScale).toBe("medium");

    await user.selectOptions(screen.getByLabelText("色彩风格"), "graphite");
    await user.click(screen.getByRole("button", { name: "关闭" }));
    const reminder = await screen.findByRole("alertdialog");
    expect(within(reminder).getByRole("heading", { name: "保存更改后退出？" })).toBeInTheDocument();
    await user.click(within(reminder).getByRole("button", { name: "保存设置" }));

    await waitFor(() => expect(screen.queryByRole("heading", { name: "设置" })).not.toBeInTheDocument());
    expect(apiMock.saveSettings).toHaveBeenCalledTimes(2);
  });

  it("filters the library list via search", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review");

    const searchInput = screen.getByPlaceholderText("搜索标题、作者、摘要");
    await user.type(searchInput, "RAG{Enter}");
    await waitFor(() =>
      expect(apiMock.listPapers).toHaveBeenCalledWith(expect.objectContaining({ query: "RAG" }))
    );
  });

  it("keeps knowledge requests and controls out of reading mode", async () => {
    apiMock.getSettings.mockResolvedValue({ provider: "openai_compatible", workspaceMode: "reading" });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText("Agentic RAG for Literature Review")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "研究" })).not.toBeInTheDocument();
    expect(screen.queryByText("知识库深搜")).not.toBeInTheDocument();
    expect(apiMock.getKnowledgeChunkStatus).not.toHaveBeenCalled();
    expect(apiMock.getKnowledgeEmbeddingStatus).not.toHaveBeenCalled();
    expect(apiMock.listResearchTopics).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Agentic RAG for Literature Review/ }));
    await waitFor(() => expect(apiMock.getPaper).toHaveBeenCalledWith(1));
    expect(apiMock.getPaperKnowledgeStatus).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "设置" }));
    expect(await screen.findByText("工作模式")).toBeInTheDocument();
    expect(screen.queryByText("Embedding / 语义索引设置")).not.toBeInTheDocument();
  });

  it("asks a fresh installation to choose a mode before onboarding", async () => {
    window.localStorage.removeItem("paper-agent.onboarding.v1.status");
    apiMock.getSettings.mockResolvedValue({ provider: "openai_compatible", workspaceMode: null });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByRole("heading", { name: "选择你的工作模式" })).toBeInTheDocument();
    expect(apiMock.listPapers).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /基础阅读/ }));
    await waitFor(() => expect(apiMock.saveWorkspaceMode).toHaveBeenCalledWith("reading"));
    expect(await screen.findByRole("heading", { name: "艾瑞德新手指引" })).toBeInTheDocument();
  });

  it("stays dismissed after skipping the onboarding intro", async () => {
    window.localStorage.removeItem("paper-agent.onboarding.v1.status");
    apiMock.getSettings.mockResolvedValue({ provider: "openai_compatible", workspaceMode: null });
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: /基础阅读/ }));
    expect(await screen.findByRole("heading", { name: "艾瑞德新手指引" })).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /跳过指引/ }));

    expect(await screen.findByText("Agentic RAG for Literature Review")).toBeInTheDocument();
    await waitFor(() => expect(apiMock.listPapers).toHaveBeenCalled());
    // The auto-open effect must not bounce the intro screen back after skipping.
    expect(screen.queryByRole("heading", { name: "艾瑞德新手指引" })).not.toBeInTheDocument();
    expect(window.localStorage.getItem("paper-agent.onboarding.v1.status")).toContain("skipped");
  });

  it("stays dismissed after finishing the brief onboarding tour", async () => {
    window.localStorage.removeItem("paper-agent.onboarding.v1.status");
    apiMock.getSettings.mockResolvedValue({ provider: "openai_compatible", workspaceMode: null });
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: /基础阅读/ }));
    await user.click(await screen.findByRole("button", { name: /简短版/ }));

    for (let i = 0; i < 24; i += 1) {
      if (screen.queryByRole("button", { name: "完成" })) {
        await user.click(screen.getByRole("button", { name: "完成" }));
        break;
      }
      if (!screen.queryByRole("button", { name: "下一步" })) {
        break;
      }
      await user.click(screen.getByRole("button", { name: "下一步" }));
    }

    expect(await screen.findByText("Agentic RAG for Literature Review")).toBeInTheDocument();
    expect(window.localStorage.getItem("paper-agent.onboarding.v1.status")).toContain("completed");
    expect(screen.queryByRole("heading", { name: "艾瑞德新手指引" })).not.toBeInTheDocument();
  });

  it("switches workspace mode in settings without exposing manual knowledge base tabs", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review");
    expect(screen.queryByRole("button", { name: "研究" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "设置" }));
    expect(await screen.findByText("Embedding / 语义索引设置")).toBeInTheDocument();
    await user.click(await screen.findByRole("radio", { name: /基础阅读/ }));
    await user.click(screen.getByRole("button", { name: "保存设置" }));

    await waitFor(() => expect(apiMock.saveSettings).toHaveBeenCalled());
    expect(screen.queryByText("Embedding / 语义索引设置")).not.toBeInTheDocument();
  });

  it("renders decluttered paper details pane and provider hub without legacy report UI", async () => {
    const user = userEvent.setup();
    render(<App />);
    const card = await screen.findByRole("button", { name: /Agentic RAG for Literature Review/ });
    await user.click(card);
    await waitFor(() => expect(apiMock.getPaper).toHaveBeenCalledWith(1));

    // Decluttered right pane: only 文献信息 + 批注与笔记, no 预读与报告 / 论文问答
    expect(await screen.findByRole("button", { name: "文献信息" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /批注与笔记/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /预读与报告/ })).not.toBeInTheDocument();
    expect(screen.queryByText("针对本论文提问")).not.toBeInTheDocument();

    // Settings dialog: shows multi-provider hub, no legacy report templates section
    await user.click(screen.getByRole("button", { name: "设置" }));
    expect(await screen.findByTestId("provider-hub-panel")).toBeInTheDocument();
    expect(screen.queryByText("高级模板")).not.toBeInTheDocument();
  });
});
