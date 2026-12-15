import { useEffect, useMemo, useRef, useState } from "react";
import {
  Database,
  FileText,
  Loader2,
  Search,
  Settings as SettingsIcon,
  Sparkles,
  X
} from "lucide-react";
import { api } from "./api";
import appIcon from "../src-tauri/icons/icon.png";
import type {
  AgentActionProposal,
  AgentCitation,
  BatchMetadataEnrichmentResult,
  LibraryHealth,
  Paper,
  PaperFacets,
  PaperUpdate,
  RemoteFileDownloadResult,
  Settings,
  WorkspaceMode
} from "./types";
import type {
  OnboardingMode,
  OnboardingReaderPending,
  OnboardingRunMode,
  OnboardingStep,
  ReaderNavigationRequest,
  WorkspaceTab
} from "./ui-types";
import {
  DISCOVERY_TAB,
  LIBRARY_TAB,
  TOAST_AUTO_DISMISS_MS,
  emptySettings
} from "./constants";
import {
  applyUiPreferences,
  chooseInitialWorkspaceTab,
  discoveryDownloadedFileLabel,
  isMendeleyRemoteFile,
  metadataFieldLabel,
  onboardingStepIndexForId,
  onboardingStepsForMode,
  paperFileCount,
  paperTabId,
  readOnboardingReaderPending,
  readOnboardingStatus,
  readWorkspaceSessionState,
  readerNavigationMessage,
  readerNavigationType,
  restoreWorkspaceTabs,
  syncSummary,
  writeOnboardingReaderPending,
  writeOnboardingStatus,
  writeWorkspaceSessionState
} from "./lib/utils";
import { DiscoveryWorkspace } from "./components/DiscoveryWorkspace";
import { LibraryWorkspace, type LibraryFilterPatch } from "./components/LibraryWorkspace";
import { OnboardingTour } from "./components/OnboardingTour";
import { LinkImportDialog } from "./components/LinkImportDialog";
import { PaperWorkspace } from "./components/PaperWorkspace";
import { SettingsDialog } from "./components/SettingsDialog";
import { WorkspaceModeChooser } from "./components/WorkspaceModeChooser";
import { useConfirm, usePrompt } from "./components/ConfirmDialog";
import { AgentDrawer } from "./components/agent/AgentDrawer";
import type {
  ActiveWorkspaceScope,
  AgentAskRequest,
  AgentReportSyncEvent,
  LiveLibraryContext,
  LiveReaderContext
} from "./components/agent/WorkspaceAgentContext";

