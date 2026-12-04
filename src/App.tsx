import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  CloudDownload,
  Database,
  Download,
  FileCheck2,
  FilePlus2,
  FileText,
  Highlighter,
  Link2,
  ListTree,
  Loader2,
  RefreshCw,
  Save,
  Search,
  Settings as SettingsIcon,
  Sparkles,
  Trash2,
  X
} from "lucide-react";
import { api } from "./api";
import appIcon from "../src-tauri/icons/icon.png";
import type {
  AgentActionProposal,
  AgentCitation,
  BatchMetadataEnrichmentResult,
  DiscoveryBatchImportResult,
  DiscoveryCandidate,
  DiscoveryCandidatePoolItem,
  DiscoveryPdfCheckResult,
  DiscoveryProfile,
  DiscoveryProfilePayload,
  DiscoveryRefreshResult,
  DiscoverySearchResult,
  LibraryHealth,
  Paper,
  PaperFacets,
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
  ARXIV_CATEGORY_OPTIONS,
  DISCOVERY_TAB,
  LIBRARY_TAB,
  READ_STATUS_OPTIONS,
  TOAST_AUTO_DISMISS_MS,
  emptySettings
} from "./constants";
import {
  applyUiPreferences,
  authorsSummary,
  batchMetadataStatusClass,
  batchMetadataStatusLabel,
  chooseInitialWorkspaceTab,
  dateTimeLabel,
  discoveryAuthorsPreview,
  discoveryBatchResultDetail,
  discoveryBatchStatusClass,
  discoveryBatchStatusLabel,
  discoveryCandidateKey,
  discoveryCandidateStatusLabel,
  discoveryCandidatesToCsv,
  discoveryCandidatesToMarkdown,
  discoveryDownloadedFileLabel,
  discoveryPdfCheckLabel,
  discoveryPdfCheckMessage,
  discoverySourceLabel,
  downloadTextFile,
  fileFilterLabel,
  filterAndSortDiscoveryCandidates,
  isMendeleyRemoteFile,
  metadataFieldLabel,
  metadataMatchedByLabel,
  metadataSourceLabel,
  onboardingStepIndexForId,
  onboardingStepsForMode,
  paperAnnotationCount,
  paperAvailableFileCount,
  paperFileCount,
  paperTabId,
  readOnboardingReaderPending,
  readOnboardingStatus,
  readStatusLabel,
  readWorkspaceSessionState,
  readerNavigationMessage,
  readerNavigationType,
  restoreWorkspaceTabs,
  selectedDiscoveryCandidates,
  sourceLabel,
  syncSummary,
  writeOnboardingReaderPending,
  writeOnboardingStatus,
  writeWorkspaceSessionState
} from "./lib/utils";
import { OnboardingTour } from "./components/OnboardingTour";
import { LinkImportDialog } from "./components/LinkImportDialog";
import { PaperWorkspace } from "./components/PaperWorkspace";
import { SettingsDialog } from "./components/SettingsDialog";
import { WorkspaceModeChooser } from "./components/WorkspaceModeChooser";
import { useConfirm } from "./components/ConfirmDialog";
import { AgentDrawer } from "./components/agent/AgentDrawer";
import { AgentFloatingLauncher } from "./components/agent/AgentFloatingLauncher";
import type {
  ActiveWorkspaceScope,
  AgentAskRequest,
  AgentReportSyncEvent,
  LiveLibraryContext,
  LiveReaderContext
} from "./components/agent/WorkspaceAgentContext";

