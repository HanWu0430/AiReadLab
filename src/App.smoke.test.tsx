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
vi.mock("./components/pdf/EmbedPdfReader", async () => {
  const { PdfStatusPlaceholder } = await import("./components/pdf/PdfPlaceholders");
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
    EmbedPdfStage: ({
      fileUrl,
      fileName,
      isRemote,
      remoteDownloading,
      working,
      onDownloadRemote
    }: {
      fileUrl: string | null;
      fileName?: string;
      isRemote?: boolean;
      remoteDownloading?: boolean;
      working?: boolean;
      onDownloadRemote?: () => void;
    }) => {
      if (isRemote) {
        return (
          <div className="pdf-stage epdf-stage-host" data-tour-id="reader-pdf" data-testid="embedpdf-stage">
            <PdfStatusPlaceholder
              status="remote"
              fileName={fileName}
              onDownloadRemote={onDownloadRemote}
              downloadDisabled={Boolean(remoteDownloading || working)}
            />
          </div>
        );
      }
      return (
        <div className="pdf-stage epdf-stage-host" data-tour-id="reader-pdf" data-testid="embedpdf-stage">
          {fileUrl ? "pdf-ready" : "pdf-empty"}
        </div>
      );
    }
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
    expect(await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" })).toBeInTheDocument();
    expect(apiMock.listPapers).toHaveBeenCalled();
    expect(apiMock.getLibraryHealth).toHaveBeenCalled();
  });

  it("opens a paper into its own workspace tab", async () => {
    const user = userEvent.setup();
    render(<App />);
    // 默认单击选中文献后先在右侧 Zotero 详情栏预览，双击或点「打开阅读」进入阅读器
    const rowTitle = await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });
    await user.click(rowTitle);
    expect(apiMock.getPaper).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "打开阅读" }));
    await waitFor(() => expect(apiMock.getPaper).toHaveBeenCalledWith(1));
    // 打开后应出现论文工作区标签，且全程不渲染旧版外层左侧边栏，导航收拢在顶部栏
    const tabsNav = document.querySelector<HTMLElement>('[data-tour-id="workspace-tabs"]')!;
    expect(await within(tabsNav).findByText("Agentic RAG for Literature Review")).toBeInTheDocument();
    expect(document.querySelector(".left-sidebar")).toBeNull();
    expect(document.querySelector(".app-layout--reading")).not.toBeNull();
  });

  it("supports Logically reader navigation popover, color dot annotation filter, and left-docked Ask AI", async () => {
    const user = userEvent.setup();
    render(<App />);
    const row = (await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" })).closest("tr")!;
    await user.dblClick(row);
    await waitFor(() => expect(apiMock.getPaper).toHaveBeenCalledWith(1));

    // 默认极简两栏：没有常驻旧 .pdf-nav-pane，目录/缩略图/页码/书签收拢到工具栏弹出层
    expect(document.querySelector(".pdf-nav-pane")).toBeNull();
    await user.click(screen.getByRole("button", { name: "目录" }));
    expect(await screen.findByRole("dialog", { name: "PDF 导航面板" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "缩略图" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "书签" })).toBeInTheDocument();

    // 右侧批注支持颜色圆点筛选、关键词搜索与底部快速笔记保存
    expect(screen.getByText("material sufficiency gate")).toBeInTheDocument();
    const mismatchColorBtn = screen.getByRole("group", { name: "按颜色筛选批注" }).querySelectorAll("button")[0]!;
    await user.click(mismatchColorBtn);
    expect(screen.getByText("没有匹配的批注")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "清除" }));
    expect(screen.getByText("material sufficiency gate")).toBeInTheDocument();

    const quickNoteInput = screen.getByPlaceholderText(/记一条快速笔记/);
    await user.type(quickNoteInput, "重点关注门控消融实验");
    await user.click(screen.getByRole("button", { name: "保存快速笔记" }));
    await waitFor(() =>
      expect(apiMock.saveAnnotation).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          text: "重点关注门控消融实验",
          pageNumber: 1
        })
      )
    );

    // 点击底部 Ask AI 胶囊可从左侧展开停靠式 AI 助手面板
    await user.click(screen.getByRole("button", { name: /Ask AI/ }));
    const drawer = await screen.findByTestId("agent-drawer");
    expect(drawer.className).toContain("dock-left");

    // 切到文献信息 Tab 时隐藏仅属于笔记栏的底部快速笔记框，让表单舒展
    await user.click(screen.getByRole("button", { name: "文献信息" }));
    expect(screen.queryByRole("button", { name: "保存快速笔记" })).not.toBeInTheDocument();

    // 顶部栏返回文献库按钮可退出阅读模式，保持无外层左侧边栏的统一顶部导航
    await user.click(screen.getByRole("button", { name: "文献库" }));
    expect(document.querySelector(".left-sidebar")).toBeNull();
    expect(document.querySelector(".app-layout--library")).not.toBeNull();
  });

  it("navigates across discovery, AI assistant and settings without explicit knowledge base tab", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });

    // 显式的「研究 / 知识库 / 加主题」界面与独立左侧边栏、右下角悬浮球均已移除，入口统一在顶部栏
    expect(document.querySelector(".left-sidebar")).toBeNull();
    expect(screen.queryByTestId("agent-floating-launcher")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "研究" })).not.toBeInTheDocument();
    expect(screen.queryByText("知识库深搜")).not.toBeInTheDocument();
    expect(screen.queryByText("查看知识块")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "加主题" })).not.toBeInTheDocument();

    const topChrome = document.querySelector<HTMLElement>(".app-chrome-bar")!;
    await user.click(within(topChrome).getByRole("button", { name: "发现" }));
    expect(await screen.findByText("外部文献发现")).toBeInTheDocument();
    expect(document.querySelector(".discovery-toolbar")).not.toBeNull();

    await user.click(within(topChrome).getByRole("button", { name: "AI 助手" }));
    expect(await screen.findByTestId("agent-drawer")).toBeInTheDocument();

    await user.click(within(topChrome).getByRole("button", { name: "设置" }));
    expect(await screen.findByText("基础设置")).toBeInTheDocument();
    expect(document.querySelectorAll(".settings-card").length).toBeGreaterThanOrEqual(3);
  });

  it("keeps settings category jumps inside the settings content scroller", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });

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
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });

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

  it("supports Zotero-style tree categorization, view toggle, batch tagging, and right inspector edits", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });

    // 左侧分类树按集合、标签、阅读进度分门别类筛选
    const treePane = screen.getByRole("complementary", { name: "文献分类目录" });
    await user.click(within(treePane).getByRole("button", { name: /Demo/ }));
    await waitFor(() =>
      expect(apiMock.listPapers).toHaveBeenCalledWith(expect.objectContaining({ collection: "Demo" }))
    );

    await user.click(within(treePane).getByRole("button", { name: /RAG/ }));
    await waitFor(() =>
      expect(apiMock.listPapers).toHaveBeenCalledWith(expect.objectContaining({ tag: "RAG" }))
    );

    // 支持表格/列表视图切换
    await user.click(screen.getByRole("button", { name: "列表" }));
    expect(document.querySelector(".lz-list-wrap")).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "表格" }));
    expect(document.querySelector(".lz-table-wrap")).not.toBeNull();

    // 勾选复选框出现批量操作条，可批量加入集合
    const checkbox = screen.getByRole("checkbox", { name: /选择 Agentic RAG for Literature Review/ });
    await user.click(checkbox);
    expect(await screen.findByText("已选 1 篇")).toBeInTheDocument();
    await user.type(screen.getByLabelText("批量添加到集合"), "Benchmark");
    await user.click(screen.getByRole("button", { name: "加入集合" }));
    await waitFor(() =>
      expect(apiMock.batchUpdatePapers).toHaveBeenCalledWith(
        expect.objectContaining({ paperIds: [1], addCollections: ["Benchmark"] })
      )
    );

    // 右侧详情面板支持快捷修改阅读状态与加入集合
    const inspector = screen.getByRole("complementary", { name: "文献速览与分类面板" });
    await user.selectOptions(within(inspector).getByLabelText("修改当前文献阅读状态"), "read");
    await waitFor(() =>
      expect(apiMock.updatePaper).toHaveBeenCalledWith(1, { readStatus: "read" })
    );

    // 指针点击后关闭键盘焦点蓝框模式，按下 Tab 时才开启键盘焦点环
    expect(document.documentElement.dataset.focusSource).toBe("pointer");
    await user.tab();
    expect(document.documentElement.dataset.focusSource).toBe("keyboard");
  });

  it("filters the library list via search", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });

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

    expect(await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "研究" })).not.toBeInTheDocument();
    expect(screen.queryByText("知识库深搜")).not.toBeInTheDocument();
    expect(apiMock.getKnowledgeChunkStatus).not.toHaveBeenCalled();
    expect(apiMock.getKnowledgeEmbeddingStatus).not.toHaveBeenCalled();
    expect(apiMock.listResearchTopics).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "打开阅读" }));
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

    expect(await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" })).toBeInTheDocument();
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

    expect(await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" })).toBeInTheDocument();
    expect(window.localStorage.getItem("paper-agent.onboarding.v1.status")).toContain("completed");
    expect(screen.queryByRole("heading", { name: "艾瑞德新手指引" })).not.toBeInTheDocument();
  });

  it("switches workspace mode in settings without exposing manual knowledge base tabs", async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });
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
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });
    await user.click(screen.getByRole("button", { name: "打开阅读" }));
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

  it("supports separated subscription tracking and quick search workflows in DiscoveryWorkspace", async () => {
    const promptSpy = vi.spyOn(window, "prompt").mockReturnValue(null);
    const createdProfile = {
      id: 2,
      name: "composed image retrieve",
      query: "composed image retrieve",
      source: "arxiv",
      arxivCategory: null,
      yearFrom: null,
      yearTo: null,
      onlyOpenAccess: false,
      onlyWithPdf: false,
      sort: "submitted-desc",
      lastRefreshedAt: "2026-07-07T01:00:00Z",
      createdAt: "2026-07-07T00:00:00Z",
      updatedAt: "2026-07-07T01:00:00Z",
      counts: { total: 1, new: 1, saved: 0, ignored: 0, imported: 0 }
    };
    const refreshedCandidate = {
      id: 501,
      profileId: 2,
      candidateKey: "arxiv:2606.10001v1",
      source: "arxiv",
      title: "Composed Image Retrieval Benchmark",
      authors: [{ name: "Ada Lovelace", role: "author" }],
      year: "2026",
      status: "new" as const,
      note: "",
      firstSeenAt: "2026-07-07T01:00:00Z",
      lastSeenAt: "2026-07-07T01:00:00Z",
      createdAt: "2026-07-07T01:00:00Z",
      recordUpdatedAt: "2026-07-07T01:00:00Z"
    };

    const user = userEvent.setup();
    render(<App />);
    await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" });

    await user.click(screen.getByRole("button", { name: "发现" }));
    expect(await screen.findByText("外部文献发现")).toBeInTheDocument();

    // 1. 默认进入「方向订阅追更」，直观展示订阅卡片与追踪条件摘要
    expect(await screen.findByRole("option", { name: /Demo arXiv cs.CL/ })).toBeInTheDocument();
    expect(screen.getByText("关键词：agentic rag")).toBeInTheDocument();

    // 2. 点击「新建订阅方向」，只填检索关键词即可一键「创建并拉取最新论文」
    await user.click(screen.getByRole("button", { name: /新建订阅方向/ }));
    const kwInput = screen.getByLabelText("检索关键词");
    await user.type(kwInput, "composed image retrieve");

    apiMock.createDiscoveryProfile.mockResolvedValueOnce(createdProfile);
    apiMock.refreshDiscoveryProfile.mockResolvedValueOnce({
      profileId: 2,
      profile: createdProfile,
      total: 1,
      newCount: 1,
      seenCount: 0,
      updatedCount: 0,
      candidates: [refreshedCandidate],
      errors: [],
      refreshedAt: "2026-07-07T01:00:00Z"
    });
    apiMock.listDiscoveryProfiles.mockResolvedValue([createdProfile]);
    apiMock.listDiscoveryCandidates.mockResolvedValue([refreshedCandidate]);

    await user.click(screen.getByRole("button", { name: "创建并拉取最新论文" }));

    await waitFor(() =>
      expect(apiMock.createDiscoveryProfile).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "composed image retrieve",
          query: "composed image retrieve"
        })
      )
    );
    await waitFor(() => expect(apiMock.refreshDiscoveryProfile).toHaveBeenCalledWith(2));
    expect(await screen.findByText("Composed Image Retrieval Benchmark")).toBeInTheDocument();

    // 3. 点击「编辑条件」修正拼写时，自动勾选「保存时清理旧的未收藏/未导入候选」并一键重新拉取
    await user.click(screen.getByRole("button", { name: "编辑条件" }));
    const editKwInput = screen.getByLabelText("检索关键词") as HTMLInputElement;
    expect(editKwInput.value).toBe("composed image retrieve");
    await user.clear(editKwInput);
    await user.type(editKwInput, "composed image retrieval");

    const clearOldToggle = screen.getByLabelText("保存时清理旧的未收藏/未导入候选") as HTMLInputElement;
    expect(clearOldToggle.checked).toBe(true);

    const correctedProfile = {
      ...createdProfile,
      name: "CIR",
      query: "composed image retrieval"
    };
    await user.clear(screen.getByLabelText("方向名称（选填）"));
    await user.type(screen.getByLabelText("方向名称（选填）"), "CIR");
    apiMock.updateDiscoveryProfile.mockResolvedValueOnce(correctedProfile);
    apiMock.refreshDiscoveryProfile.mockResolvedValueOnce({
      profileId: 2,
      profile: correctedProfile,
      total: 1,
      newCount: 1,
      seenCount: 0,
      updatedCount: 0,
      candidates: [refreshedCandidate],
      errors: [],
      refreshedAt: "2026-07-07T01:05:00Z"
    });
    apiMock.listDiscoveryProfiles.mockResolvedValue([correctedProfile]);

    await user.click(screen.getByRole("button", { name: "保存并重新拉取" }));
    await waitFor(() =>
      expect(apiMock.updateDiscoveryProfile).toHaveBeenCalledWith(
        2,
        expect.objectContaining({
          name: "CIR",
          query: "composed image retrieval",
          clearUnkept: true
        })
      )
    );

    // 4. 候选池「备注」使用应用内输入对话框，不触发 window.prompt
    await user.click(screen.getByRole("button", { name: "备注" }));
    const noteDialog = await screen.findByRole("dialog", { name: "编辑候选备注" });
    await user.type(within(noteDialog).getByRole("textbox", { name: "编辑候选备注" }), "核心 baseline");
    await user.click(within(noteDialog).getByRole("button", { name: "保存备注" }));
    await waitFor(() =>
      expect(apiMock.updateDiscoveryCandidate).toHaveBeenCalledWith(501, { note: "核心 baseline" })
    );

    // 5. 切到「快速临时检索」独立搜索，不会污染已有订阅，且可一键把检索结果转为新订阅
    await user.click(screen.getByRole("tab", { name: /快速临时检索/ }));
    const quickInput = screen.getByPlaceholderText("输入研究方向、关键词或论文标题");
    const quickHit = {
      source: "arxiv",
      externalId: "2607.00001v1",
      title: "Zero-Shot CIR with Multimodal LLM",
      authors: [{ name: "Grace Hopper", role: "author" }],
      year: "2026",
      isOpenAccess: true,
      pdfUrl: "https://arxiv.org/pdf/2607.00001v1"
    };
    apiMock.searchDiscovery.mockResolvedValueOnce({
      query: "zero-shot cir",
      source: "arxiv",
      total: 1,
      results: [quickHit],
      errors: []
    });
    await user.type(quickInput, "zero-shot cir");
    await user.click(screen.getByRole("button", { name: "检索候选" }));
    expect(await screen.findByText("Zero-Shot CIR with Multimodal LLM")).toBeInTheDocument();

    const subscribedFromQuick = {
      ...correctedProfile,
      id: 3,
      name: "ZS-CIR",
      query: "zero-shot cir"
    };
    apiMock.createDiscoveryProfile.mockResolvedValueOnce(subscribedFromQuick);
    apiMock.listDiscoveryProfiles.mockResolvedValue([correctedProfile, subscribedFromQuick]);

    await user.click(screen.getByRole("button", { name: "订阅此检索条件" }));
    const subDialog = await screen.findByRole("dialog", { name: "订阅为长期研究方向" });
    const subInput = within(subDialog).getByRole("textbox", { name: "订阅为长期研究方向" });
    await user.clear(subInput);
    await user.type(subInput, "ZS-CIR");
    await user.click(within(subDialog).getByRole("button", { name: "创建订阅" }));

    await waitFor(() =>
      expect(apiMock.createDiscoveryProfile).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "ZS-CIR",
          query: "zero-shot cir",
          seedCandidates: [quickHit]
        })
      )
    );
    expect(promptSpy).not.toHaveBeenCalled();
    promptSpy.mockRestore();
  });

  it("keeps Mendeley PDF downloads running across paper tab switches", async () => {
    const user = userEvent.setup();
    const { demoPaper } = await import("./test/smoke-fixtures");
    const remotePaper = {
      ...demoPaper,
      id: 2,
      title: "CIRR Remote Mendeley Paper",
      file_count: 1,
      available_file_count: 0,
      remote_file_count: 1,
      files: [
        {
          id: 20,
          paper_id: 2,
          path: "mendeley-api://files/file-20",
          original_name: "CIRR.pdf",
          mime_type: "application/pdf",
          source: "mendeley-api",
          parse_status: "remote",
          page_count: undefined,
          parsed_text: ""
        }
      ],
      annotations: []
    };
    const downloadedPaper = {
      ...remotePaper,
      available_file_count: 1,
      remote_file_count: 0,
      files: [
        remotePaper.files[0],
        {
          id: 21,
          paper_id: 2,
          path: "/tmp/mendeley-file-20-CIRR.pdf",
          original_name: "CIRR.pdf",
          mime_type: "application/pdf",
          source: "mendeley-api-download",
          parse_status: "pending",
          page_count: undefined,
          parsed_text: ""
        }
      ]
    };

    let downloaded = false;
    let resolveDownload!: (value: { paper: typeof downloadedPaper; downloadedFile: { id: number; sourceFileId: number; originalName: string; status: "downloaded"; pageCount: number }; knowledge: null }) => void;
    const downloadPromise = new Promise<{ paper: typeof downloadedPaper; downloadedFile: { id: number; sourceFileId: number; originalName: string; status: "downloaded"; pageCount: number }; knowledge: null }>((resolve) => {
      resolveDownload = resolve;
    });

    apiMock.listPapers.mockResolvedValue([demoPaper, remotePaper]);
    apiMock.getPaper.mockImplementation(async (paperId?: number) => {
      if (paperId === 2) {
        return downloaded ? downloadedPaper : remotePaper;
      }
      return demoPaper;
    });
    apiMock.downloadMendeleyFile.mockImplementation(async () => downloadPromise);

    render(<App />);
    const remoteRow = (await screen.findByText("CIRR Remote Mendeley Paper", { selector: ".lz-row-title" })).closest("tr")!;
    await user.dblClick(remoteRow);

    expect(await screen.findByText("PDF 在 Mendeley 云端")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "下载到本地" }));
    expect(apiMock.downloadMendeleyFile).toHaveBeenCalledWith(2, 20);
    expect(await screen.findByRole("button", { name: "下载中" })).toBeDisabled();

    // Switch back to Library, open Paper 1, and switch back to Paper 2 while Paper 2 is still downloading
    await user.click(screen.getByRole("button", { name: "文献库" }));
    const demoRow = (await screen.findByText("Agentic RAG for Literature Review", { selector: ".lz-row-title" })).closest("tr")!;
    await user.dblClick(demoRow);
    expect(await screen.findByTestId("embedpdf-stage")).toHaveTextContent("pdf-ready");

    const tabsNav = document.querySelector<HTMLElement>('[data-tour-id="workspace-tabs"]')!;
    await user.click(within(tabsNav).getByRole("button", { name: /CIRR Remote Mendeley Paper/ }));
    expect(await screen.findByText("PDF 在 Mendeley 云端")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "下载中" })).toBeDisabled();
    expect(apiMock.downloadMendeleyFile).toHaveBeenCalledTimes(1);

    // Switch back to Paper 1, complete Paper 2 download in background, verify Paper 1 isn't hijacked, then return to Paper 2
    await user.click(within(tabsNav).getByRole("button", { name: /Agentic RAG for Literature Review/ }));
    downloaded = true;
    resolveDownload({
      paper: downloadedPaper,
      downloadedFile: { id: 21, sourceFileId: 20, originalName: "CIRR.pdf", status: "downloaded", pageCount: 5 },
      knowledge: null
    });

    await waitFor(() => expect(screen.getByText(/已下载/)).toBeInTheDocument());
    expect(screen.getByTestId("embedpdf-stage")).toHaveTextContent("pdf-ready");

    await user.click(within(tabsNav).getByRole("button", { name: /CIRR Remote Mendeley Paper/ }));
    await waitFor(() => expect(screen.queryByText("PDF 在 Mendeley 云端")).not.toBeInTheDocument());
    expect(screen.getByTestId("embedpdf-stage")).toHaveTextContent("pdf-ready");
  });
});