export default function App() {
  const confirmDialog = useConfirm();
  const promptDialog = usePrompt();
  const initialWorkspaceSession = useMemo(() => readWorkspaceSessionState(), []);
  const initialWorkspaceTabs = useMemo(() => restoreWorkspaceTabs(initialWorkspaceSession), [initialWorkspaceSession]);
  const initialReaderTourPending = useMemo(() => readOnboardingReaderPending(), []);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [selected, setSelected] = useState<Paper | null>(null);
  const [query, setQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [collectionFilter, setCollectionFilter] = useState("");
  const [yearFilter, setYearFilter] = useState("");
  const [fileFilter, setFileFilter] = useState<"all" | "available" | "remote" | "without" | "missing">("all");
  const [facets, setFacets] = useState<PaperFacets | null>(null);
  const [libraryHealth, setLibraryHealth] = useState<LibraryHealth | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode | null | undefined>(undefined);
  const [workspaceModeSaving, setWorkspaceModeSaving] = useState(false);
  const [linkImportOpen, setLinkImportOpen] = useState(false);
  const [batchMetadataResult, setBatchMetadataResult] = useState<BatchMetadataEnrichmentResult | null>(null);
  const [tabs, setTabs] = useState<WorkspaceTab[]>(initialWorkspaceTabs);
  const [activeTabId, setActiveTabId] = useState(() => chooseInitialWorkspaceTab(initialWorkspaceTabs, initialWorkspaceSession.activeTabId));
  const [readerNavigationRequest, setReaderNavigationRequest] = useState<ReaderNavigationRequest | null>(null);
  const [addLiteratureMenuOpen, setAddLiteratureMenuOpen] = useState(false);
  const [onboardingMode, setOnboardingMode] = useState<OnboardingMode>(null);
  const [onboardingStepIndex, setOnboardingStepIndex] = useState(0);
  const [readerTourPending, setReaderTourPending] = useState<OnboardingReaderPending | null>(initialReaderTourPending);
  const [agentOpen, setAgentOpen] = useState(false);
  const [agentDocked, setAgentDocked] = useState(() => localStorage.getItem("paper-agent.agentDocked") === "true");
  const [readerAiDockedLeft, setReaderAiDockedLeft] = useState(() => localStorage.getItem("paper-agent.readerAiDockedLeft") !== "false");
  const [agentWidth, setAgentWidth] = useState(() => {
    const raw = Number(localStorage.getItem("paper-agent.agentWidth"));
    return Number.isFinite(raw) && raw >= 320 && raw <= 720 ? raw : 420;
  });
  const [agentStreaming, setAgentStreaming] = useState(false);
  const [agentPendingActions, setAgentPendingActions] = useState(0);
  const [liveReaderContext, setLiveReaderContext] = useState<LiveReaderContext | null>(null);
  const [agentAskRequest, setAgentAskRequest] = useState<AgentAskRequest | null>(null);
  const [agentReportSyncEvent, setAgentReportSyncEvent] = useState<AgentReportSyncEvent | null>(null);
  const [pendingPapertableOpen, setPendingPapertableOpen] = useState<{
    id: number;
    sessionId: string;
    tableId: string;
  } | null>(null);
  const [downloadingMendeleyKeys, setDownloadingMendeleyKeys] = useState<string[]>([]);
  const mendeleyDownloadsInFlight = useRef<Map<string, Promise<RemoteFileDownloadResult>>>(new Map());
  const fileInput = useRef<HTMLInputElement>(null);
  const metadataInput = useRef<HTMLInputElement>(null);
  const activeTab = tabs.find((tab) => tab.id === activeTabId) ?? LIBRARY_TAB;
  const activeTabRef = useRef(activeTab);
  activeTabRef.current = activeTab;
  const isReadingView = activeTab.kind === "paper";
  const isLibraryView = activeTab.kind === "library";
  const knowledgeModeEnabled = workspaceMode === "knowledge";
  const activePaperTabId = activeTab.kind === "paper" ? activeTab.paperId : null;
  const onboardingSteps = useMemo(() => onboardingStepsForMode(onboardingMode, knowledgeModeEnabled), [knowledgeModeEnabled, onboardingMode]);
  const activeOnboardingStep = onboardingSteps[onboardingStepIndex] ?? null;
  const libraryCounts = libraryHealth?.counts;
  const counts = useMemo(
    () => ({
      total: papers.length,
      withFiles: papers.filter((paper) => (paper.file_count ?? paper.files?.length ?? 0) > 0).length,
      annotated: papers.filter((paper) => (paper.annotation_count ?? paper.annotations?.length ?? 0) > 0).length
    }),
    [papers]
  );
  const liveLibraryContext: LiveLibraryContext | null = useMemo(() => {
    if (!collectionFilter && !tagFilter && !query.trim()) {
      return null;
    }
    return {
      collectionFilter: collectionFilter || undefined,
      tagFilter: tagFilter || undefined,
      query: query.trim() || undefined
    };
  }, [collectionFilter, tagFilter, query]);

  function startOnboarding(mode: OnboardingRunMode, stepId?: string) {
    setSettingsOpen(false);
    setLinkImportOpen(false);
    setAddLiteratureMenuOpen(false);
    setReaderTourPending(null);
    writeOnboardingReaderPending(null);
    setOnboardingMode(mode);
    setOnboardingStepIndex(stepId ? onboardingStepIndexForId(mode, stepId, knowledgeModeEnabled) : 0);
  }

  function replayOnboarding() {
    setSettingsOpen(false);
    setOnboardingStepIndex(0);
    setOnboardingMode("intro");
  }

  function skipOnboarding() {
    writeOnboardingStatus({
      version: 1,
      state: "skipped",
      mode: onboardingMode === "brief" || onboardingMode === "detailed" ? onboardingMode : undefined,
      skippedAt: new Date().toISOString()
    });
    setReaderTourPending(null);
    writeOnboardingReaderPending(null);
    setOnboardingMode(null);
  }

  function finishOnboarding() {
    if (onboardingMode !== "brief" && onboardingMode !== "detailed") {
      setOnboardingMode(null);
      return;
    }
    writeOnboardingStatus({
      version: 1,
      state: "completed",
      mode: onboardingMode,
      completedAt: new Date().toISOString()
    });
    setReaderTourPending(null);
    writeOnboardingReaderPending(null);
    setOnboardingMode(null);
    setSettingsOpen(false);
  }

  function pauseReaderOnboarding(step: OnboardingStep) {
    if (onboardingMode !== "brief" && onboardingMode !== "detailed") {
      return;
    }
    const pending = {
      mode: onboardingMode,
      stepId: step.id,
      createdAt: new Date().toISOString()
    };
    setReaderTourPending(pending);
    writeOnboardingReaderPending(pending);
    setSettingsOpen(false);
    setOnboardingMode(null);
    setMessage("阅读器指引已暂存。导入并打开一篇论文后，会自动继续介绍阅读器功能。");
  }

  function nextOnboardingStep() {
    if (onboardingMode !== "brief" && onboardingMode !== "detailed") {
      return;
    }
    const current = onboardingSteps[onboardingStepIndex];
    if (current?.requiresPaper && onboardingMode === "detailed" && !tabs.some((tab) => tab.kind === "paper")) {
      pauseReaderOnboarding(current);
      return;
    }
    if (onboardingStepIndex >= onboardingSteps.length - 1) {
      finishOnboarding();
      return;
    }
    setOnboardingStepIndex((index) => Math.min(index + 1, onboardingSteps.length - 1));
  }

  function previousOnboardingStep() {
    setOnboardingStepIndex((index) => Math.max(0, index - 1));
  }

  async function refresh(
    nextId?: number,
    options: { query?: string; source?: string; readStatus?: string; tag?: string; collection?: string; year?: string; hasFile?: string } = {}
  ) {
    const filters = {
      query: options.query ?? query,
      source: options.source ?? sourceFilter,
      readStatus: options.readStatus ?? statusFilter,
      tag: options.tag ?? tagFilter,
      collection: options.collection ?? collectionFilter,
      year: options.year ?? yearFilter,
      hasFile: options.hasFile ?? (fileFilter === "all" ? "" : fileFilter)
    };
    const [list, nextFacets, nextHealth] = await Promise.all([
      api.listPapers(filters),
      api.getPaperFacets(),
      api.getLibraryHealth()
    ]);
    setPapers(list);
    setFacets(nextFacets);
    setLibraryHealth(nextHealth);
    const currentActiveTab = activeTabRef.current;
    const activePaperId = currentActiveTab.kind === "paper" ? currentActiveTab.paperId : undefined;
    const id = nextId ?? activePaperId;
    if (id) {
      try {
        const detail = await api.getPaper(id);
        if (activeTabRef.current.kind === "paper" && activeTabRef.current.paperId === id) {
          setSelected(detail);
        }
        setTabs((current) =>
          current.map((tab) => (tab.kind === "paper" && tab.paperId === id ? { ...tab, title: detail.title || "未命名论文" } : tab))
        );
      } catch (error) {
        if (activeTabRef.current.kind === "paper" && activeTabRef.current.paperId === id) {
          setSelected(null);
          setActiveTabId(LIBRARY_TAB.id);
          setMessage(error instanceof Error ? `阅读标签恢复失败：${error.message}` : "阅读标签恢复失败，已回到文献库。");
        }
        setTabs((current) => current.filter((tab) => !(tab.kind === "paper" && tab.paperId === id)));
      }
    } else {
      setSelected(null);
    }
  }

  useEffect(() => {
    api.getSettings()
      .then((value) => {
        const next = { ...emptySettings, ...value };
        applyUiPreferences(next);
        setWorkspaceMode(Object.prototype.hasOwnProperty.call(value, "workspaceMode") ? value.workspaceMode ?? null : "knowledge");
      })
      .catch((error) => {
        applyUiPreferences(emptySettings);
        setWorkspaceMode("knowledge");
        setMessage(error instanceof Error ? error.message : String(error));
      });
  }, []);

  useEffect(() => {
    if (workspaceMode === undefined || workspaceMode === null) {
      return;
    }
    refresh().catch((error) => setMessage(error.message));
  }, [workspaceMode]);

  useEffect(() => {
    if (workspaceMode && onboardingMode === null && !readerTourPending && !readOnboardingStatus()) {
      setOnboardingMode("intro");
    }
  }, [onboardingMode, readerTourPending, workspaceMode]);

  function applySettings(settings: Settings) {
    applyUiPreferences(settings);
    if (settings.workspaceMode === "reading" || settings.workspaceMode === "knowledge") {
      setWorkspaceMode(settings.workspaceMode);
    }
  }

  async function chooseWorkspaceMode(mode: WorkspaceMode) {
    setWorkspaceModeSaving(true);
    try {
      await api.saveWorkspaceMode(mode);
      setWorkspaceMode(mode);
      setOnboardingMode("intro");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorkspaceModeSaving(false);
    }
  }

  // Close add-literature dropdown when clicking outside its container
  useEffect(() => {
    if (!addLiteratureMenuOpen) return;
    function handleClickOutside(event: MouseEvent) {
      const target = event.target as HTMLElement;
      if (!target.closest(".add-literature-dropdown-container")) {
        setAddLiteratureMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [addLiteratureMenuOpen]);

  useEffect(() => {
    writeWorkspaceSessionState(tabs, activeTabId);
  }, [tabs, activeTabId]);

  useEffect(() => {
    if (onboardingMode !== "brief" && onboardingMode !== "detailed") {
      return;
    }
    const step = activeOnboardingStep;
    if (!step) {
      return;
    }
    if (step.requiresSettings) {
      if (!settingsOpen) {
        setSettingsOpen(true);
      }
      return;
    }
    if (settingsOpen) {
      setSettingsOpen(false);
    }
    if (step.requiresTab === "library" && activeTab.kind !== "library") {
      activateTab(LIBRARY_TAB);
      return;
    }
    if (step.requiresTab === "discovery" && activeTab.kind !== "discovery") {
      activateTab(DISCOVERY_TAB);
      return;
    }
    if (step.requiresTab === "paper") {
      const firstPaperTab = tabs.find((tab): tab is Extract<WorkspaceTab, { kind: "paper" }> => tab.kind === "paper");
      if (firstPaperTab && activeTab.id !== firstPaperTab.id) {
        activateTab(firstPaperTab);
        return;
      }
      if (!firstPaperTab && step.requiresPaper && onboardingMode === "detailed") {
        pauseReaderOnboarding(step);
      }
    }
  }, [
    onboardingMode,
    activeOnboardingStep?.id,
    activeTab.id,
    activeTab.kind,
    tabs,
    settingsOpen
  ]);

  useEffect(() => {
    if (!readerTourPending || onboardingMode) {
      return;
    }
    if (activeTab.kind !== "paper" || !selected || selected.id !== activePaperTabId) {
      return;
    }
    const pending = readerTourPending;
    setReaderTourPending(null);
    writeOnboardingReaderPending(null);
    setOnboardingMode(pending.mode);
    setOnboardingStepIndex(onboardingStepIndexForId(pending.mode, pending.stepId, knowledgeModeEnabled));
    setMessage("已继续阅读器新手指引。");
  }, [readerTourPending, onboardingMode, activeTab.kind, activeTab.id, activePaperTabId, selected?.id]);

  useEffect(() => {
    const hasMessage = message.trim().length > 0;
    const workingMessage = hasMessage && busy && message.trim().startsWith("正在");
    if (workingMessage || !hasMessage) {
      return;
    }
    const timeout = window.setTimeout(() => {
      setMessage("");
    }, TOAST_AUTO_DISMISS_MS);
    return () => window.clearTimeout(timeout);
  }, [message, busy]);

  async function run(label: string, action: () => Promise<void>) {
    setBusy(true);
    setMessage(label);
    try {
      await action();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function syncZotero() {
    await run("正在读取 Zotero 数据库", async () => {
      const settings = await api.getSettings();
      const zoteroPath = settings.zoteroPath || undefined;
      const detection = await api.detectZotero(zoteroPath);
      if (!detection.readable) {
        throw new Error(detection.message);
      }
      const result = await api.importZotero(zoteroPath);
      setMessage(syncSummary("Zotero 同步完成", result, { fileLabel: "PDF" }));
      await refresh();
      setActiveTabId(LIBRARY_TAB.id);
    });
  }

  async function importMendeleyLocalFromLibrary() {
    await run("正在读取 Mendeley 本地缓存", async () => {
      const settings = await api.getSettings();
      const mendeleyPath = settings.mendeleyPath || undefined;
      const detection = await api.detectMendeley(mendeleyPath);
      if (!detection.readable) {
        throw new Error(detection.message);
      }
      const result = await api.importMendeleyLocal(mendeleyPath);
      if (result.path && result.path !== settings.mendeleyPath) {
        await api.saveSettings({ ...settings, mendeleyPath: result.path });
      }
      setMessage(syncSummary("Mendeley 本地缓存导入完成", result, { fileLabel: "文件" }));
      await refresh();
      setActiveTabId(LIBRARY_TAB.id);
    });
  }

  async function syncMendeleyCloudFromLibrary() {
    await run("正在同步 Mendeley 官方库", async () => {
      const status = await api.getMendeleyOAuthStatus();
      if (!status.hasClientId || !status.hasClientSecret) {
        setSettingsOpen(true);
        throw new Error("需要先配置 Mendeley OAuth Client ID / Secret。设置页已打开，请按 Mendeley 官方库 OAuth 区块里的步骤完成配置。");
      }
      if (!status.connected) {
        setSettingsOpen(true);
        throw new Error("Mendeley 尚未完成 OAuth 授权。设置页已打开，请点击“OAuth 连接”，登录授权后再同步官方库。");
      }
      const result = await api.syncMendeleyApi(false);
      const summary = syncSummary("Mendeley 官方库同步完成", result, { fileLabel: "文件", includeCollections: true, includeDownloads: true });
      setMessage(result.warnings?.length ? `${summary}；提示：${result.warnings.slice(0, 2).join("；")}` : summary);
      setFileFilter("all");
      await refresh(undefined, { hasFile: "" });
      setActiveTabId(LIBRARY_TAB.id);
    });
  }

  async function startMendeleyFileDownload(paperId: number, fileId: number, fileName?: string): Promise<RemoteFileDownloadResult> {
    const key = `${paperId}:${fileId}`;
    const existingTask = mendeleyDownloadsInFlight.current.get(key);
    if (existingTask) {
      setMessage(`该 PDF 正在后台下载中：${fileName || "remote.pdf"}`);
      return existingTask;
    }
    setDownloadingMendeleyKeys((prev) => (prev.includes(key) ? prev : [...prev, key]));
    setMessage(`正在后台下载 Mendeley PDF：${fileName || "remote.pdf"}（切换其他论文不会中断）`);
    const task = (async () => {
      try {
        const result = await api.downloadMendeleyFile(paperId, fileId);
        const liveTab = activeTabRef.current;
        const stillViewingPaper = liveTab.kind === "paper" && liveTab.paperId === paperId;
        await refresh(stillViewingPaper ? paperId : undefined);
        const fileText = result.downloadedFile ? discoveryDownloadedFileLabel(result.downloadedFile) : "Mendeley PDF 已下载";
        setMessage(`${fileText}：${result.paper.title}`);
        return result;
      } catch (error) {
        const errorText = error instanceof Error ? error.message : String(error);
        setMessage(errorText);
        throw error;
      } finally {
        mendeleyDownloadsInFlight.current.delete(key);
        setDownloadingMendeleyKeys((prev) => prev.filter((item) => item !== key));
      }
    })();
    mendeleyDownloadsInFlight.current.set(key, task);
    return task;
  }

  async function downloadMendeleyPdfFromLibrary(paper: Paper) {
    try {
      const detail = await api.getPaper(paper.id);
      const remoteFile = detail.files?.find((file) => isMendeleyRemoteFile(file));
      if (!remoteFile) {
        setMessage("这篇文献当前没有待下载的 Mendeley 云端 PDF。");
        await refresh();
        return;
      }
      await startMendeleyFileDownload(detail.id, remoteFile.id, remoteFile.original_name ?? paper.title);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function uploadPdf(file: File) {
    await run("正在导入 PDF", async () => {
      const paper = await api.importPdf(file);
      await refresh(paper.id);
      await openPaper(paper.id, paper.title);
      setMessage("PDF 已导入");
    });
  }

  async function uploadMetadata(file: File) {
    await run("正在导入文献元数据", async () => {
      const ext = file.name.toLowerCase().split(".").pop();
      const format = ext === "ris" ? "ris" : ext === "json" ? "csl-json" : "bibtex";
      const content = await file.text();
      const result = await api.importMetadata(format, content);
      await refresh();
      setActiveTabId(LIBRARY_TAB.id);
      setMessage(`已导入 ${result.imported} 条文献元数据`);
    });
  }

  async function importLink(value: string) {
    await run("正在通过链接获取元数据", async () => {
      const result = await api.importLink(value.trim());
      await refresh(result.paper.id, { hasFile: fileFilter === "all" ? "" : fileFilter });
      await openPaper(result.paper.id, result.paper.title);
      const action = result.created ? "已新建文献" : "文献已存在，已补全空字段";
      setMessage(`${action}：${result.paper.title}`);
      setLinkImportOpen(false);
    });
  }

  async function enrichVisibleMetadataBatch(paperIds?: number[]) {
    const targetIds = paperIds?.length ? paperIds.slice(0, 50) : papers.slice(0, 20).map((paper) => paper.id);
    if (targetIds.length === 0) {
      setMessage("当前列表没有可补全的文献。");
      return;
    }
    confirmDialog.ask(
      {
        title: "批量补全文献元数据",
        detail: `将尝试补全${paperIds?.length ? `所选 ${targetIds.length} 篇` : `当前列表前 ${targetIds.length} 篇`}文献的空缺元数据，已有字段不会被覆盖。继续吗？`,
        confirmLabel: "开始补全"
      },
      () =>
        run("正在批量补全文献元数据", async () => {
          const result = await api.enrichMetadataBatch(targetIds, "auto", false, targetIds.length);
          setBatchMetadataResult(result);
          await refresh(undefined, { hasFile: fileFilter === "all" ? "" : fileFilter });
          const failedText = result.failed ? `，失败 ${result.failed} 篇` : "";
          setMessage(`批量补全完成：更新 ${result.updated} 篇，跳过 ${result.skipped} 篇${failedText}`);
        })
    );
  }

  function handleFilterChange(patch: LibraryFilterPatch) {
    if (patch.source !== undefined) setSourceFilter(patch.source);
    if (patch.readStatus !== undefined) setStatusFilter(patch.readStatus);
    if (patch.tag !== undefined) setTagFilter(patch.tag);
    if (patch.collection !== undefined) setCollectionFilter(patch.collection);
    if (patch.year !== undefined) setYearFilter(patch.year);
    if (patch.hasFile !== undefined) setFileFilter(patch.hasFile);
    void refresh(undefined, {
      source: patch.source,
      readStatus: patch.readStatus,
      tag: patch.tag,
      collection: patch.collection,
      year: patch.year,
      hasFile: patch.hasFile !== undefined ? (patch.hasFile === "all" ? "" : patch.hasFile) : undefined
    });
  }

  async function handleUpdatePaperFromLibrary(paperId: number, payload: PaperUpdate) {
    await run("正在保存文献信息", async () => {
      await api.updatePaper(paperId, payload);
      await refresh(selected?.id === paperId ? paperId : undefined);
      setMessage("文献信息与分类已更新");
    });
  }

  async function handleBatchUpdatePapers(payload: {
    paperIds: number[];
    readStatus?: string;
    addTags?: string[];
    addCollections?: string[];
  }) {
    await run("正在批量整理文献", async () => {
      const result = await api.batchUpdatePapers(payload);
      await refresh();
      setMessage(`已更新 ${result.updated} 篇文献`);
    });
  }

  async function handleEnrichSinglePaper(paperId: number) {
    await run("正在补全文献元数据", async () => {
      const result = await api.enrichMetadata(paperId, "auto", false);
      await refresh(selected?.id === paperId ? paperId : undefined);
      setMessage(
        result.appliedFields.length > 0
          ? `已补全字段：${result.appliedFields.map(metadataFieldLabel).join("、")}`
          : "未发现可安全写入的新字段"
      );
    });
  }

  async function applyFilters(nextQuery?: string) {
    const resolvedQuery = nextQuery ?? query;
    await refresh(undefined, {
      query: resolvedQuery,
      source: sourceFilter,
      readStatus: statusFilter,
      tag: tagFilter,
      collection: collectionFilter,
      year: yearFilter,
      hasFile: fileFilter === "all" ? "" : fileFilter
    });
  }

  async function clearFilters() {
    setQuery("");
    setSourceFilter("");
    setStatusFilter("");
    setTagFilter("");
    setCollectionFilter("");
    setYearFilter("");
    setFileFilter("all");
    await refresh(undefined, { query: "", source: "", readStatus: "", tag: "", collection: "", year: "", hasFile: "" });
  }

  async function openPaper(paperId: number, title?: string) {
    const detail = await api.getPaper(paperId);
    const tabId = paperTabId(paperId);
    setSelected(detail);
    setTabs((current) => {
      if (current.some((tab) => tab.id === tabId)) {
        return current.map((tab) => (tab.id === tabId ? { ...tab, title: detail.title || title || "未命名论文" } : tab));
      }
      return [...current, { kind: "paper", id: tabId, paperId, title: detail.title || title || "未命名论文" }];
    });
    setActiveTabId(tabId);
  }

  async function deletePaperFromLibrary(paper: Paper) {
    const title = paper.title || "未命名论文";
    confirmDialog.ask(
      {
        title: "确认删除文献",
        detail: `确认从本软件中删除“${title}”吗？\n\n这会删除本地库中的论文、批注、报告、知识块和主题关联，不会写回 Zotero/Mendeley。`,
        confirmLabel: "删除文献",
        danger: true
      },
      () =>
        run("正在删除文献", async () => {
          const result = await api.deletePaper(paper.id);
          const tabId = paperTabId(paper.id);
          setTabs((current) => current.filter((tab) => !(tab.kind === "paper" && tab.paperId === paper.id)));
          if (activeTabId === tabId) {
            setActiveTabId(LIBRARY_TAB.id);
            setSelected(null);
          } else if (selected?.id === paper.id) {
            setSelected(null);
          }
          setReaderNavigationRequest(null);
          setPapers((current) => current.filter((item) => item.id !== paper.id));
          await refresh(undefined);
          const fileText = result.fileRecords
            ? `；文件记录 ${result.fileRecords} 条，已清理本地受管 PDF ${result.removedFiles} 个${result.skippedFiles ? `，保留外部/不可删文件 ${result.skippedFiles} 个` : ""}`
            : "";
          setMessage(`已删除文献：${result.title || title}${fileText}`);
        })
    );
  }

  function activateTab(tab: WorkspaceTab) {
    setActiveTabId(tab.id);
    if (tab.kind === "library" || tab.kind === "discovery") {
      setSelected(null);
      return;
    }
    api.getPaper(tab.paperId).then(setSelected).catch((error) => setMessage(error.message));
  }

  function closePaperTab(tabId: string) {
    const tabIndex = tabs.findIndex((tab) => tab.id === tabId);
    const nextTabs = tabs.filter((tab) => tab.id !== tabId);
    setTabs(nextTabs.length ? nextTabs : [LIBRARY_TAB, DISCOVERY_TAB]);
    if (activeTabId !== tabId) {
      return;
    }
    const fallback = nextTabs[Math.max(0, tabIndex - 1)] ?? LIBRARY_TAB;
    setActiveTabId(fallback.id);
    if (fallback.kind === "paper") {
      api.getPaper(fallback.paperId).then(setSelected).catch((error) => setMessage(error.message));
    } else {
      setSelected(null);
    }
  }

  const activeWorkspaceScope: ActiveWorkspaceScope = useMemo(() => {
    const currentTab = tabs.find((tab) => tab.id === activeTabId) ?? LIBRARY_TAB;
    if (currentTab.kind === "paper") {
      return {
        scopeType: "paper",
        scopeId: currentTab.paperId,
        scopeLabel: (selected && selected.id === currentTab.paperId ? selected.title : currentTab.title) || `论文 #${currentTab.paperId}`
      };
    }
    if (currentTab.kind === "library") {
      const filterSuffix = [
        collectionFilter ? `集合:${collectionFilter}` : "",
        tagFilter ? `标签:${tagFilter}` : ""
      ].filter(Boolean).join(" · ");
      return {
        scopeType: "library",
        scopeId: null,
        scopeLabel: filterSuffix ? `本地文献库 (${filterSuffix})` : "本地文献库"
      };
    }
    return {
      scopeType: "global",
      scopeId: null,
      scopeLabel: "全局研究助手"
    };
  }, [tabs, activeTabId, selected, collectionFilter, tagFilter]);

  useEffect(() => {
    localStorage.setItem("paper-agent.agentDocked", String(agentDocked));
  }, [agentDocked]);

  useEffect(() => {
    localStorage.setItem("paper-agent.readerAiDockedLeft", String(readerAiDockedLeft));
  }, [readerAiDockedLeft]);

  useEffect(() => {
    localStorage.setItem("paper-agent.agentWidth", String(Math.round(agentWidth)));
  }, [agentWidth]);

  useEffect(() => {
    const onPointerDown = () => {
      document.documentElement.dataset.focusSource = "pointer";
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.key === "Tab" ||
        event.key === "ArrowUp" ||
        event.key === "ArrowDown" ||
        event.key === "ArrowLeft" ||
        event.key === "ArrowRight" ||
        event.key === "Home" ||
        event.key === "End"
      ) {
        document.documentElement.dataset.focusSource = "keyboard";
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "j") {
        event.preventDefault();
        setAgentOpen((prev) => !prev);
      }
    };
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown, true);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown, true);
    };
  }, []);

  async function handleAgentCitationClick(citation: AgentCitation) {
    if (!citation.paperId) {
      return;
    }
    await openPaper(citation.paperId, citation.paperTitle || undefined);
    const request: ReaderNavigationRequest = {
      id: Date.now(),
      paperId: citation.paperId,
      type: readerNavigationType(citation.sourceType || "text"),
      fileId: citation.fileId ?? null,
      pageNumber: citation.pageNumber ?? null,
      sectionId: citation.sectionId ?? undefined,
      annotationId: citation.annotationId ?? undefined,
      reportKind: citation.reportKind ?? undefined,
      title: citation.title || undefined
    };
    setReaderNavigationRequest(request);
    setMessage(readerNavigationMessage(request));
  }

  function handleAgentActionApplied(action: AgentActionProposal) {
    if (action.status !== "applied") {
      return;
    }
    const paperIdRaw = action.result?.paperId ?? action.payload?.paperId;
    const paperId = typeof paperIdRaw === "number" ? paperIdRaw : Number(paperIdRaw) || undefined;
    if (action.actionType === "edit_report_draft" && paperId) {
      const kind = action.payload?.kind === "pre_read" ? "pre_read" : "reading_report";
      const mode = action.payload?.mode === "replace" ? "replace" : "append";
      const content = typeof action.payload?.content === "string" ? action.payload.content : "";
      if (content) {
        setAgentReportSyncEvent({ id: Date.now(), paperId, kind, mode, content });
      }
    }
    void refresh(selected?.id ?? paperId);
  }

  function handleAskAgentFromReader(req: Omit<AgentAskRequest, "id">) {
    setAgentOpen(true);
    setAgentAskRequest({ ...req, id: Date.now() });
  }

  const effectiveAgentDocked = isReadingView ? readerAiDockedLeft : agentDocked;
  const renderLeftDockedAgent = isReadingView && effectiveAgentDocked;

  function handleToggleAgentDocked() {
    if (isReadingView) {
      setReaderAiDockedLeft((prev) => !prev);
    } else {
      setAgentDocked((prev) => !prev);
    }
  }

  function handleToggleReaderLeftAi() {
    if (!readerAiDockedLeft) {
      setReaderAiDockedLeft(true);
      setAgentOpen(true);
      return;
    }
    setAgentOpen((prev) => !prev);
  }

  const agentDrawerElement = (
    <AgentDrawer
      open={agentOpen}
      docked={effectiveAgentDocked}
      dockSide={renderLeftDockedAgent ? "left" : "right"}
      width={agentWidth}
      knowledgeModeEnabled={knowledgeModeEnabled}
      activeScope={activeWorkspaceScope}
      liveReaderContext={liveReaderContext}
      liveLibraryContext={liveLibraryContext}
      askRequest={agentAskRequest}
      onClose={() => setAgentOpen(false)}
      onToggleDocked={handleToggleAgentDocked}
      onResizeWidth={setAgentWidth}
      onStreamingChange={setAgentStreaming}
      onPendingActionsChange={setAgentPendingActions}
      onCitationClick={(cit) => void handleAgentCitationClick(cit)}
      onActionApplied={handleAgentActionApplied}
      onOpenPapertable={(sessionId, tableId) => {
        setActiveTabId(DISCOVERY_TAB.id);
        setSelected(null);
        setPendingPapertableOpen({ id: Date.now(), sessionId, tableId });
      }}
      setMessage={setMessage}
    />
  );

  return (
    <div className={`app-layout${isReadingView ? " app-layout--reading" : isLibraryView ? " app-layout--library" : " app-layout--discovery"}`}>
      {renderLeftDockedAgent && agentDrawerElement}

      <div className="app-shell app-shell-tabs" data-tour-id="workspace-shell">
      <header className="app-chrome-bar">
        <div className="app-chrome-left">
          <div className="chrome-brand-pill" title="艾瑞德 · 本地精读工作台">
            <img className="chrome-brand-icon" src={appIcon} alt="" aria-hidden="true" />
            <span>艾瑞德</span>
          </div>
          <nav className="chrome-nav-group" aria-label="主工作区切换" data-tour-id="app-chrome-nav">
            <button
              type="button"
              className={`chrome-nav-link ${activeTab.kind === "library" ? "active" : ""}`}
              onClick={() => activateTab(LIBRARY_TAB)}
              title="文献库"
            >
              <Database size={14} />
              <span>文献库</span>
            </button>
            <button
              type="button"
              className={`chrome-nav-link ${activeTab.kind === "discovery" ? "active" : ""}`}
              onClick={() => activateTab(DISCOVERY_TAB)}
              title="外部文献发现"
            >
              <Search size={14} />
              <span>发现</span>
            </button>
          </nav>
          {tabs.some((tab) => tab.kind === "paper") && <span className="chrome-divider" aria-hidden="true" />}
          <nav className="workspace-tabs" aria-label="工作区标签" data-tour-id="workspace-tabs">
            {tabs.filter((tab) => tab.kind === "paper").map((tab) => (
              <button
                key={tab.id}
                className={`workspace-tab ${activeTabId === tab.id ? "active" : ""}`}
                onClick={() => activateTab(tab)}
                title={tab.title}
              >
                <FileText size={14} />
                <span>{tab.title}</span>
                <span
                  className="tab-close"
                  role="button"
                  tabIndex={0}
                  title="关闭论文"
                  onClick={(event) => {
                    event.stopPropagation();
                    closePaperTab(tab.id);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      event.stopPropagation();
                      closePaperTab(tab.id);
                    }
                  }}
                >
                  <X size={12} />
                </span>
              </button>
            ))}
          </nav>
        </div>
        <div className="chrome-reading-actions">
          {!isReadingView && (
            <>
              <div className="chrome-stats" title="本地文献库概览">
                <span><b>{counts.total}</b> 篇</span>
                <span className="chrome-stats-dot">·</span>
                <span><b>{libraryCounts?.papersWithAvailableFiles ?? counts.withFiles}</b> 可读</span>
                <span className="chrome-stats-dot">·</span>
                <span><b>{counts.annotated}</b> 批注</span>
              </div>
              <span className="chrome-divider chrome-stats-divider" aria-hidden="true" />
            </>
          )}
          <button
            type="button"
            className={`chrome-action-btn chrome-action-btn--ai${agentOpen ? " active" : ""}`}
            data-tour-id="chrome-agent"
            onClick={isReadingView ? handleToggleReaderLeftAi : () => setAgentOpen((prev) => !prev)}
            title="AI 助手 (Ctrl/Cmd + J)"
          >
            {agentStreaming ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />}
            <span>AI 助手</span>
            {agentPendingActions > 0 && (
              <small className="chrome-action-badge" title={`${agentPendingActions} 条待确认操作`}>
                {agentPendingActions}
              </small>
            )}
          </button>
          <button
            type="button"
            className="chrome-action-btn"
            data-tour-id="chrome-settings"
            onClick={() => setSettingsOpen(true)}
            title="系统设置"
          >
            <SettingsIcon size={14} />
            <span>设置</span>
          </button>
        </div>
      </header>

      <input
        ref={fileInput}
        type="file"
        accept="application/pdf"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void uploadPdf(file);
          event.target.value = "";
        }}
      />
      <input
        ref={metadataInput}
        type="file"
        accept=".bib,.ris,.json,application/json,text/plain"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void uploadMetadata(file);
          event.target.value = "";
        }}
      />

      <main className="workspace-surface">
        {activeTab.kind === "library" ? (
          <LibraryWorkspace
            papers={papers}
            facets={facets}
            libraryHealth={libraryHealth}
            busy={busy}
            query={query}
            sourceFilter={sourceFilter}
            statusFilter={statusFilter}
            tagFilter={tagFilter}
            collectionFilter={collectionFilter}
            yearFilter={yearFilter}
            fileFilter={fileFilter}
            activePaperId={activePaperTabId}
            addLiteratureMenuOpen={addLiteratureMenuOpen}
            batchMetadataResult={batchMetadataResult}
            onQueryChange={setQuery}
            onSubmitQuery={(nextQuery) => {
              void applyFilters(nextQuery).catch((error) => setMessage(error.message));
            }}
            onFilterChange={handleFilterChange}
            onClearFilters={() => {
              void clearFilters().catch((error) => setMessage(error.message));
            }}
            onToggleAddLiteratureMenu={(open) => setAddLiteratureMenuOpen((prev) => (open === undefined ? !prev : open))}
            onUploadPdfClick={() => fileInput.current?.click()}
            onOpenLinkImport={() => setLinkImportOpen(true)}
            onUploadMetadataClick={() => metadataInput.current?.click()}
            onSyncZotero={() => {
              syncZotero().catch((error) => setMessage(error.message));
            }}
            onImportMendeleyLocal={() => {
              importMendeleyLocalFromLibrary().catch((error) => setMessage(error.message));
            }}
            onSyncMendeleyCloud={() => {
              syncMendeleyCloudFromLibrary().catch((error) => setMessage(error.message));
            }}
            onOpenPaper={(paper) => {
              if (paperFileCount(paper) === 0) {
                setMessage("这条文献当前没有关联 PDF。可以在阅读页直接关联 PDF 后继续阅读。");
              }
              openPaper(paper.id, paper.title).catch((error) => setMessage(error.message));
            }}
            onDeletePaper={(paper) => {
              deletePaperFromLibrary(paper).catch((error) => setMessage(error.message));
            }}
            onDownloadRemotePdf={(paper) => {
              downloadMendeleyPdfFromLibrary(paper).catch((error) => setMessage(error.message));
            }}
            onUpdatePaper={handleUpdatePaperFromLibrary}
            onBatchUpdatePapers={handleBatchUpdatePapers}
            onEnrichSinglePaper={handleEnrichSinglePaper}
            onEnrichBatch={(paperIds) => {
              enrichVisibleMetadataBatch(paperIds).catch((error) => setMessage(error.message));
            }}
            onDismissBatchMetadataResult={() => setBatchMetadataResult(null)}
            setMessage={setMessage}
          />
        ) : activeTab.kind === "discovery" ? (
          <DiscoveryWorkspace
            busy={busy}
            knowledgeModeEnabled={knowledgeModeEnabled}
            onboardingTargetId={activeOnboardingStep?.targetId ?? null}
            pendingPapertableOpen={pendingPapertableOpen}
            run={run}
            setMessage={setMessage}
            confirmAsk={confirmDialog.ask}
            promptAsk={promptDialog.ask}
            onLibraryChanged={(focusPaperId) => refresh(focusPaperId, { hasFile: fileFilter === "all" ? "" : fileFilter })}
            onOpenPaper={openPaper}
          />
        ) : activeTab.kind === "paper" && selected && selected.id === activeTab.paperId ? (
          <PaperWorkspace
            key={selected.id}
            knowledgeModeEnabled={knowledgeModeEnabled}
            paper={selected}
            downloadingFileIds={downloadingMendeleyKeys
              .filter((key) => key.startsWith(`${selected.id}:`))
              .map((key) => Number(key.split(":")[1]))
              .filter((id) => Number.isFinite(id))}
            navigationRequest={readerNavigationRequest?.paperId === selected.id ? readerNavigationRequest : null}
            onboardingStepId={activeOnboardingStep?.requiresPaper ? activeOnboardingStep.id : null}
            leftAiOpen={isReadingView && agentOpen && readerAiDockedLeft}
            onToggleLeftAi={handleToggleReaderLeftAi}
            onDownloadMendeleyFile={async (fileId, fileName) => {
              await startMendeleyFileDownload(selected.id, fileId, fileName);
            }}
            onRefresh={() => refresh()}
            setMessage={setMessage}
            onReaderContextChange={setLiveReaderContext}
            onAskAgent={handleAskAgentFromReader}
            agentReportSyncEvent={agentReportSyncEvent}
          />
        ) : (
          <div className="empty-state">
            <Loader2 className="spin" size={26} />
            <h1>正在打开论文</h1>
            <p>正在读取论文详情和本地文件信息。</p>
          </div>
        )}
      </main>

      {settingsOpen && (
        <SettingsDialog
          onClose={() => setSettingsOpen(false)}
          onLibraryChanged={() => refresh().catch((error) => setMessage(error.message))}
          onSettingsChanged={applySettings}
          onReplayOnboarding={replayOnboarding}
          setMessage={setMessage}
        />
      )}
      {linkImportOpen && (
        <LinkImportDialog
          busy={busy}
          onClose={() => setLinkImportOpen(false)}
          onSubmit={(value) => importLink(value).catch((error) => setMessage(error.message))}
        />
      )}
      {workspaceMode === null && <WorkspaceModeChooser saving={workspaceModeSaving} onSelect={(mode) => void chooseWorkspaceMode(mode)} />}
      <OnboardingTour
        mode={workspaceMode ? onboardingMode : null}
        knowledgeModeEnabled={knowledgeModeEnabled}
        steps={onboardingSteps}
        stepIndex={onboardingStepIndex}
        onStart={startOnboarding}
        onSkip={skipOnboarding}
        onNext={nextOnboardingStep}
        onPrevious={previousOnboardingStep}
      />
      {confirmDialog.dialog}
      {promptDialog.dialog}
      </div>
      {!renderLeftDockedAgent && agentDrawerElement}
      {message && (
        <div className="toast" role="status" aria-live="polite">
          <span>{message}</span>
          <button type="button" onClick={() => setMessage("")} title="关闭提示" aria-label="关闭提示">
            <X size={13} />
          </button>
        </div>
      )}
    </div>
  );
}