export default function App() {
  const confirmDialog = useConfirm();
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
  const [discoveryQuery, setDiscoveryQuery] = useState("");
  const [discoverySource, setDiscoverySource] = useState("arxiv");
  const [discoveryArxivCategory, setDiscoveryArxivCategory] = useState("");
  const [discoveryYearFrom, setDiscoveryYearFrom] = useState("");
  const [discoveryYearTo, setDiscoveryYearTo] = useState("");
  const [discoverySort, setDiscoverySort] = useState<"submitted-desc" | "relevance" | "year-desc" | "citations-desc">("submitted-desc");
  const [discoveryOnlyOpenAccess, setDiscoveryOnlyOpenAccess] = useState(false);
  const [discoveryOnlyWithPdf, setDiscoveryOnlyWithPdf] = useState(false);
  const [discoveryHideExisting, setDiscoveryHideExisting] = useState(false);
  const [discoveryResult, setDiscoveryResult] = useState<DiscoverySearchResult | null>(null);
  const [selectedDiscoveryKeys, setSelectedDiscoveryKeys] = useState<string[]>([]);
  const [discoveryBatchResult, setDiscoveryBatchResult] = useState<DiscoveryBatchImportResult | null>(null);
  const [discoveryProfiles, setDiscoveryProfiles] = useState<DiscoveryProfile[]>([]);
  const [selectedDiscoveryProfileId, setSelectedDiscoveryProfileId] = useState<number | null>(null);
  const [discoveryProfileName, setDiscoveryProfileName] = useState("");
  const [discoveryPoolStatus, setDiscoveryPoolStatus] = useState("all");
  const [discoveryPoolItems, setDiscoveryPoolItems] = useState<DiscoveryCandidatePoolItem[]>([]);
  const [selectedDiscoveryPoolIds, setSelectedDiscoveryPoolIds] = useState<number[]>([]);
  const [discoveryRefreshResult, setDiscoveryRefreshResult] = useState<DiscoveryRefreshResult | null>(null);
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
  const [filtersExpanded, setFiltersExpanded] = useState(false);
  const [addLiteratureMenuOpen, setAddLiteratureMenuOpen] = useState(false);
  const [onboardingMode, setOnboardingMode] = useState<OnboardingMode>(null);
  const [onboardingStepIndex, setOnboardingStepIndex] = useState(0);
  const [readerTourPending, setReaderTourPending] = useState<OnboardingReaderPending | null>(initialReaderTourPending);
  const [agentOpen, setAgentOpen] = useState(false);
  const [agentDocked, setAgentDocked] = useState(() => localStorage.getItem("paper-agent.agentDocked") === "true");
  const [agentWidth, setAgentWidth] = useState(() => {
    const raw = Number(localStorage.getItem("paper-agent.agentWidth"));
    return Number.isFinite(raw) && raw >= 380 && raw <= 720 ? raw : 460;
  });
  const [agentStreaming, setAgentStreaming] = useState(false);
  const [agentPendingActions, setAgentPendingActions] = useState(0);
  const [liveReaderContext, setLiveReaderContext] = useState<LiveReaderContext | null>(null);
  const [agentAskRequest, setAgentAskRequest] = useState<AgentAskRequest | null>(null);
  const [agentReportSyncEvent, setAgentReportSyncEvent] = useState<AgentReportSyncEvent | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const metadataInput = useRef<HTMLInputElement>(null);
  const activeTab = tabs.find((tab) => tab.id === activeTabId) ?? LIBRARY_TAB;
  const knowledgeModeEnabled = workspaceMode === "knowledge";
  const activePaperTabId = activeTab.kind === "paper" ? activeTab.paperId : null;
  const onboardingSteps = useMemo(() => onboardingStepsForMode(onboardingMode, knowledgeModeEnabled), [knowledgeModeEnabled, onboardingMode]);
  const activeOnboardingStep = onboardingSteps[onboardingStepIndex] ?? null;
  const activeFilters = Boolean(query || sourceFilter || statusFilter || tagFilter || collectionFilter || yearFilter || fileFilter !== "all");
  const libraryCounts = libraryHealth?.counts;
  const counts = useMemo(
    () => ({
      total: papers.length,
      withFiles: papers.filter((paper) => (paper.file_count ?? paper.files?.length ?? 0) > 0).length,
      annotated: papers.filter((paper) => (paper.annotation_count ?? paper.annotations?.length ?? 0) > 0).length
    }),
    [papers]
  );
  const visibleDiscoveryCandidates = useMemo(
    () => filterAndSortDiscoveryCandidates(discoveryResult?.results ?? [], {
      sort: discoverySort,
      onlyOpenAccess: discoveryOnlyOpenAccess,
      onlyWithPdf: discoveryOnlyWithPdf,
      hideExisting: discoveryHideExisting
    }),
    [discoveryResult, discoverySort, discoveryOnlyOpenAccess, discoveryOnlyWithPdf, discoveryHideExisting]
  );
  const selectedDiscoveryStats = useMemo(() => {
    const selectedNewCandidates = selectedDiscoveryCandidates(visibleDiscoveryCandidates, selectedDiscoveryKeys).filter((item) => !item.existingPaperId);
    return {
      selectedNew: selectedNewCandidates.length,
      selectedWithPdf: selectedNewCandidates.filter((item) => Boolean(item.pdfUrl)).length,
      visibleNew: visibleDiscoveryCandidates.filter((item) => !item.existingPaperId).length,
      visibleWithPdf: visibleDiscoveryCandidates.filter((item) => !item.existingPaperId && item.pdfUrl).length
    };
  }, [visibleDiscoveryCandidates, selectedDiscoveryKeys]);
  const selectedDiscoveryProfile = useMemo(
    () => discoveryProfiles.find((profile) => profile.id === selectedDiscoveryProfileId) ?? null,
    [discoveryProfiles, selectedDiscoveryProfileId]
  );
  const selectedDiscoveryPoolItems = useMemo(
    () => discoveryPoolItems.filter((item) => selectedDiscoveryPoolIds.includes(item.id)),
    [discoveryPoolItems, selectedDiscoveryPoolIds]
  );
  const selectedDiscoveryPoolWithPdf = selectedDiscoveryPoolItems.filter((item) => Boolean(item.pdfUrl)).length;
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
    const activePaperId = activeTab.kind === "paper" ? activeTab.paperId : undefined;
    const id = nextId ?? activePaperId;
    if (id) {
      try {
        const detail = await api.getPaper(id);
        setSelected(detail);
        setTabs((current) =>
          current.map((tab) => (tab.kind === "paper" && tab.paperId === id ? { ...tab, title: detail.title || "未命名论文" } : tab))
        );
      } catch (error) {
        setSelected(null);
        setActiveTabId(LIBRARY_TAB.id);
        setTabs((current) => current.filter((tab) => !(tab.kind === "paper" && tab.paperId === id)));
        setMessage(error instanceof Error ? `阅读标签恢复失败：${error.message}` : "阅读标签恢复失败，已回到文献库。");
      }
    } else {
      setSelected(null);
    }
  }

  async function loadDiscoveryProfiles(preferredId?: number | null) {
    const profiles = await api.listDiscoveryProfiles();
    setDiscoveryProfiles(profiles);
    const nextId = preferredId && profiles.some((profile) => profile.id === preferredId) ? preferredId : profiles[0]?.id ?? null;
    setSelectedDiscoveryProfileId(nextId);
    if (nextId) {
      await loadDiscoveryPool(nextId);
    } else {
      setDiscoveryPoolItems([]);
      setSelectedDiscoveryPoolIds([]);
    }
  }

  async function loadDiscoveryPool(profileId = selectedDiscoveryProfileId) {
    const items = await api.listDiscoveryCandidates({
      profileId,
      status: discoveryPoolStatus === "all" ? "" : discoveryPoolStatus,
      hideIgnored: discoveryHideExisting,
      onlyOpenAccess: discoveryOnlyOpenAccess,
      onlyWithPdf: discoveryOnlyWithPdf,
      sort: discoverySort,
      limit: 100
    });
    setDiscoveryPoolItems(items);
    setSelectedDiscoveryPoolIds((current) => current.filter((id) => items.some((item) => item.id === id)));
  }

  function currentDiscoveryProfilePayload(name = discoveryProfileName): DiscoveryProfilePayload {
    return {
      name: name.trim(),
      query: (discoveryQuery || query).trim(),
      source: discoverySource,
      arxivCategory: discoveryArxivCategory.trim() || null,
      yearFrom: discoveryYearFrom.trim() ? Number(discoveryYearFrom) : null,
      yearTo: discoveryYearTo.trim() ? Number(discoveryYearTo) : null,
      onlyOpenAccess: discoveryOnlyOpenAccess,
      onlyWithPdf: discoveryOnlyWithPdf,
      sort: discoverySort
    };
  }

  function applyDiscoveryProfile(profile: DiscoveryProfile) {
    setSelectedDiscoveryProfileId(profile.id);
    setDiscoveryProfileName(profile.name);
    setDiscoveryQuery(profile.query ?? "");
    setDiscoverySource(profile.source || "arxiv");
    setDiscoveryArxivCategory(profile.arxivCategory ?? "");
    setDiscoveryYearFrom(profile.yearFrom ? String(profile.yearFrom) : "");
    setDiscoveryYearTo(profile.yearTo ? String(profile.yearTo) : "");
    setDiscoveryOnlyOpenAccess(profile.onlyOpenAccess);
    setDiscoveryOnlyWithPdf(profile.onlyWithPdf);
    setDiscoverySort(profile.sort === "year-desc" || profile.sort === "citations-desc" || profile.sort === "relevance" ? profile.sort : "submitted-desc");
    setDiscoveryPoolStatus("all");
    setDiscoveryRefreshResult(null);
    setSelectedDiscoveryPoolIds([]);
    void loadDiscoveryPool(profile.id);
  }

  function clearDiscoverySearchResult() {
    setDiscoveryResult(null);
    setSelectedDiscoveryKeys([]);
    setDiscoveryBatchResult(null);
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
    loadDiscoveryProfiles().catch((error) => setMessage(error.message));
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

  useEffect(() => {
    if (selectedDiscoveryKeys.length === 0) {
      return;
    }
    const visibleKeys = new Set(visibleDiscoveryCandidates.map(discoveryCandidateKey));
    setSelectedDiscoveryKeys((current) => current.filter((key) => visibleKeys.has(key)));
  }, [visibleDiscoveryCandidates, selectedDiscoveryKeys.length]);

  useEffect(() => {
    if (selectedDiscoveryProfileId) {
      loadDiscoveryPool(selectedDiscoveryProfileId).catch((error) => setMessage(error.message));
    }
  }, [selectedDiscoveryProfileId, discoveryPoolStatus, discoveryHideExisting, discoveryOnlyOpenAccess, discoveryOnlyWithPdf, discoverySort]);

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

  async function downloadMendeleyPdfFromLibrary(paper: Paper) {
    await run(`正在下载 Mendeley PDF：${paper.title || "未命名论文"}`, async () => {
      const detail = await api.getPaper(paper.id);
      const remoteFile = detail.files?.find((file) => isMendeleyRemoteFile(file));
      if (!remoteFile) {
        setMessage("这篇文献当前没有待下载的 Mendeley 云端 PDF。");
        await refresh();
        return;
      }
      const result = await api.downloadMendeleyFile(detail.id, remoteFile.id);
      await refresh();
      const fileText = result.downloadedFile ? discoveryDownloadedFileLabel(result.downloadedFile) : "Mendeley PDF 已下载";
      setMessage(`${fileText}：${result.paper.title}`);
    });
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

  async function enrichVisibleMetadataBatch() {
    const targets = papers.slice(0, 20);
    if (targets.length === 0) {
      setMessage("当前列表没有可补全的文献。");
      return;
    }
    confirmDialog.ask(
      {
        title: "批量补全文献元数据",
        detail: `将尝试补全当前列表前 ${targets.length} 篇文献的空缺元数据，已有字段不会被覆盖。继续吗？`,
        confirmLabel: "开始补全"
      },
      () =>
        run("正在批量补全文献元数据", async () => {
          const result = await api.enrichMetadataBatch(targets.map((paper) => paper.id), "auto", false, targets.length);
          setBatchMetadataResult(result);
          await refresh(undefined, { hasFile: fileFilter === "all" ? "" : fileFilter });
          const failedText = result.failed ? `，失败 ${result.failed} 篇` : "";
          setMessage(`批量补全完成：更新 ${result.updated} 篇，跳过 ${result.skipped} 篇${failedText}`);
        })
    );
  }

  async function applyFilters() {
    await refresh(undefined, { query, source: sourceFilter, readStatus: statusFilter, tag: tagFilter, collection: collectionFilter, year: yearFilter, hasFile: fileFilter === "all" ? "" : fileFilter });
  }

  async function runDiscoverySearch() {
    const keyword = (discoveryQuery || query).trim();
    const arxivCategory = discoveryArxivCategory.trim();
    const canSearchByCategory = arxivCategory && (discoverySource === "auto" || discoverySource === "arxiv");
    if (!keyword && !canSearchByCategory) {
      setMessage("请输入外部论文检索关键词。");
      return;
    }
    await run("正在检索外部学术库", async () => {
      const yearFrom = discoveryYearFrom.trim() ? Number(discoveryYearFrom) : undefined;
      const yearTo = discoveryYearTo.trim() ? Number(discoveryYearTo) : undefined;
      if ((yearFrom && !Number.isInteger(yearFrom)) || (yearTo && !Number.isInteger(yearTo))) {
        throw new Error("年份范围只能填写整数年份。");
      }
      const result = await api.searchDiscovery(keyword, discoverySource, 12, yearFrom, yearTo, arxivCategory || undefined, discoverySort);
      setDiscoveryQuery(keyword);
      setDiscoveryResult(result);
      setSelectedDiscoveryKeys([]);
      setDiscoveryBatchResult(null);
      const warning = result.errors?.length ? `，${result.errors.length} 个来源暂不可用` : "";
      setMessage(`外部发现完成：找到 ${result.total} 篇候选论文${warning}`);
    });
  }

  async function saveCurrentDiscoveryProfile() {
    const defaultName = discoveryQuery.trim() || query.trim() || discoveryArxivCategory.trim() || "新的研究方向";
    const name = window.prompt("给这个研究方向起个名字", discoveryProfileName.trim() || defaultName);
    if (!name?.trim()) {
      return;
    }
    await run("正在保存研究方向", async () => {
      const profile = await api.createDiscoveryProfile(currentDiscoveryProfilePayload(name));
      setDiscoveryProfileName(profile.name);
      await loadDiscoveryProfiles(profile.id);
      setMessage(`研究方向已保存：${profile.name}`);
    });
  }

  async function updateCurrentDiscoveryProfile() {
    if (!selectedDiscoveryProfile) {
      setMessage("请先选择一个研究方向。");
      return;
    }
    await run("正在更新研究方向", async () => {
      const profile = await api.updateDiscoveryProfile(selectedDiscoveryProfile.id, currentDiscoveryProfilePayload(discoveryProfileName || selectedDiscoveryProfile.name));
      setDiscoveryProfileName(profile.name);
      await loadDiscoveryProfiles(profile.id);
      setMessage(`研究方向已更新：${profile.name}`);
    });
  }

  async function deleteCurrentDiscoveryProfile() {
    if (!selectedDiscoveryProfile) {
      setMessage("请先选择一个研究方向。");
      return;
    }
    confirmDialog.ask(
      {
        title: "确认删除研究方向",
        detail: `确认删除研究方向“${selectedDiscoveryProfile.name}”及其候选池吗？`,
        confirmLabel: "删除研究方向",
        danger: true
      },
      () =>
        run("正在删除研究方向", async () => {
          await api.deleteDiscoveryProfile(selectedDiscoveryProfile.id);
          setDiscoveryRefreshResult(null);
          setDiscoveryProfileName("");
          await loadDiscoveryProfiles(null);
          setMessage(`研究方向已删除：${selectedDiscoveryProfile.name}`);
        })
    );
  }

  async function refreshCurrentDiscoveryProfile() {
    if (!selectedDiscoveryProfile) {
      setMessage("请先保存或选择一个研究方向。");
      return;
    }
    await run("正在刷新研究方向最新论文", async () => {
      const result = await api.refreshDiscoveryProfile(selectedDiscoveryProfile.id);
      setDiscoveryRefreshResult(result);
      setDiscoveryPoolItems(result.candidates);
      setSelectedDiscoveryPoolIds([]);
      await loadDiscoveryProfiles(selectedDiscoveryProfile.id);
      const warning = result.errors?.length ? `，${result.errors.length} 个来源暂不可用` : "";
      setMessage(`刷新完成：新增 ${result.newCount} 篇，更新 ${result.updatedCount} 篇，已见 ${result.seenCount} 篇${warning}`);
    });
  }

  async function updateDiscoveryPoolItem(item: DiscoveryCandidatePoolItem, payload: { status?: string; note?: string }) {
    await run("正在更新候选状态", async () => {
      const updated = await api.updateDiscoveryCandidate(item.id, payload);
      setDiscoveryPoolItems((current) => current.map((candidate) => (candidate.id === updated.id ? updated : candidate)));
      setMessage("候选已更新");
    });
  }

  async function batchUpdateDiscoveryPool(status: string) {
    if (selectedDiscoveryPoolIds.length === 0) {
      setMessage("请先选择候选论文。");
      return;
    }
    await run("正在批量更新候选池", async () => {
      const result = await api.batchUpdateDiscoveryCandidates({ candidateIds: selectedDiscoveryPoolIds, status });
      const byId = new Map(result.candidates.map((item) => [item.id, item]));
      setDiscoveryPoolItems((current) => current.map((item) => byId.get(item.id) ?? item));
      setSelectedDiscoveryPoolIds([]);
      setMessage(`已批量更新 ${result.updated} 篇候选`);
    });
  }

  function applyDiscoveryPdfCheck(candidate: DiscoveryCandidate, result: DiscoveryPdfCheckResult, updatedCandidate?: DiscoveryCandidatePoolItem | null) {
    const key = discoveryCandidateKey(candidate);
    setDiscoveryResult((current) => {
      if (!current) {
        return current;
      }
      return {
        ...current,
        results: current.results.map((item) => (discoveryCandidateKey(item) === key ? { ...item, pdfCheck: result } : item))
      };
    });
    setDiscoveryPoolItems((current) =>
      current.map((item) => {
        if (updatedCandidate && item.id === updatedCandidate.id) {
          return updatedCandidate;
        }
        return discoveryCandidateKey(item) === key ? { ...item, pdfCheck: result } : item;
      })
    );
  }

  async function checkDiscoveryCandidatePdf(candidate: DiscoveryCandidate) {
    await run("正在检查 PDF 可获得性", async () => {
      const candidateId = "id" in candidate && typeof candidate.id === "number" ? candidate.id : undefined;
      const response = candidateId ? await api.checkDiscoveryCandidatePdf(candidateId) : await api.checkDiscoveryPdf(candidate);
      applyDiscoveryPdfCheck(candidate, response.result, response.candidate ?? null);
      setMessage(discoveryPdfCheckMessage(response.result));
    });
  }

  function exportDiscoveryCandidates(candidates: DiscoveryCandidate[], format: "markdown" | "csv", scope: "search" | "pool") {
    if (candidates.length === 0) {
      setMessage("当前没有可导出的候选论文。");
      return;
    }
    const exportedAt = new Date().toISOString();
    const filename = `discovery-${scope}-${exportedAt.slice(0, 10)}.${format === "markdown" ? "md" : "csv"}`;
    const content =
      format === "markdown"
        ? discoveryCandidatesToMarkdown(candidates, {
            title: scope === "pool" ? "候选论文池导出" : "外部论文发现结果导出",
            exportedAt,
            query: scope === "search" ? discoveryResult?.query : selectedDiscoveryProfile?.query
          })
        : discoveryCandidatesToCsv(candidates);
    downloadTextFile(filename, content, format === "markdown" ? "text/markdown;charset=utf-8" : "text/csv;charset=utf-8");
    setMessage(`已导出 ${candidates.length} 篇候选论文：${filename}`);
  }

  function markDiscoveryCandidatesImported(updates: Array<{ key: string; paperId: number; title?: string }>) {
    if (updates.length === 0) {
      return;
    }
    const byKey = new Map(updates.map((item) => [item.key, item]));
    setDiscoveryResult((current) => {
      if (!current) {
        return current;
      }
      return {
        ...current,
        results: current.results.map((candidate) => {
          const update = byKey.get(discoveryCandidateKey(candidate));
          if (!update) {
            return candidate;
          }
          return {
            ...candidate,
            existingPaperId: update.paperId,
            existingPaperTitle: update.title || candidate.title
          };
        })
      };
    });
  }

  async function importDiscoveryCandidate(candidate: DiscoveryCandidate, downloadPdf = false) {
    await run(downloadPdf ? "正在导入候选论文并下载 PDF" : "正在导入候选论文", async () => {
      const candidateId = "id" in candidate && typeof candidate.id === "number" ? candidate.id : undefined;
      const result = await api.importDiscoveryCandidate(candidate, downloadPdf, candidateId, knowledgeModeEnabled);
      markDiscoveryCandidatesImported([{ key: discoveryCandidateKey(candidate), paperId: result.paper.id, title: result.paper.title }]);
      if (candidateId) {
        await loadDiscoveryPool();
      }
      await refresh(result.paper.id, { hasFile: fileFilter === "all" ? "" : fileFilter });
      await openPaper(result.paper.id, result.paper.title);
      const pdfText = result.downloadedFile
        ? `，${discoveryDownloadedFileLabel(result.downloadedFile)}`
        : "";
      setMessage(`${result.created ? "已导入候选论文" : "文献已存在，已补全空字段"}：${result.paper.title}${pdfText}`);
    });
  }

  async function importSelectedDiscoveryCandidates(downloadPdf = false) {
    const candidates = selectedDiscoveryCandidates(visibleDiscoveryCandidates, selectedDiscoveryKeys).filter((item) => !item.existingPaperId);
    if (candidates.length === 0) {
      setMessage("请选择尚未在库中的候选论文。");
      return;
    }
    await run(downloadPdf ? "正在批量导入候选论文并下载 PDF" : "正在批量导入候选论文", async () => {
      const result = await api.importDiscoveryCandidatesBatch(candidates, downloadPdf, undefined, knowledgeModeEnabled);
      markDiscoveryCandidatesImported(
        candidates
          .map((candidate, index) => ({ candidate, item: result.items[index] }))
          .filter(({ item }) => item && item.status !== "failed" && typeof item.paperId === "number")
          .map(({ candidate, item }) => ({ key: discoveryCandidateKey(candidate), paperId: item.paperId as number, title: item.title }))
      );
      setDiscoveryBatchResult(result);
      setSelectedDiscoveryKeys([]);
      await refresh(undefined, { hasFile: fileFilter === "all" ? "" : fileFilter });
      setMessage(`批量导入完成：新建 ${result.created} 篇，已存在 ${result.existing} 篇，失败 ${result.failed} 篇`);
    });
  }

  async function importSelectedDiscoveryPoolCandidates(downloadPdf = false) {
    const candidates = selectedDiscoveryPoolItems.filter((item) => item.status !== "imported");
    if (candidates.length === 0) {
      setMessage("请选择尚未导入的候选论文。");
      return;
    }
    await run(downloadPdf ? "正在从候选池批量导入并下载 PDF" : "正在从候选池批量导入", async () => {
      const result = await api.importDiscoveryCandidatesBatch(candidates, downloadPdf, candidates.map((item) => item.id), knowledgeModeEnabled);
      setDiscoveryBatchResult(result);
      setSelectedDiscoveryPoolIds([]);
      await loadDiscoveryPool();
      await refresh(undefined, { hasFile: fileFilter === "all" ? "" : fileFilter });
      setMessage(`候选池批量导入完成：新建 ${result.created} 篇，已存在 ${result.existing} 篇，失败 ${result.failed} 篇`);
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
    setDiscoveryArxivCategory("");
    setDiscoveryResult(null);
    setSelectedDiscoveryKeys([]);
    setDiscoveryBatchResult(null);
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
    localStorage.setItem("paper-agent.agentWidth", String(Math.round(agentWidth)));
  }, [agentWidth]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "j") {
        event.preventDefault();
        setAgentOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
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

  return (
    <div className="app-layout">
      <aside className="left-sidebar" data-tour-id="app-sidebar">
        <div className="sidebar-brand" title="艾瑞德">
          <img src={appIcon} alt="艾瑞德 Logo" />
        </div>
        <nav className="sidebar-nav">
          <button
            className={`sidebar-nav-item ${activeTab.kind === "library" ? "active" : ""}`}
            onClick={() => activateTab(LIBRARY_TAB)}
            type="button"
            title="文献库"
          >
            <Database size={20} />
            <span>文献库</span>
          </button>
          <button
            className={`sidebar-nav-item ${activeTab.kind === "discovery" ? "active" : ""}`}
            onClick={() => activateTab(DISCOVERY_TAB)}
            type="button"
            title="发现"
          >
            <Search size={20} />
            <span>发现</span>
          </button>
        </nav>
        <div className="sidebar-footer">
          <button
            className={`sidebar-nav-item ${agentOpen ? "active" : ""}`}
            data-tour-id="sidebar-agent"
            onClick={() => setAgentOpen((prev) => !prev)}
            type="button"
            title="AI 助手 (Ctrl/Cmd + J)"
          >
            {agentStreaming ? <Loader2 size={20} className="spin" /> : <Sparkles size={20} />}
            <span>AI 助手</span>
            {agentPendingActions > 0 && (
              <small className="sidebar-nav-badge" title={`${agentPendingActions} 条待确认操作`}>
                {agentPendingActions}
              </small>
            )}
          </button>
          <button
            className="sidebar-nav-item"
            data-tour-id="sidebar-settings"
            onClick={() => setSettingsOpen(true)}
            type="button"
            title="系统设置"
          >
            <SettingsIcon size={20} />
            <span>设置</span>
          </button>
        </div>
      </aside>

      <div className="app-shell app-shell-tabs" data-tour-id="workspace-shell">
      <header className="app-chrome-bar">
        <div className="app-chrome-left">
          <div className="chrome-brand-pill">
            <span>艾瑞德</span>
            {tabs.every((tab) => tab.kind !== "paper") && <small>本地精读工作台</small>}
          </div>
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
        <div className="chrome-stats" title="本地文献库概览">
          <span><b>{counts.total}</b> 篇</span>
          <span className="chrome-stats-dot">·</span>
          <span><b>{libraryCounts?.papersWithAvailableFiles ?? counts.withFiles}</b> 可读</span>
          <span className="chrome-stats-dot">·</span>
          <span><b>{counts.annotated}</b> 批注</span>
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
          <section className="library-home">
            <div className="library-hero" data-tour-id="library-hero">
              <div className="library-hero-title-group">
                <h1>文献库</h1>
                <span className="library-count-badge">{counts.total}</span>
              </div>
              <div className="library-hero-actions">
                <div className="add-literature-dropdown-container" data-tour-id="library-add">
                  <button
                    className={`add-literature-btn ${addLiteratureMenuOpen ? "active" : ""}`}
                    onClick={() => setAddLiteratureMenuOpen(!addLiteratureMenuOpen)}
                    type="button"
                  >
                    <FilePlus2 size={15} />
                    添加文献
                  </button>
                  {addLiteratureMenuOpen && (
                    <div className="add-literature-menu">
                      <button onClick={() => { setAddLiteratureMenuOpen(false); fileInput.current?.click(); }} type="button">
                        <FilePlus2 size={15} />
                        导入 PDF 文件
                      </button>
                      <button onClick={() => { setAddLiteratureMenuOpen(false); setLinkImportOpen(true); }} type="button">
                        <Link2 size={15} />
                        导入链接/DOI/arXiv
                      </button>
                      <button onClick={() => { setAddLiteratureMenuOpen(false); metadataInput.current?.click(); }} type="button">
                        <Database size={15} />
                        导入 BibTeX/RIS 元数据
                      </button>
                      <div className="dropdown-divider"></div>
                      <button onClick={() => { setAddLiteratureMenuOpen(false); syncZotero().catch((e) => setMessage(e.message)); }} disabled={busy} type="button">
                        <RefreshCw size={15} />
                        同步 Zotero 库
                      </button>
                      <button onClick={() => { setAddLiteratureMenuOpen(false); importMendeleyLocalFromLibrary().catch((e) => setMessage(e.message)); }} disabled={busy} type="button">
                        <Database size={15} />
                        导入 Mendeley 本地
                      </button>
                      <button onClick={() => { setAddLiteratureMenuOpen(false); syncMendeleyCloudFromLibrary().catch((e) => setMessage(e.message)); }} disabled={busy} type="button">
                        <RefreshCw size={15} />
                        同步 Mendeley 云端
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </div>

            <section className="library-controls-sheet" data-tour-id="library-filters">
              {libraryCounts && (
                <div className="library-segmented-row" data-tour-id="library-health">
                  <div className="health-segmented-track" role="tablist" aria-label="文献文件状态筛选">
                    <button
                      type="button"
                      className={fileFilter === "all" ? "active" : ""}
                      onClick={() => {
                        setFileFilter("all");
                        void refresh(undefined, { hasFile: "" });
                      }}
                    >
                      <span>全部</span>
                      <span className="health-seg-count">{libraryCounts.totalPapers}</span>
                    </button>
                    <button
                      type="button"
                      className={fileFilter === "available" ? "active" : ""}
                      onClick={() => {
                        setFileFilter("available");
                        void refresh(undefined, { hasFile: "available" });
                      }}
                    >
                      <span>可阅读</span>
                      <span className="health-seg-count">{libraryCounts.papersWithAvailableFiles}</span>
                    </button>
                    <button
                      type="button"
                      className={fileFilter === "remote" ? "active" : ""}
                      onClick={() => {
                        setFileFilter("remote");
                        void refresh(undefined, { hasFile: "remote" });
                      }}
                    >
                      <span>云端未下载</span>
                      <span className="health-seg-count">{libraryCounts.papersWithRemoteFiles}</span>
                    </button>
                    <button
                      type="button"
                      className={fileFilter === "without" ? "active" : ""}
                      onClick={() => {
                        setFileFilter("without");
                        void refresh(undefined, { hasFile: "without" });
                      }}
                    >
                      <span>无 PDF</span>
                      <span className="health-seg-count">{libraryCounts.papersWithoutFiles}</span>
                    </button>
                    <button
                      type="button"
                      className={`${fileFilter === "missing" ? "active" : ""}${libraryCounts.papersWithMissingFiles > 0 ? " has-alert" : ""}`}
                      onClick={() => {
                        setFileFilter("missing");
                        void refresh(undefined, { hasFile: "missing" });
                      }}
                    >
                      <span>文件丢失</span>
                      <span className="health-seg-count">{libraryCounts.papersWithMissingFiles}</span>
                    </button>
                  </div>
                  {activeFilters && (
                    <button className="text-button" type="button" onClick={() => clearFilters().catch((error) => setMessage(error.message))}>
                      <X size={13} />
                      清空筛选
                    </button>
                  )}
                </div>
              )}

              <div className="library-filter-row">
                <label className="search-box">
                  <Search size={15} />
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") void applyFilters();
                    }}
                    placeholder="搜索标题、作者、摘要"
                  />
                </label>
                <div className="library-inline-selects">
                  <select
                    className="source-filter"
                    value={sourceFilter}
                    onChange={(event) => {
                      const next = event.target.value;
                      setSourceFilter(next);
                      void refresh(undefined, { source: next });
                    }}
                    aria-label="按来源筛选"
                    title="按来源筛选"
                  >
                    <option value="">全部来源</option>
                    <option value="zotero">Zotero</option>
                    <option value="mendeley-local">Mendeley 本地</option>
                    <option value="mendeley-api">Mendeley 官方</option>
                    <option value="local">本地 PDF</option>
                    <option value="metadata">元数据</option>
                  </select>
                  <select
                    className="source-filter"
                    value={statusFilter}
                    onChange={(event) => {
                      const next = event.target.value;
                      setStatusFilter(next);
                      void refresh(undefined, { readStatus: next });
                    }}
                    aria-label="按阅读状态筛选"
                    title="按阅读状态筛选"
                  >
                    <option value="">全部状态</option>
                    {READ_STATUS_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                  <select
                    className="source-filter"
                    value={yearFilter}
                    onChange={(event) => {
                      const next = event.target.value;
                      setYearFilter(next);
                      void refresh(undefined, { year: next });
                    }}
                    aria-label="按年份筛选"
                    title="按年份筛选"
                  >
                    <option value="">全部年份</option>
                    {(facets?.years ?? []).map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.value} ({option.count})
                      </option>
                    ))}
                  </select>
                  <button className="text-button filter-more-button" type="button" onClick={() => setFiltersExpanded((value) => !value)}>
                    {filtersExpanded ? "收起" : "集合 / 标签"}
                    {filtersExpanded ? <ChevronLeft size={13} /> : <ChevronRight size={13} />}
                  </button>
                </div>
              </div>

              {filtersExpanded && (
                <div className="library-advanced-filters">
                  <label>
                    <span>集合</span>
                    <select
                      className="source-filter"
                      value={collectionFilter}
                      onChange={(event) => {
                        const next = event.target.value;
                        setCollectionFilter(next);
                        void refresh(undefined, { collection: next });
                      }}
                      title="按集合筛选"
                    >
                      <option value="">全部集合</option>
                      {(facets?.collections ?? []).map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.value} ({option.count})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span>标签</span>
                    <select
                      className="source-filter"
                      value={tagFilter}
                      onChange={(event) => {
                        const next = event.target.value;
                        setTagFilter(next);
                        void refresh(undefined, { tag: next });
                      }}
                      title="按标签筛选"
                    >
                      <option value="">全部标签</option>
                      {(facets?.tags ?? []).map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.value} ({option.count})
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              )}

              {activeFilters && (
                <div className="filter-chip-row">
                  {query && <span>关键词：{query}</span>}
                  {fileFilter !== "all" && <span>文件：{fileFilterLabel(fileFilter)}</span>}
                  {sourceFilter && <span>来源：{sourceLabel(sourceFilter)}</span>}
                  {statusFilter && <span>状态：{readStatusLabel(statusFilter)}</span>}
                  {yearFilter && <span>年份：{yearFilter}</span>}
                  {tagFilter && <span>标签：{tagFilter}</span>}
                  {collectionFilter && <span>集合：{collectionFilter}</span>}
                </div>
              )}
            </section>

            {batchMetadataResult && (
              <section className="library-panel batch-metadata-result">
                <div className="section-heading">
                  <span>批量补全结果</span>
                  <button className="text-button" onClick={() => setBatchMetadataResult(null)} type="button">
                    <X size={13} />
                    关闭
                  </button>
                </div>
                <div className="batch-result-metrics">
                  <span>
                    <strong>{batchMetadataResult.total}</strong>
                    总计
                  </span>
                  <span className="ok">
                    <strong>{batchMetadataResult.updated}</strong>
                    已更新
                  </span>
                  <span>
                    <strong>{batchMetadataResult.skipped}</strong>
                    已跳过
                  </span>
                  <span className={batchMetadataResult.failed > 0 ? "danger" : ""}>
                    <strong>{batchMetadataResult.failed}</strong>
                    失败
                  </span>
                </div>
                <div className="batch-result-list">
                  {batchMetadataResult.items.map((item) => (
                    <article className={`batch-result-item ${batchMetadataStatusClass(item.status)}`} key={`${item.paperId}-${item.status}`}>
                      <div className="batch-result-main">
                        <strong>{item.title || `文献 #${item.paperId}`}</strong>
                        <span>{batchMetadataStatusLabel(item.status)}</span>
                      </div>
                      <p>
                        {item.status === "updated" && item.appliedFields.length > 0
                          ? `写入字段：${item.appliedFields.map(metadataFieldLabel).join("、")}`
                          : item.status === "failed"
                            ? item.error || "补全失败"
                            : "没有可安全写入的新字段。"}
                      </p>
                      <small>
                        {item.source ? metadataSourceLabel(item.source) : "自动源"} · {item.matchedBy ? metadataMatchedByLabel(item.matchedBy) : "未匹配"}
                        {typeof item.confidence === "number" ? ` · 置信度 ${Math.round(item.confidence * 100)}%` : ""}
                      </small>
                    </article>
                  ))}
                </div>
              </section>
            )}

	            <section className="library-panel library-results" data-tour-id="library-results">
              <div className="section-heading">
                <span>文献列表</span>
                <div className="section-heading-actions citation-export-actions">
                  <small>{papers.length} 条</small>
                  
                  <button className="text-button text-link-button" onClick={() => enrichVisibleMetadataBatch().catch((error) => setMessage(error.message))} disabled={busy || papers.length === 0} type="button" title="补全当前列表前 20 篇的空缺元数据">
                    <Sparkles size={13} />
                    批量补全
                  </button>
                  
                  <span className="actions-divider">|</span>

                  <a className="text-link" href={api.bibtexUrl()} target="_blank" rel="noreferrer">
                    <Download size={13} />
                    BibTeX
                  </a>
                  <a className="text-link" href={api.risUrl()} target="_blank" rel="noreferrer">RIS</a>
                  <a className="text-link" href={api.cslJsonUrl()} target="_blank" rel="noreferrer">CSL JSON</a>
                </div>
              </div>
              <div className="paper-list">
                {papers.length === 0 ? (
                  <div className="paper-list-empty">
                    <FileText size={22} />
                    <span>没有匹配的文献</span>
                  </div>
                ) : (
                  papers.map((paper) => {
                    const fileCount = paperFileCount(paper);
                    const availableFileCount = paperAvailableFileCount(paper);
                    const annotationCount = paperAnnotationCount(paper);
                    const remoteFileCount = paper.remote_file_count ?? 0;
                    const missingFileCount = paper.missing_file_count ?? 0;
                    const showRemoteDownload = remoteFileCount > 0 && availableFileCount === 0;
                    const fileIndicatorText = showRemoteDownload
                      ? `${remoteFileCount} 云端未下载`
                      : availableFileCount > 0
                        ? `${availableFileCount} PDF`
                        : missingFileCount > 0
                          ? `${missingFileCount} 文件丢失`
                          : fileCount > 0
                            ? `${fileCount} 文件`
                            : "无 PDF";
                    return (
                      <article key={paper.id} className={`paper-card ${selected?.id === paper.id ? "active" : ""} ${fileCount === 0 ? "no-file" : ""}`}>
                        <button
                          className="paper-card-main"
                          type="button"
                          onClick={() => {
                            if (fileCount === 0) {
                              setMessage("这条文献当前没有关联 PDF。可以在阅读页直接关联 PDF 后继续阅读。");
                            }
                            openPaper(paper.id, paper.title).catch((error) => setMessage(error.message));
                          }}
                        >
                          <span className="paper-title">{paper.title || "未命名论文"}</span>
                          <span className="paper-meta">
                            {authorsSummary(paper.authors)} · {paper.year || "未知年份"}
                          </span>
                          <span className="paper-card-footer">
                            <span className={`source-pill source-${paper.source.replace(/[^a-z0-9-]/gi, "-")}`}>{sourceLabel(paper.source)}</span>
                            <span className={`status-pill status-${paper.read_status}`}>{readStatusLabel(paper.read_status)}</span>
                            <span className="paper-tags">{paper.tags.slice(0, 2).join(" / ") || paper.collections.slice(0, 1).join(" / ") || "未分类"}</span>
                          </span>
                        </button>
                        <span className="paper-indicators">
                          <span className="paper-indicator-metric">
                            <FileText size={12} />
                            {fileIndicatorText}
                          </span>
                          <span className="paper-indicator-metric">
                            <Highlighter size={12} />
                            {annotationCount} 批注
                          </span>
                          <span className="paper-card-actions">
                            {showRemoteDownload && (
                              <button
                                className="paper-inline-action"
                                type="button"
                                disabled={busy}
                                title="下载 Mendeley 云端 PDF 到本地"
                                onClick={() => downloadMendeleyPdfFromLibrary(paper).catch((error) => setMessage(error.message))}
                              >
                                <CloudDownload size={12} />
                                下载 PDF
                              </button>
                            )}
                            <button
                              className="paper-inline-action danger"
                              type="button"
                              title="从本地库删除文献"
                              onClick={() => deletePaperFromLibrary(paper).catch((error) => setMessage(error.message))}
                            >
                              <Trash2 size={12} />
                              删除
                            </button>
                          </span>
                        </span>
                      </article>
                    );
                  })
                )}
              </div>
            </section>
          </section>
        ) : activeTab.kind === "discovery" ? (
          <section className="discovery-home">
            <div className="library-hero discovery-hero">
              <div>
                <p className="eyebrow">Discovery</p>
                <h1>外部文献发现</h1>
                <p>在外部文献数据库中追踪最新发表或按方向搜索，并将元数据与 PDF 批量导入本地文献库。</p>
              </div>
              <div className="library-stats">
                <div>
                  <strong>{discoveryPoolItems.length}</strong>
                  <span>候选论文</span>
                </div>
              </div>
            </div>

            <section className="library-panel discovery-panel">
              <div className="section-heading">
                <span>外部论文发现</span>
                <small>arXiv / OpenAlex / Semantic Scholar / Crossref</small>
              </div>
              <div className="discovery-profile-panel" data-tour-id="discovery-profile">
                <div className="discovery-profile-row">
                  <label>
                    <span>研究方向</span>
                    <select
                      className="source-filter"
                      value={selectedDiscoveryProfileId ?? ""}
                      onChange={(event) => {
                        const profile = discoveryProfiles.find((item) => item.id === Number(event.target.value));
                        if (profile) applyDiscoveryProfile(profile);
                      }}
                    >
                      <option value="">选择已保存方向</option>
                      {discoveryProfiles.map((profile) => (
                        <option key={profile.id} value={profile.id}>
                          {profile.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span>方向名称</span>
                    <input value={discoveryProfileName} onChange={(event) => setDiscoveryProfileName(event.target.value)} placeholder="例如 LLM Agent / RAG" />
                  </label>
                  <div className="discovery-profile-actions">
                    <button className="secondary-action" type="button" onClick={() => saveCurrentDiscoveryProfile().catch((error) => setMessage(error.message))} disabled={busy}>
                      <Save size={14} />
                      保存当前条件
                    </button>
                    <button className="text-button" type="button" onClick={() => updateCurrentDiscoveryProfile().catch((error) => setMessage(error.message))} disabled={busy || !selectedDiscoveryProfile}>
                      更新
                    </button>
                    <button className="text-button" type="button" onClick={() => deleteCurrentDiscoveryProfile().catch((error) => setMessage(error.message))} disabled={busy || !selectedDiscoveryProfile}>
                      删除
                    </button>
                    <button className="primary-action" type="button" onClick={() => refreshCurrentDiscoveryProfile().catch((error) => setMessage(error.message))} disabled={busy || !selectedDiscoveryProfile}>
                      <RefreshCw size={14} />
                      刷新最新
                    </button>
                  </div>
                </div>
                {selectedDiscoveryProfile && (
                  <div className="discovery-profile-meta">
                    <span>{selectedDiscoveryProfile.source === "arxiv" ? "arXiv 最新追踪" : discoverySourceLabel(selectedDiscoveryProfile.source)}</span>
                    {selectedDiscoveryProfile.arxivCategory && <span>{selectedDiscoveryProfile.arxivCategory}</span>}
                    {selectedDiscoveryProfile.lastRefreshedAt && <span>上次刷新 {dateTimeLabel(selectedDiscoveryProfile.lastRefreshedAt)}</span>}
                  </div>
                )}
              </div>
              <div className="discovery-search-row" data-tour-id="discovery-search">
                <label className="search-box">
                  <Search size={16} />
                  <input
                    value={discoveryQuery}
                    onChange={(event) => {
                      setDiscoveryQuery(event.target.value);
                      clearDiscoverySearchResult();
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") void runDiscoverySearch();
                    }}
                    placeholder="输入研究方向、关键词或论文标题"
                    title='arXiv 可使用原生检索语法，例如 ti:"object retrieval" AND cat:cs.CV，au:"Yann LeCun"，abs:retrieval ANDNOT ti:survey'
                  />
                </label>
                <select
                  className="source-filter"
                  value={discoverySource}
                  onChange={(event) => {
                    setDiscoverySource(event.target.value);
                    clearDiscoverySearchResult();
                  }}
                  title="选择外部检索来源"
                >
                  <option value="auto">全部来源</option>
                  <option value="arxiv">arXiv 最新</option>
                  <option value="openalex">OpenAlex</option>
                  <option value="semantic_scholar">Semantic Scholar</option>
                  <option value="crossref">Crossref</option>
                </select>
                <select
                  className="source-filter"
                  value={discoveryArxivCategory}
                  onChange={(event) => {
                    setDiscoveryArxivCategory(event.target.value);
                    clearDiscoverySearchResult();
                  }}
                  title="选择 arXiv 分类；可不输入关键词直接查看该分类最新论文"
                >
                  {ARXIV_CATEGORY_OPTIONS.map((option) => (
                    <option key={option.value || "all"} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <div className="discovery-year-range" title="按发表年份筛选外部候选">
                  <input
                    value={discoveryYearFrom}
                    onChange={(event) => {
                      setDiscoveryYearFrom(event.target.value.replace(/\D/g, "").slice(0, 4));
                      clearDiscoverySearchResult();
                    }}
                    placeholder="起始年"
                    inputMode="numeric"
                  />
                  <span>-</span>
                  <input
                    value={discoveryYearTo}
                    onChange={(event) => {
                      setDiscoveryYearTo(event.target.value.replace(/\D/g, "").slice(0, 4));
                      clearDiscoverySearchResult();
                    }}
                    placeholder="结束年"
                    inputMode="numeric"
                  />
                </div>
                <button
                  className="primary-action"
                  type="button"
                  onClick={() => runDiscoverySearch().catch((error) => setMessage(error.message))}
                  disabled={busy || (!(discoveryQuery || query).trim() && !(discoveryArxivCategory && (discoverySource === "auto" || discoverySource === "arxiv")))}
                >
                  <CloudDownload size={15} />
                  检索候选
                </button>
              </div>
              {(selectedDiscoveryProfile || discoveryPoolItems.length > 0) && (
                <div className="discovery-pool-panel">
                  <div className="discovery-pool-header">
                    <div>
                      <strong>候选论文池</strong>
                      <small>
                        {selectedDiscoveryProfile ? selectedDiscoveryProfile.name : "全部研究方向"} · 当前 {discoveryPoolItems.length} 篇
                        {discoveryRefreshResult ? ` · 本次新增 ${discoveryRefreshResult.newCount} 篇` : ""}
                      </small>
                    </div>
                    <button className="text-button" type="button" onClick={() => loadDiscoveryPool().catch((error) => setMessage(error.message))} disabled={busy || !selectedDiscoveryProfileId}>
                      <RefreshCw size={13} />
                      重载候选池
                    </button>
                  </div>
                  {discoveryRefreshResult && (
                    <div className="discovery-refresh-summary">
                      <span>刷新于 {dateTimeLabel(discoveryRefreshResult.refreshedAt)}</span>
                      <span>新增 {discoveryRefreshResult.newCount}</span>
                      <span>更新 {discoveryRefreshResult.updatedCount}</span>
                      <span>已见 {discoveryRefreshResult.seenCount}</span>
                      {discoveryRefreshResult.errors?.length ? <span className="danger">{discoveryRefreshResult.errors.length} 个来源失败</span> : null}
                    </div>
                  )}
                  <div className="discovery-pool-toolbar">
                    <div className="segmented-control">
                      {[
                        ["all", "全部"],
                        ["new", "新候选"],
                        ["saved", "已收藏"],
                        ["ignored", "已忽略"],
                        ["imported", "已导入"]
                      ].map(([value, label]) => (
                        <button className={discoveryPoolStatus === value ? "selected" : ""} key={value} type="button" onClick={() => setDiscoveryPoolStatus(value)}>
                          {label}
                        </button>
                      ))}
                    </div>
                    <span>已选 {selectedDiscoveryPoolIds.length} 篇</span>
                    <div className="discovery-pool-actions">
                      <button className="text-button" type="button" onClick={() => setSelectedDiscoveryPoolIds(discoveryPoolItems.filter((item) => item.status !== "imported").map((item) => item.id))}>
                        全选可导入
                      </button>
                      <button className="text-button" type="button" onClick={() => batchUpdateDiscoveryPool("saved").catch((error) => setMessage(error.message))} disabled={busy || selectedDiscoveryPoolIds.length === 0}>
                        收藏
                      </button>
                      <button className="text-button" type="button" onClick={() => batchUpdateDiscoveryPool("ignored").catch((error) => setMessage(error.message))} disabled={busy || selectedDiscoveryPoolIds.length === 0}>
                        忽略
                      </button>
                      <button className="text-button" type="button" onClick={() => exportDiscoveryCandidates(discoveryPoolItems, "markdown", "pool")} disabled={discoveryPoolItems.length === 0}>
                        <Download size={13} />
                        导出 MD
                      </button>
                      <button className="text-button" type="button" onClick={() => exportDiscoveryCandidates(discoveryPoolItems, "csv", "pool")} disabled={discoveryPoolItems.length === 0}>
                        <Download size={13} />
                        导出 CSV
                      </button>
                      <button className="secondary-action" type="button" onClick={() => importSelectedDiscoveryPoolCandidates().catch((error) => setMessage(error.message))} disabled={busy || selectedDiscoveryPoolIds.length === 0}>
                        <FilePlus2 size={14} />
                        导入
                      </button>
                      <button className="secondary-action" type="button" onClick={() => importSelectedDiscoveryPoolCandidates(true).catch((error) => setMessage(error.message))} disabled={busy || selectedDiscoveryPoolIds.length === 0 || selectedDiscoveryPoolWithPdf === 0}>
                        <Download size={14} />
                        导入+PDF
                      </button>
                    </div>
                  </div>
                  {discoveryPoolItems.length === 0 ? (
                    <div className="paper-list-empty">
                      <Search size={22} />
                      <span>{selectedDiscoveryProfile ? "候选池为空，点击“刷新最新”获取论文。" : "先保存一个研究方向，再刷新候选池。"}</span>
                    </div>
                  ) : (
                    <div className="discovery-pool-list">
                      {discoveryPoolItems.map((item) => (
                        <article className={`discovery-card discovery-pool-card status-${item.status}`} key={item.id}>
                          <label className="discovery-select" title="选择后可批量操作">
                            <input
                              type="checkbox"
                              checked={selectedDiscoveryPoolIds.includes(item.id)}
                              onChange={(event) =>
                                setSelectedDiscoveryPoolIds((current) =>
                                  event.target.checked ? Array.from(new Set([...current, item.id])) : current.filter((id) => id !== item.id)
                                )
                              }
                            />
                          </label>
                          <div className="discovery-card-main">
                            <div>
                              <span className={`discovery-status-pill status-${item.status}`}>{discoveryCandidateStatusLabel(item.status)}</span>
                              <span className="discovery-source">{discoverySourceLabel(item.source)}</span>
                              {item.isOpenAccess && <span className="discovery-badge">Open Access</span>}
                              {item.status === "new" && <span className="discovery-badge new">新</span>}
                            </div>
                            <h3>{item.title}</h3>
                            <p>{discoveryAuthorsPreview(item.authors)}</p>
                            <small>
                              {[
                                item.year,
                                item.venue,
                                item.submittedAt ? `提交 ${item.submittedAt.slice(0, 10)}` : "",
                                item.doi ? `DOI ${item.doi}` : "",
                                item.arxiv_id ? `arXiv ${item.arxiv_id}` : "",
                                item.categories?.length ? item.categories.slice(0, 3).join(", ") : "",
                                `首次 ${dateTimeLabel(item.firstSeenAt)}`,
                                `最近 ${dateTimeLabel(item.lastSeenAt)}`
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </small>
                            {item.comment && <p className="discovery-comment">arXiv comment：{item.comment}</p>}
                            {item.note && <p className="discovery-note">备注：{item.note}</p>}
                            {item.abstract && <p className="discovery-abstract">{item.abstract}</p>}
                          </div>
                          <div className="discovery-card-actions">
                            <div className="discovery-action-group">
                              {item.url && (
                                <a className="text-button" href={item.url} target="_blank" rel="noreferrer">
                                  <Link2 size={14} />
                                  来源
                                </a>
                              )}
                              {item.pdfUrl && (
                                <a className="text-button" href={item.pdfUrl} target="_blank" rel="noreferrer">
                                  <FileText size={14} />
                                  PDF
                                </a>
                              )}
                              <span className={`discovery-pdf-status status-${item.pdfCheck?.status ?? (item.pdfUrl ? "unchecked" : "missing")}`} title={item.pdfCheck?.message ?? (item.pdfUrl ? "尚未检查 PDF 可获得性" : "候选没有提供 PDF 链接")}>
                                {discoveryPdfCheckLabel(item.pdfCheck, Boolean(item.pdfUrl))}
                              </span>
                              <button className="text-button" type="button" onClick={() => checkDiscoveryCandidatePdf(item).catch((error) => setMessage(error.message))} disabled={busy}>
                                <FileCheck2 size={14} />
                                检查 PDF
                              </button>
                            </div>
                            <div className="discovery-action-group">
                              <button className="text-button" type="button" onClick={() => updateDiscoveryPoolItem(item, { status: item.status === "saved" ? "new" : "saved" }).catch((error) => setMessage(error.message))}>
                                {item.status === "saved" ? "取消收藏" : "收藏"}
                              </button>
                              <button className="text-button" type="button" onClick={() => updateDiscoveryPoolItem(item, { status: item.status === "ignored" ? "new" : "ignored" }).catch((error) => setMessage(error.message))}>
                                {item.status === "ignored" ? "恢复" : "忽略"}
                              </button>
                              <button
                                className="text-button"
                                type="button"
                                onClick={() => {
                                  const note = window.prompt("候选备注", item.note || "");
                                  if (note !== null) updateDiscoveryPoolItem(item, { note }).catch((error) => setMessage(error.message));
                                }}
                              >
                                备注
                              </button>
                            </div>
                            <div className="discovery-action-group primary-group">
                              {item.status === "imported" && item.paperId ? (
                                <button className="secondary-action" type="button" onClick={() => openPaper(item.paperId as number, item.title).catch((error) => setMessage(error.message))} disabled={busy}>
                                  <FileText size={14} />
                                  打开
                                </button>
                              ) : (
                                <>
                                  <button className="secondary-action" type="button" onClick={() => importDiscoveryCandidate(item).catch((error) => setMessage(error.message))} disabled={busy}>
                                    <FilePlus2 size={14} />
                                    导入
                                  </button>
                                  {item.pdfUrl && (
                                    <button className="primary-action" type="button" onClick={() => importDiscoveryCandidate(item, true).catch((error) => setMessage(error.message))} disabled={busy}>
                                      <Download size={14} />
                                      导入+PDF
                                    </button>
                                  )}
                                </>
                              )}
                            </div>
                          </div>
                        </article>
                      ))}
                    </div>
                  )}
                </div>
              )}
              {discoveryResult && (
                <div className="discovery-results">
                  <div className="discovery-summary">
                    <span>
                      “{discoveryResult.query}” · {discoveryResult.total} 篇候选 · {discoverySourceLabel(discoveryResult.source)}
                      {discoveryResult.arxivCategory ? ` · ${discoveryResult.arxivCategory}` : ""}
                    </span>
                    {discoveryResult.errors && discoveryResult.errors.length > 0 && <small>{discoveryResult.errors.length} 个来源暂不可用，已展示可用结果</small>}
                    <button className="text-button" type="button" onClick={clearDiscoverySearchResult}>
                      <X size={13} />
                      关闭结果
                    </button>
                  </div>
                  {discoveryResult.errors && discoveryResult.errors.length > 0 && (
                    <div className="discovery-error-list">
                      {discoveryResult.errors.map((error) => (
                        <span key={`${error.source}-${error.message}`}>
                          {discoverySourceLabel(error.source)}：{error.message}
                        </span>
                      ))}
                    </div>
                  )}
                  {discoveryResult.results.length > 0 && (
                    <div className="discovery-filter-toolbar">
                      <label>
                        <span>排序</span>
                        <select className="source-filter" value={discoverySort} onChange={(event) => setDiscoverySort(event.target.value as typeof discoverySort)}>
                          <option value="submitted-desc">最新提交优先</option>
                          <option value="relevance">相关性</option>
                          <option value="year-desc">年份优先</option>
                          <option value="citations-desc">引用优先</option>
                        </select>
                      </label>
                      <label className="inline-toggle">
                        <input type="checkbox" checked={discoveryOnlyOpenAccess} onChange={(event) => setDiscoveryOnlyOpenAccess(event.target.checked)} />
                        只看开放获取
                      </label>
                      <label className="inline-toggle">
                        <input type="checkbox" checked={discoveryOnlyWithPdf} onChange={(event) => setDiscoveryOnlyWithPdf(event.target.checked)} />
                        只看可下载 PDF
                      </label>
                      <label className="inline-toggle">
                        <input type="checkbox" checked={discoveryHideExisting} onChange={(event) => setDiscoveryHideExisting(event.target.checked)} />
                        隐藏已在库中
                      </label>
                      <small>
                        当前显示 {visibleDiscoveryCandidates.length} / {discoveryResult.results.length} 篇
                      </small>
                      <button className="text-button" type="button" onClick={() => exportDiscoveryCandidates(visibleDiscoveryCandidates, "markdown", "search")} disabled={visibleDiscoveryCandidates.length === 0}>
                        <Download size={13} />
                        导出 MD
                      </button>
                      <button className="text-button" type="button" onClick={() => exportDiscoveryCandidates(visibleDiscoveryCandidates, "csv", "search")} disabled={visibleDiscoveryCandidates.length === 0}>
                        <Download size={13} />
                        导出 CSV
                      </button>
                    </div>
                  )}
                  {visibleDiscoveryCandidates.length > 0 && (
                    <div className="discovery-batch-toolbar">
                      <span>
                        已选 {selectedDiscoveryKeys.length} 篇 · 可批量导入 {visibleDiscoveryCandidates.filter((item) => !item.existingPaperId).length} 篇新候选
                      </span>
                      <div>
                        <button
                          className="text-button"
                          type="button"
                          onClick={() => setSelectedDiscoveryKeys(visibleDiscoveryCandidates.filter((item) => !item.existingPaperId).map(discoveryCandidateKey))}
                        >
                          全选新候选
                        </button>
                        <button className="text-button" type="button" onClick={() => setSelectedDiscoveryKeys([])} disabled={selectedDiscoveryKeys.length === 0}>
                          清空
                        </button>
                        <button className="secondary-action" type="button" onClick={() => importSelectedDiscoveryCandidates().catch((error) => setMessage(error.message))} disabled={busy || selectedDiscoveryKeys.length === 0}>
                          <FilePlus2 size={14} />
                          导入已选
                        </button>
                        <button className="secondary-action" type="button" onClick={() => importSelectedDiscoveryCandidates(true).catch((error) => setMessage(error.message))} disabled={busy || selectedDiscoveryKeys.length === 0 || selectedDiscoveryStats.selectedWithPdf === 0}>
                          <Download size={14} />
                          导入+PDF
                        </button>
                      </div>
                    </div>
                  )}
                  {discoveryBatchResult && (
                    <div className="discovery-batch-result">
                      <div className="discovery-batch-result-header">
                        <span>批量结果：新建 {discoveryBatchResult.created}，已存在 {discoveryBatchResult.existing}，失败 {discoveryBatchResult.failed}</span>
                        <button className="text-button" type="button" onClick={() => setDiscoveryBatchResult(null)}>
                          <X size={13} />
                          关闭
                        </button>
                      </div>
                      <div className="discovery-batch-result-list">
                        {discoveryBatchResult.items.map((item, index) => (
                          <article className={`discovery-batch-result-item ${discoveryBatchStatusClass(item.status)}`} key={`${item.paperId ?? "failed"}-${index}-${item.title}`}>
                            <div className="discovery-batch-result-main">
                              <strong>{item.title || `候选论文 ${index + 1}`}</strong>
                              <span>{discoveryBatchStatusLabel(item.status)}</span>
                            </div>
                            <p>{discoveryBatchResultDetail(item)}</p>
                            <small>
                              {[item.source ? discoverySourceLabel(item.source) : "", item.downloadedFile ? discoveryDownloadedFileLabel(item.downloadedFile) : ""].filter(Boolean).join(" · ") || "未返回额外信息"}
                            </small>
                            {Boolean(item.downloadedFile?.sectionsCreated) && (
                              <span className="auto-section-badge">
                                <ListTree size={13} />
                                已自动解析 {item.downloadedFile?.sectionsCreated} 个章节
                              </span>
                            )}
                            {item.paperId && (
                              <button className="text-button discovery-batch-open" type="button" onClick={() => openPaper(item.paperId as number, item.title).catch((error) => setMessage(error.message))}>
                                <FileText size={14} />
                                打开
                              </button>
                            )}
                          </article>
                        ))}
                      </div>
                    </div>
                  )}
                  {visibleDiscoveryCandidates.length === 0 ? (
                    <div className="paper-list-empty">
                      <Search size={22} />
                      <span>{discoveryResult.results.length === 0 ? "没有找到外部候选论文" : "当前筛选条件下没有可显示候选"}</span>
                    </div>
                  ) : (
                    <div className="discovery-result-list">
                      {visibleDiscoveryCandidates.map((item, index) => (
                        <article className="discovery-card" key={`${item.source}-${item.externalId ?? item.doi ?? item.title}-${index}`}>
                          <label className="discovery-select" title={item.existingPaperId ? "该候选已在本地库中" : "选择后可批量导入"}>
                            <input
                              type="checkbox"
                              checked={selectedDiscoveryKeys.includes(discoveryCandidateKey(item))}
                              disabled={Boolean(item.existingPaperId)}
                              onChange={(event) => {
                                const key = discoveryCandidateKey(item);
                                setSelectedDiscoveryKeys((current) =>
                                  event.target.checked ? Array.from(new Set([...current, key])) : current.filter((value) => value !== key)
                                );
                              }}
                            />
                          </label>
                          <div className="discovery-card-main">
                            <div>
                              <span className="discovery-source">{discoverySourceLabel(item.source)}</span>
                              {item.isOpenAccess && <span className="discovery-badge">Open Access</span>}
                              {item.existingPaperId && <span className="discovery-badge existing">已在库中</span>}
                            </div>
                            <h3>{item.title}</h3>
                            <p>{discoveryAuthorsPreview(item.authors)}</p>
                            <small>
                              {[
                                item.year,
                                item.venue,
                                item.submittedAt ? `提交 ${item.submittedAt.slice(0, 10)}` : "",
                                item.doi ? `DOI ${item.doi}` : "",
                                item.arxiv_id ? `arXiv ${item.arxiv_id}` : "",
                                typeof item.citationCount === "number" ? `${item.citationCount} citations` : "",
                                item.categories?.length ? item.categories.slice(0, 3).join(", ") : ""
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </small>
                            {item.comment && <p className="discovery-comment">arXiv comment：{item.comment}</p>}
                            {item.abstract && <p className="discovery-abstract">{item.abstract}</p>}
                          </div>
                          <div className="discovery-card-actions">
                            <div className="discovery-action-group">
                              {item.url && (
                                <a className="text-button" href={item.url} target="_blank" rel="noreferrer">
                                  <Link2 size={14} />
                                  来源
                                </a>
                              )}
                              {item.pdfUrl && (
                                <a className="text-button" href={item.pdfUrl} target="_blank" rel="noreferrer">
                                  <FileText size={14} />
                                  PDF
                                </a>
                              )}
                              <span className={`discovery-pdf-status status-${item.pdfCheck?.status ?? (item.pdfUrl ? "unchecked" : "missing")}`} title={item.pdfCheck?.message ?? (item.pdfUrl ? "尚未检查 PDF 可获得性" : "候选没有提供 PDF 链接")}>
                                {discoveryPdfCheckLabel(item.pdfCheck, Boolean(item.pdfUrl))}
                              </span>
                              <button className="text-button" type="button" onClick={() => checkDiscoveryCandidatePdf(item).catch((error) => setMessage(error.message))} disabled={busy}>
                                <FileCheck2 size={14} />
                                检查 PDF
                              </button>
                            </div>
                            <div className="discovery-action-group primary-group">
                              <button
                                className="secondary-action"
                                type="button"
                                onClick={() =>
                                  item.existingPaperId
                                    ? openPaper(item.existingPaperId, item.existingPaperTitle || item.title).catch((error) => setMessage(error.message))
                                    : importDiscoveryCandidate(item).catch((error) => setMessage(error.message))
                                }
                                disabled={busy}
                              >
                                {item.existingPaperId ? <FileText size={14} /> : <FilePlus2 size={14} />}
                                {item.existingPaperId ? "打开" : "导入"}
                              </button>
                              {!item.existingPaperId && item.pdfUrl && (
                                <button
                                  className="primary-action"
                                  type="button"
                                  onClick={() => importDiscoveryCandidate(item, true).catch((error) => setMessage(error.message))}
                                  disabled={busy}
                                  title="导入元数据并把 PDF 下载到本机应用目录"
                                >
                                  <Download size={14} />
                                  导入+PDF
                                </button>
                              )}
                            </div>
                          </div>
                        </article>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

          </section>
        ) : activeTab.kind === "paper" && selected && selected.id === activeTab.paperId ? (
          <PaperWorkspace
            key={selected.id}
            knowledgeModeEnabled={knowledgeModeEnabled}
            paper={selected}
            navigationRequest={readerNavigationRequest?.paperId === selected.id ? readerNavigationRequest : null}
            onboardingStepId={activeOnboardingStep?.requiresPaper ? activeOnboardingStep.id : null}
            onRefresh={() => refresh(selected.id)}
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

      {message && (
        <div className="toast" role="status" aria-live="polite">
          <span>{message}</span>
          <button type="button" onClick={() => setMessage("")} title="关闭提示" aria-label="关闭提示">
            <X size={13} />
          </button>
        </div>
      )}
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
      </div>
      <AgentDrawer
        open={agentOpen}
        docked={agentDocked}
        width={agentWidth}
        knowledgeModeEnabled={knowledgeModeEnabled}
        activeScope={activeWorkspaceScope}
        liveReaderContext={liveReaderContext}
        liveLibraryContext={liveLibraryContext}
        askRequest={agentAskRequest}
        onClose={() => setAgentOpen(false)}
        onToggleDocked={() => setAgentDocked((prev) => !prev)}
        onResizeWidth={setAgentWidth}
        onStreamingChange={setAgentStreaming}
        onPendingActionsChange={setAgentPendingActions}
        onCitationClick={(cit) => void handleAgentCitationClick(cit)}
        onActionApplied={handleAgentActionApplied}
        setMessage={setMessage}
      />
      <AgentFloatingLauncher
        open={agentOpen}
        streaming={agentStreaming}
        pendingActionCount={agentPendingActions}
        onToggle={() => setAgentOpen((prev) => !prev)}
      />
    </div>
  );
}
