import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import {
  ArrowLeft,
  Bookmark,
  Camera,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Columns2,
  Copy,
  Download,
  FileCheck2,
  FileText,
  Hand,
  Highlighter,
  History,
  ListTree,
  Loader2,
  Maximize2,
  Minimize2,
  MoreHorizontal,
  MousePointer2,
  Palette,
  PanelRight,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Send,
  Sparkles,
  Trash2,
  Wand2,
  X,
  ZoomIn,
  ZoomOut
} from "lucide-react";
import { api } from "../api";
import { ANNOTATION_COLORS, READ_STATUS_OPTIONS } from "../constants";
import type {
  MetadataCandidateResult,
  Paper,
  PaperContextSearchItem,
  PaperContextSearchResult,
  PaperKnowledgeStatus,
  PaperQuestionAnswer,
  PaperSectionsResult,
  ReadingReportVersion,
  ReportPromptPreview
} from "../types";
import type {
  AnnotationDraft,
  LocalAnnotationPosition,
  PdfBookmark,
  PdfPageLayout,
  PdfReaderTheme,
  PdfSpreadMode,
  PdfViewMode,
  QaHistoryEntry,
  ReaderNavigationRequest,
  ReportLocalDraft
} from "../ui-types";
import {
  DEFAULT_BRIDGE_STATE,
  EmbedPdfBridgeSync,
  EmbedPdfSessionProvider,
  EmbedPdfStage,
  EmbedPdfThumbnailList,
  NOOP_ACTIONS,
  type EmbedPdfBridgeState,
  type EmbedPdfSessionActions
} from "./pdf/EmbedPdfReader";
import { normalizeSpreadMode, type AnnotationPositionResolution } from "./pdf/embedpdf-helpers";
import { MarkdownContent } from "./MarkdownContent";
import { useConfirm } from "./ConfirmDialog";
import type { AgentAskRequest, AgentReportSyncEvent, LiveReaderContext } from "./agent/WorkspaceAgentContext";
import {
  annotationPageNumber,
  annotationsForFile,
  authorsFromText,
  autoKnowledgeLabel,
  buildPdfNavigationPages,
  chooseReaderFileId,
  clampPdfPage,
  clampPdfScale,
  clearQaHistoryStorage,
  clearReportLocalDraft,
  countTextMatches,
  discoveryDownloadedFileLabel,
  downloadTextFile,
  escapeHtml,
  fileDisplayName,
  formatBookmarkTime,
  formatDateTime,
  getReportQuality,
  getReportReadiness,
  isEditableKeyboardTarget,
  isMendeleyRemoteFile,
  knowledgeChunkTypeLabel,
  metadataFieldLabel,
  metadataMatchedByLabel,
  metadataSourceLabel,
  metadataValuePreview,
  namesFromText,
  normalizePdfRotation,
  paperAnnotationCount,
  paperKnowledgeStatusLabel,
  paperToDraft,
  parsedPdfPages,
  pdfBookmarksForFile,
  pdfTextSearchMatches,
  pdfZoomLabel,
  readPdfReaderState,
  readQaHistory,
  readReportLocalDraft,
  readStatusLabel,
  reportProviderLabel,
  reportVersionReasonLabel,
  safeExportName,
  sectionPageLabel,
  sectionPreview,
  singleLine,
  sourceLabel,
  updatePdfReaderState,
  writeQaHistory,
  writeReportLocalDraft,
  readerPageForFile
} from "../lib/utils";

export function PaperWorkspace({
  paper,
  downloadingFileIds = [],
  navigationRequest,
  onboardingStepId,
  leftAiOpen = false,
  onToggleLeftAi,
  onDownloadMendeleyFile,
  onRefresh,
  setMessage,
  onReaderContextChange,
  onAskAgent,
  agentReportSyncEvent
}: {
  paper: Paper;
  downloadingFileIds?: number[];
  navigationRequest?: ReaderNavigationRequest | null;
  onboardingStepId?: string | null;
  leftAiOpen?: boolean;
  onToggleLeftAi?: () => void;
  onDownloadMendeleyFile?: (fileId: number, fileName?: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  setMessage: (value: string) => void;
  onReaderContextChange?: (context: LiveReaderContext | null) => void;
  onAskAgent?: (request: Omit<AgentAskRequest, "id">) => void;
  agentReportSyncEvent?: AgentReportSyncEvent | null;
}) {
  const files = paper.files ?? [];
  const fileIds = files.map((file) => file.id).join("|");
  const initialReaderState = useMemo(() => readPdfReaderState(paper.id), [paper.id]);
  const initialFileId = chooseReaderFileId(files, initialReaderState.fileId);
  const initialFile = files.find((file) => file.id === initialFileId) ?? files[0];
  const [selectedFileId, setSelectedFileId] = useState<number | null>(initialFileId);
  const activeFile = files.find((file) => file.id === selectedFileId) ?? files[0];
  const attachFileInput = useRef<HTMLInputElement>(null);
  const pdfSearchInputRef = useRef<HTMLInputElement>(null);
  const toolbarRef = useRef<HTMLDivElement>(null);
  const assistantPaneRef = useRef<HTMLElement>(null);
  const quickNoteInputRef = useRef<HTMLTextAreaElement>(null);
  const pdfActionsRef = useRef<EmbedPdfSessionActions>(NOOP_ACTIONS);
  const appliedNavigationRequestRef = useRef<number | null>(null);
  const appliedReportSyncRef = useRef<number | null>(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const [pdfSessionState, setPdfSessionState] = useState<EmbedPdfBridgeState>(DEFAULT_BRIDGE_STATE);
  const [page, setPage] = useState(() => clampPdfPage(readerPageForFile(initialReaderState, initialFileId) ?? initialReaderState.page ?? 1, initialFile?.page_count));
  const [pages, setPages] = useState<number | null>(activeFile?.page_count ?? null);
  const [scale, setScale] = useState(() => clampPdfScale(initialReaderState.scale));
  const [viewMode, setViewMode] = useState<PdfViewMode>(initialReaderState.viewMode ?? "auto");
  const [pageLayout, setPageLayout] = useState<PdfPageLayout>(initialReaderState.pageLayout ?? "continuous");
  const [spreadMode, setSpreadMode] = useState<PdfSpreadMode>(() => normalizeSpreadMode(initialReaderState.spreadMode));
  const [readerTheme, setReaderTheme] = useState<PdfReaderTheme>(initialReaderState.readerTheme ?? "light");
  const [pdfRotation, setPdfRotation] = useState(() => normalizePdfRotation(initialReaderState.rotation));
  const [pageInput, setPageInput] = useState("1");
  const [pdfSearchQuery, setPdfSearchQuery] = useState("");
  const [pdfSearchIndex, setPdfSearchIndex] = useState(0);
  const [pendingPageAfterFileSwitch, setPendingPageAfterFileSwitch] = useState<number | null>(null);
  const [selectedText, setSelectedText] = useState("");
  const [selectionPosition, setSelectionPosition] = useState<LocalAnnotationPosition | null>(null);
  const confirmDialog = useConfirm();
  const [note, setNote] = useState("");
  const [translation, setTranslation] = useState("");
  const [annotationColor, setAnnotationColor] = useState(ANNOTATION_COLORS[0]);
  const [qaQuestion, setQaQuestion] = useState("");
  const [qaUseSemanticEvidence, setQaUseSemanticEvidence] = useState(true);
  const [qaAnswer, setQaAnswer] = useState<PaperQuestionAnswer | null>(null);
  const [qaHistory, setQaHistory] = useState<QaHistoryEntry[]>(() => readQaHistory(paper.id));
  const [contextQuery, setContextQuery] = useState("");
  const [contextScope, setContextScope] = useState("all");
  const [contextResult, setContextResult] = useState<PaperContextSearchResult | null>(null);
  const [reportKind, setReportKind] = useState<"pre_read" | "reading_report">("pre_read");
  const [reportDraft, setReportDraft] = useState("");
  const [reportVersions, setReportVersions] = useState<ReadingReportVersion[]>([]);
  const [reportPreviewVersion, setReportPreviewVersion] = useState<ReadingReportVersion | null>(null);
  const [reportDraftPreviewOpen, setReportDraftPreviewOpen] = useState(false);
  const [reportSearchQuery, setReportSearchQuery] = useState("");
  const [reportLocalDraft, setReportLocalDraft] = useState<ReportLocalDraft | null>(null);
  const [promptPreview, setPromptPreview] = useState<ReportPromptPreview | null>(null);
  const [isEditingReport, setIsEditingReport] = useState(false);
  const [working, setWorking] = useState(false);
  // Keep independent AI calls from blocking each other while still preventing duplicate submissions in the same lane.
  const [translationWorking, setTranslationWorking] = useState(false);
  const [annotationWorking, setAnnotationWorking] = useState(false);
  const [qaWorking, setQaWorking] = useState(false);
  const [contextWorking, setContextWorking] = useState(false);
  const [knowledgeWorking, setKnowledgeWorking] = useState(false);
  const [reportWorking, setReportWorking] = useState(false);
  const [metaDraft, setMetaDraft] = useState(() => paperToDraft(paper));
  const [metadataCandidate, setMetadataCandidate] = useState<MetadataCandidateResult | null>(null);
  const [assistantView, setAssistantView] = useState<"metadata" | "annotations">(() =>
    (paper.annotations ?? []).length > 0 ? "annotations" : "metadata"
  );
  const [paperSections, setPaperSections] = useState<PaperSectionsResult | null>(null);
  const [paperKnowledgeStatus, setPaperKnowledgeStatus] = useState<PaperKnowledgeStatus | null>(null);
  const [paperKnowledgeLoading, setPaperKnowledgeLoading] = useState(false);
  const [assistantCollapsed, setAssistantCollapsed] = useState(() => localStorage.getItem("paper-agent.assistantCollapsed") === "true");
  const [readerFocusMode, setReaderFocusMode] = useState(() => localStorage.getItem("paper-agent.readerFocusMode") === "true");
  const [pdfNavigatorMode, setPdfNavigatorMode] = useState<"pages" | "thumbnails" | "outline" | "bookmarks" | "search" | "annotations">("pages");
  const [pdfNavigatorCollapsed, setPdfNavigatorCollapsed] = useState(() => localStorage.getItem("paper-agent.pdfNavigatorCollapsed") === "true");
  const [pdfBookmarksState, setPdfBookmarksState] = useState<{ fileId: number | null; items: PdfBookmark[] }>(() => ({
    fileId: initialFileId,
    items: pdfBookmarksForFile(initialReaderState, initialFileId)
  }));
  const [pdfRenderKey, setPdfRenderKey] = useState(0);
  const [editingAnnotationId, setEditingAnnotationId] = useState<number | null>(null);
  const [annotationDraft, setAnnotationDraft] = useState<AnnotationDraft | null>(null);
  const [annotationAlignments, setAnnotationAlignments] = useState<Record<number, AnnotationPositionResolution>>({});
  const [annotationSearchQuery, setAnnotationSearchQuery] = useState("");
  const [annotationColorFilter, setAnnotationColorFilter] = useState<string | null>(null);
  const [quickNoteText, setQuickNoteText] = useState("");
  const [navMenuOpen, setNavMenuOpen] = useState(false);
  const [searchResultsOpen, setSearchResultsOpen] = useState(false);
  const translationActionWorking = translationWorking || annotationWorking;

  // Report live reading context (paper, file, page, selected text, report kind) to the global Agent drawer.
  useEffect(() => {
    if (!onReaderContextChange) return;
    onReaderContextChange({
      paperId: paper.id,
      paperTitle: paper.title || `论文 #${paper.id}`,
      fileId: activeFile?.id ?? null,
      pageNumber: page,
      selectedText,
      activeReportKind: reportKind
    });
  }, [onReaderContextChange, paper.id, paper.title, activeFile?.id, page, selectedText, reportKind]);

  useEffect(() => {
    return () => {
      onReaderContextChange?.(null);
    };
  }, [onReaderContextChange]);

  useEffect(() => {
    setAnnotationAlignments({});
  }, [paper.id, activeFile?.id]);

  useEffect(() => {
    if (editingAnnotationId === null || assistantCollapsed || readerFocusMode || assistantView !== "annotations") {
      return;
    }
    const rafId = window.requestAnimationFrame(() => {
      const card =
        assistantPaneRef.current?.querySelector<HTMLElement>(".annotation-card.editing") ??
        document.querySelector<HTMLElement>(".annotation-card.editing");
      if (card && typeof card.scrollIntoView === "function") {
        card.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [assistantCollapsed, assistantView, editingAnnotationId, readerFocusMode]);

  // Apply Agent report edit events cleanly without clobbering unsaved draft edits.
  useEffect(() => {
    if (!agentReportSyncEvent || agentReportSyncEvent.paperId !== paper.id) return;
    if (appliedReportSyncRef.current === agentReportSyncEvent.id) return;
    appliedReportSyncRef.current = agentReportSyncEvent.id;
    setReportKind(agentReportSyncEvent.kind);
    setReportDraft((current) => {
      if (agentReportSyncEvent.mode === "replace" || !current.trim()) {
        return agentReportSyncEvent.content;
      }
      return `${current.trimEnd()}\n\n${agentReportSyncEvent.content}`;
    });
  }, [agentReportSyncEvent, paper.id]);
  const activeFileDownloading = Boolean(activeFile && downloadingFileIds.includes(activeFile.id));
  const readerBusy = working || activeFileDownloading || translationActionWorking || qaWorking || contextWorking || knowledgeWorking || reportWorking;
  const readerStatusText = readerBusy
    ? [
        activeFileDownloading ? "下载 PDF 中" : "",
        translationWorking ? "翻译中" : "",
        annotationWorking ? "批注处理中" : "",
        qaWorking ? "问答中" : "",
        contextWorking ? "检索中" : "",
        knowledgeWorking ? "知识处理中" : "",
        reportWorking ? "报告处理中" : "",
        working ? "处理中" : ""
      ]
        .filter(Boolean)
        .slice(0, 2)
        .join(" / ")
    : "待命";
  const [parseMenuOpen, setParseMenuOpen] = useState(false);
  const [fileMenuOpen, setFileMenuOpen] = useState(false);
  const [viewMenuOpen, setViewMenuOpen] = useState(false);
  const [toolbarSearchOpen, setToolbarSearchOpen] = useState(false);

  useEffect(() => {
    if (!onboardingStepId) {
      return;
    }
    setReaderFocusMode(false);
    setAssistantCollapsed(false);
    setNavMenuOpen(onboardingStepId === "reader-nav");
    if (onboardingStepId === "reader-nav") setPdfNavigatorMode("pages");
    if (onboardingStepId === "reader-detail") setAssistantView("metadata");
    if (onboardingStepId === "reader-notes" || onboardingStepId === "reader-selection") {
      setAssistantView("annotations");
    }
  }, [onboardingStepId]);

  useEffect(() => {
    function handleOutsidePointerDown(event: MouseEvent) {
      const target = event.target as Node | null;
      if (toolbarRef.current && target && !toolbarRef.current.contains(target)) {
        setNavMenuOpen(false);
        setViewMenuOpen(false);
        setParseMenuOpen(false);
        setSearchResultsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsidePointerDown);
    return () => document.removeEventListener("mousedown", handleOutsidePointerDown);
  }, []);

  const activeReport = paper.reports?.[reportKind]?.content ?? "";
  const currentReport = paper.reports?.[reportKind];
  const activeFileIsRemote = isMendeleyRemoteFile(activeFile);
  const fileUrl = useMemo(() => (activeFile && !activeFileIsRemote ? api.fileUrl(activeFile.id) : null), [activeFile?.id, activeFileIsRemote]);
  const parsedSearchMatches = useMemo(
    () => pdfTextSearchMatches(activeFile?.parsed_text || "", pdfSearchQuery),
    [activeFile?.parsed_text, pdfSearchQuery]
  );
  const pdfSearchMatches = pdfSessionState.ready && pdfSearchQuery.trim()
    ? pdfSessionState.searchMatches
    : parsedSearchMatches;
  const activePdfSearchIndex = pdfSessionState.ready && pdfSearchQuery.trim()
    ? (pdfSessionState.activeSearchHitIndex >= 0 ? pdfSessionState.activeSearchHitIndex : 0)
    : pdfSearchIndex;
  const activeFileAnnotations = useMemo(
    () => annotationsForFile(paper.annotations ?? [], activeFile?.id),
    [paper.annotations, activeFile?.id]
  );
  const pdfPageCount = Math.max(
    pages ?? 0,
    activeFile?.page_count ?? 0,
    ...pdfSearchMatches.map((match) => match.pageNumber),
    ...activeFileAnnotations.map((annotation) => annotationPageNumber(annotation) ?? 0),
    activeFile ? 1 : 0
  );
  const pdfNavigationPages = useMemo(
    () => buildPdfNavigationPages(pdfPageCount, activeFileAnnotations, pdfSearchMatches),
    [pdfPageCount, activeFileAnnotations, pdfSearchMatches]
  );
  const zoomLabel = pdfZoomLabel(viewMode, scale);
  const totalPages = pages ?? activeFile?.page_count ?? null;
  const readingProgressPercent = totalPages ? Math.min(100, Math.max(1, Math.round((page / totalPages) * 100))) : null;
  const pdfBookmarks = pdfBookmarksState.fileId === (activeFile?.id ?? null) ? pdfBookmarksState.items : [];
  const currentPageBookmark = pdfBookmarks.find((bookmark) => bookmark.page === page);
  const reportReadiness = useMemo(() => getReportReadiness(paper, reportKind), [paper, reportKind]);
  const reportDirty = reportDraft !== activeReport;
  const reportQuality = useMemo(() => getReportQuality(reportDraft, reportKind, paper), [paper, reportDraft, reportKind]);
  const reportSearchMatchCount = useMemo(() => countTextMatches(reportDraft, reportSearchQuery), [reportDraft, reportSearchQuery]);
  const paperEmbeddingStatus = paperKnowledgeStatus?.embedding ?? null;
  const paperChunkStatus = paperKnowledgeStatus?.chunk ?? null;
  const paperKnowledgeTone = paperKnowledgeStatus?.semanticReady ? "ok" : paperKnowledgeStatus?.ready ? "warning" : "muted";
  const paperKnowledgeLabel = paperKnowledgeStatus
    ? paperKnowledgeStatus.ready
      ? `知识块 ${paperChunkStatus?.chunks ?? 0} · 语义 ${paperEmbeddingStatus?.embedded ?? 0}/${paperEmbeddingStatus?.chunks ?? 0}`
      : "未进入知识库"
    : "知识库状态";
  const qaSemanticTone = paperKnowledgeStatus?.semanticReady ? "ok" : paperKnowledgeStatus?.canIndex ? "warning" : "muted";
  const qaSemanticStatusText = !paperKnowledgeStatus
    ? "正在读取当前论文知识库状态。"
    : paperKnowledgeStatus.semanticReady
      ? "本文语义证据已就绪，提问时会优先召回相似知识块。"
      : !paperKnowledgeStatus.ready
        ? "本文还没有知识块，请先解析 PDF 或刷新本文知识块。"
        : !paperKnowledgeStatus.embedding.configured
          ? "Embedding 未启用，当前问答会使用基础论文材料。"
          : `本文语义索引待更新：待处理 ${paperKnowledgeStatus.embedding.pending}，失败 ${paperKnowledgeStatus.embedding.failed}。`;

  useEffect(() => {
    const backup = readReportLocalDraft(paper.id, reportKind);
    setReportDraft(activeReport);
    setReportLocalDraft(backup && backup.content !== activeReport ? backup : null);
    setPromptPreview(null);
    setReportSearchQuery("");
    setReportDraftPreviewOpen(false);
    setIsEditingReport(false);
  }, [activeReport, reportKind, paper.id]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (reportDraft !== activeReport && reportDraft.trim()) {
        const backup = { content: reportDraft, savedAt: new Date().toISOString() };
        writeReportLocalDraft(paper.id, reportKind, backup);
        setReportLocalDraft(backup);
      }
    }, 500);
    return () => window.clearTimeout(timer);
  }, [activeReport, paper.id, reportDraft, reportKind]);

  useEffect(() => {
    setPaperSections(null);
  }, [paper.id]);

  useEffect(() => {
    setPaperKnowledgeStatus(null);
  }, [paper.id]);

  useEffect(() => {
    setQaQuestion("");
    setQaAnswer(null);
    setContextQuery("");
    setContextResult(null);
    setQaHistory(readQaHistory(paper.id));
  }, [paper.id]);

  useEffect(() => {
    const preferredFileId = chooseReaderFileId(files, selectedFileId);
    if (preferredFileId !== selectedFileId) {
      setSelectedFileId(preferredFileId);
      setPdfRenderKey((value) => value + 1);
    }
  }, [fileIds, selectedFileId]);

  useEffect(() => {
    if (pdfNavigatorMode !== "outline" || paperSections) {
      return;
    }
    api.listPaperSections(paper.id)
      .then(setPaperSections)
      .catch((error) => setMessage(error instanceof Error ? error.message : String(error)));
  }, [pdfNavigatorMode, paper.id, paperSections, setMessage]);

  useEffect(() => {
    localStorage.setItem("paper-agent.assistantCollapsed", String(assistantCollapsed));
  }, [assistantCollapsed]);

  useEffect(() => {
    localStorage.setItem("paper-agent.readerFocusMode", String(readerFocusMode));
  }, [readerFocusMode]);

  useEffect(() => {
    localStorage.setItem("paper-agent.pdfNavigatorCollapsed", String(pdfNavigatorCollapsed));
  }, [pdfNavigatorCollapsed]);

  useEffect(() => {
    setPageInput(String(page));
  }, [page]);

  function navigateToPage(targetPage: number, options: { scroll?: boolean; recordHistory?: boolean } = {}) {
    const maxPage = pages || activeFile?.page_count || targetPage;
    const next = Math.min(Math.max(targetPage, 1), Math.max(maxPage, 1));
    pdfActionsRef.current.goToPage(next, {
      behavior: options.scroll === false ? "instant" : "smooth",
      recordHistory: options.recordHistory
    });
    setPage(next);
    setPageInput(String(next));
  }

  function jumpToTypedPage() {
    const maxPage = pages || activeFile?.page_count || page;
    const parsed = Number.parseInt(pageInput, 10);
    if (!Number.isFinite(parsed)) {
      setPageInput(String(page));
      return;
    }
    const next = Math.min(Math.max(parsed, 1), Math.max(maxPage, 1));
    navigateToPage(next);
  }

  function previousPage() {
    if (pdfSessionState.ready) {
      pdfActionsRef.current.previousPage();
      return;
    }
    navigateToPage(page - 1);
  }

  function nextPage() {
    if (pdfSessionState.ready) {
      pdfActionsRef.current.nextPage();
      return;
    }
    navigateToPage(page + 1);
  }

  function changeCustomScale(next: number | ((value: number) => number)) {
    setViewMode("custom");
    setScale((value) => {
      const raw = typeof next === "function" ? next(value) : next;
      return clampPdfScale(Number(raw.toFixed(2)));
    });
  }

  function stepPdfZoom(direction: 1 | -1) {
    if (pdfSessionState.ready) {
      if (direction > 0) {
        pdfActionsRef.current.zoomIn();
      } else {
        pdfActionsRef.current.zoomOut();
      }
      return;
    }
    const current = viewMode === "custom" ? scale : viewMode === "fit-page" ? 0.9 : 1;
    const next = current + direction * (current >= 2 ? 0.5 : 0.25);
    changeCustomScale(next);
  }

  function applyPdfZoomOption(value: string) {
    if (pdfSessionState.ready) {
      pdfActionsRef.current.applyZoomOption(value);
    }
    if (value === "auto") {
      setViewMode("auto");
      return;
    }
    if (value === "fit-page") {
      setViewMode("fit-page");
      return;
    }
    if (value === "fit-width") {
      setViewMode("fit-width");
      return;
    }
    if (value === "actual") {
      changeCustomScale(1);
      return;
    }
    const parsed = Number(value);
    if (Number.isFinite(parsed)) {
      changeCustomScale(parsed);
    }
  }

  function rotatePdfClockwise() {
    setPdfRotation((value) => normalizePdfRotation(value + 90));
  }

  function focusPdfSearch() {
    setToolbarSearchOpen(true);
    setSearchResultsOpen(true);
    window.setTimeout(() => pdfSearchInputRef.current?.focus(), 0);
  }

  function jumpToPdfSearchMatch(nextIndex: number) {
    const query = pdfSearchQuery.trim();
    if (!query) {
      setMessage("请输入要搜索的 PDF 正文关键词。");
      return;
    }
    if (!pdfSessionState.ready && !activeFile?.parsed_text?.trim()) {
      setMessage("正在加载 PDF 或当前 PDF 尚未解析正文，请稍候或先点击“解析”。");
      return;
    }
    if (pdfSearchMatches.length === 0) {
      setMessage(
        pdfSessionState.ready && pdfSessionState.searchStatus === "searching"
          ? "正在 PDF 正文中检索关键词..."
          : "没有找到匹配的 PDF 正文片段。"
      );
      return;
    }
    const bounded = (nextIndex + pdfSearchMatches.length) % pdfSearchMatches.length;
    const match = pdfSearchMatches[bounded];
    if (pdfSessionState.ready && typeof match.hitIndex === "number") {
      pdfActionsRef.current.goToSearchHit(match.hitIndex);
    } else {
      setPdfSearchIndex(bounded);
      navigateToPage(match.pageNumber, { recordHistory: true });
    }
    setMessage(`已跳转到 PDF 正文匹配 ${bounded + 1} / ${pdfSearchMatches.length}`);
  }

  function jumpToPaperSection(section: PaperSectionsResult["sections"][number]) {
    if (!section.pageStart) {
      setMessage("该章节还没有可定位的页码。");
      return;
    }
    if (section.fileId && section.fileId !== activeFile?.id && files.some((file) => file.id === section.fileId)) {
      setSelectedFileId(section.fileId);
      setPendingPageAfterFileSwitch(section.pageStart);
      setMessage(`已切换到章节所在 PDF，准备跳转到第 ${section.pageStart} 页`);
      return;
    }
    navigateToPage(section.pageStart, { recordHistory: true });
    setMessage(`已跳转到“${section.title}” · 第 ${section.pageStart} 页`);
  }

  function togglePageBookmark() {
    if (!activeFile?.id) {
      setMessage("当前没有可收藏的 PDF 页面。");
      return;
    }
    const bookmark = pdfBookmarks.find((item) => item.page === page);
    if (bookmark) {
      setPdfBookmarksState({ fileId: activeFile.id, items: pdfBookmarks.filter((item) => item.id !== bookmark.id) });
      setMessage(`已取消第 ${page} 页书签`);
      return;
    }
    const nextBookmark: PdfBookmark = {
      id: `${activeFile.id}-${page}-${Date.now()}`,
      page,
      label: `第 ${page} 页`,
      createdAt: new Date().toISOString()
    };
    const nextItems = [...pdfBookmarks, nextBookmark].sort((left, right) => left.page - right.page || left.createdAt.localeCompare(right.createdAt));
    setPdfBookmarksState({ fileId: activeFile.id, items: nextItems });
    setMessage(`已收藏第 ${page} 页`);
  }

  function deleteBookmark(bookmarkId: string) {
    if (!activeFile?.id) {
      return;
    }
    setPdfBookmarksState({ fileId: activeFile.id, items: pdfBookmarks.filter((bookmark) => bookmark.id !== bookmarkId) });
  }

  useEffect(() => {
    let alive = true;
    api
      .listReportVersions(paper.id, reportKind)
      .then((versions) => {
        if (alive) {
          setReportVersions(versions);
        }
      })
      .catch((error) => {
        if (alive) {
          setReportVersions([]);
          setMessage(error instanceof Error ? error.message : String(error));
        }
      });
    return () => {
      alive = false;
    };
  }, [paper.id, reportKind, paper.reports?.[reportKind]?.updated_at, setMessage]);

  useEffect(() => {
    setMetaDraft(paperToDraft(paper));
  }, [paper]);

  useEffect(() => {
    const saved = readPdfReaderState(paper.id);
    const nextFileId = chooseReaderFileId(files, saved.fileId);
    const nextFile = files.find((file) => file.id === nextFileId) ?? files[0];
    const nextPage = clampPdfPage(readerPageForFile(saved, nextFileId) ?? saved.page ?? 1, nextFile?.page_count);
    setSelectedFileId(nextFileId);
    setPage(nextPage);
    setPageInput(String(nextPage));
    setPages(nextFile?.page_count ?? null);
    setScale(clampPdfScale(saved.scale));
    setViewMode(saved.viewMode ?? "fit-width");
    setPageLayout(saved.pageLayout ?? "single");
    setSpreadMode(normalizeSpreadMode(saved.spreadMode));
    setReaderTheme(saved.readerTheme ?? "light");
    setPdfRotation(normalizePdfRotation(saved.rotation));
    setPdfBookmarksState({ fileId: nextFileId, items: pdfBookmarksForFile(saved, nextFileId) });
  }, [paper.id]);

  useEffect(() => {
    setSelectedFileId((current) => {
      const saved = readPdfReaderState(paper.id);
      if (files.some((file) => file.id === current)) {
        return current;
      }
      return chooseReaderFileId(files, saved.fileId);
    });
  }, [paper.id, fileIds]);

  useEffect(() => {
    const saved = readPdfReaderState(paper.id);
    const restoredPage = readerPageForFile(saved, activeFile?.id) ?? saved.page ?? 1;
    const nextPage = clampPdfPage(pendingPageAfterFileSwitch ?? restoredPage, activeFile?.page_count);
    setPage(nextPage);
    setPageInput(String(nextPage));
    if (pendingPageAfterFileSwitch !== null) {
      setPendingPageAfterFileSwitch(null);
    }
    setPages(activeFile?.page_count ?? null);
    setPdfSessionState(DEFAULT_BRIDGE_STATE);
    setSelectedText("");
    setSelectionPosition(null);
    setTranslation("");
    setNote("");
    setPdfSearchQuery("");
    setPdfSearchIndex(0);
    setPdfBookmarksState({ fileId: activeFile?.id ?? null, items: pdfBookmarksForFile(saved, activeFile?.id) });
    setEditingAnnotationId(null);
    setAnnotationDraft(null);
    setMetadataCandidate(null);
  }, [paper.id, activeFile?.id]);

  useEffect(() => {
    const maxPage = pages ?? activeFile?.page_count;
    if (!maxPage) {
      return;
    }
    setPage((value) => clampPdfPage(value, maxPage));
  }, [activeFile?.id, activeFile?.page_count, pages]);

  useEffect(() => {
    if (!activeFile?.id) {
      return;
    }
    if (pdfBookmarksState.fileId !== activeFile.id) {
      return;
    }
    const maxPage = pages ?? activeFile.page_count;
    const currentPage = clampPdfPage(page, maxPage);
    updatePdfReaderState(paper.id, (current) => ({
      ...current,
      fileId: activeFile.id,
      page: currentPage,
      filePages: {
        ...(current.filePages ?? {}),
        [String(activeFile.id)]: currentPage
      },
      scale: clampPdfScale(scale),
      viewMode,
      pageLayout,
      spreadMode,
      readerTheme,
      rotation: pdfRotation,
      bookmarks: {
        ...(current.bookmarks ?? {}),
        [String(activeFile.id)]: pdfBookmarks
      }
    }));
  }, [paper.id, activeFile?.id, activeFile?.page_count, page, pages, scale, viewMode, pageLayout, spreadMode, readerTheme, pdfRotation, pdfBookmarks, pdfBookmarksState.fileId]);

  useEffect(() => {
    setPdfSearchIndex(0);
  }, [pdfSearchQuery, activeFile?.id]);

  useEffect(() => {
    if (pdfSearchIndex >= pdfSearchMatches.length) {
      setPdfSearchIndex(Math.max(0, pdfSearchMatches.length - 1));
    }
  }, [pdfSearchIndex, pdfSearchMatches.length]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (isEditableKeyboardTarget(event.target)) {
        return;
      }
      if (event.key === "Escape" && readerFocusMode) {
        event.preventDefault();
        setReaderFocusMode(false);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === "f") {
        event.preventDefault();
        setReaderFocusMode((value) => !value);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "f") {
        event.preventDefault();
        focusPdfSearch();
        return;
      }
      if ((event.ctrlKey || event.metaKey) && (event.key === "+" || event.key === "=")) {
        event.preventDefault();
        stepPdfZoom(1);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key === "-") {
        event.preventDefault();
        stepPdfZoom(-1);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key === "0") {
        event.preventDefault();
        applyPdfZoomOption("auto");
        return;
      }
      if (event.key === "ArrowLeft" || event.key === "PageUp") {
        event.preventDefault();
        previousPage();
        return;
      }
      if (event.key === "ArrowRight" || event.key === "PageDown") {
        event.preventDefault();
        nextPage();
        return;
      }
      if (event.key === "Escape") {
        pdfActionsRef.current.clearSelection();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [pages, pdfSessionState.ready, readerFocusMode, scale, viewMode]);

  const handlePdfZoomStateChange = useCallback((nextViewMode: PdfViewMode, nextScale: number) => {
    const clampedScale = clampPdfScale(nextScale);
    setViewMode((current) => (current === nextViewMode ? current : nextViewMode));
    setScale((current) => (Math.abs(current - clampedScale) < 0.005 ? current : clampedScale));
  }, []);

  const handlePdfSelectionCaptured = useCallback(
    (text: string, position: LocalAnnotationPosition | null, selectionPage: number) => {
      setSelectedText(text);
      setSelectionPosition(position);
      if (selectionPage !== page) {
        setPage(selectionPage);
      }
      setTranslation("");
    },
    [page]
  );

  function jumpToReference(number: string) {
    const parsedPages = parsedPdfPages(activeFile?.parsed_text ?? "");
    if (parsedPages.length === 0) {
      setMessage("当前 PDF 尚未解析正文，无法定位参考文献。请先点击工具栏的“解析 PDF”。");
      return;
    }
    const sections = paperSections?.sections ?? [];
    const referencesSection = sections.find((section) => /references?|bibliograph|参考文献/i.test(section.title ?? ""));
    const startPage = referencesSection?.pageStart ?? 1;
    const candidates = parsedPages.filter((entry) => entry.pageNumber >= startPage);
    const pool = candidates.length > 0 ? candidates : parsedPages;
    const pattern = new RegExp(`(?:^|\\n)\\s*(?:\\[${number}\\](?!\\d)|${number}\\.\\s+\\S)`);
    let hit = pool.find((entry) => pattern.test(entry.text));
    let viaFallback = false;
    if (!hit) {
      // 兜底：参考文献条目可能没有独立成行（或章节估算偏差），从文末往前找
      // 最后一次出现的 [N]。
      const loose = new RegExp(`\\[${number}\\](?!\\d)`);
      for (let index = parsedPages.length - 1; index >= 0; index -= 1) {
        if (loose.test(parsedPages[index].text)) {
          hit = parsedPages[index];
          viaFallback = true;
          break;
        }
      }
    }
    if (!hit) {
      setMessage(`未在参考文献中定位到第 ${number} 条。若这是较长论文，请点击工具栏的“解析 PDF”重新解析后再试。`);
      return;
    }
    navigateToPage(hit.pageNumber, { recordHistory: true });
    setMessage(
      viaFallback
        ? `已跳转到第 ${number} 条的最后出现位置（第 ${hit.pageNumber} 页）；若定位不准，请重新解析 PDF。`
        : `已跳转到参考文献第 ${number} 条（第 ${hit.pageNumber} 页）。`
    );
  }

  function jumpToAnnotation(annotation: NonNullable<Paper["annotations"]>[number]) {
    const isCurrentFileAnnotation = !annotation.file_id || annotation.file_id === activeFile?.id;
    const alignment = isCurrentFileAnnotation ? annotationAlignments[annotation.id] : undefined;
    const targetPage =
      alignment?.status === "reanchored" && alignment.pageNumber
        ? alignment.pageNumber
        : annotationPageNumber(annotation);
    if (!targetPage) {
      setMessage("这条批注没有页码信息。");
      return;
    }
    if (alignment?.status === "stale") {
      setMessage(`该批注原文本在当前 PDF 中未找到（原记录第 ${targetPage} 页），已隐藏错位高亮。`);
    }
    if (annotation.file_id && annotation.file_id !== activeFile?.id && files.some((file) => file.id === annotation.file_id)) {
      setPendingPageAfterFileSwitch(targetPage);
      setSelectedFileId(annotation.file_id);
      setPdfNavigatorMode("annotations");
      return;
    }
    navigateToPage(targetPage);
    setPdfNavigatorMode("annotations");
  }

  useEffect(() => {
    const request = navigationRequest;
    if (!request || request.paperId !== paper.id || appliedNavigationRequestRef.current === request.id) {
      return;
    }

    const targetFileId = typeof request.fileId === "number" && files.some((file) => file.id === request.fileId) ? request.fileId : null;
    const targetPage = typeof request.pageNumber === "number" && Number.isFinite(request.pageNumber) && request.pageNumber > 0 ? request.pageNumber : null;

    if (targetFileId && targetFileId !== activeFile?.id) {
      setSelectedFileId(targetFileId);
      if (targetPage) {
        setPendingPageAfterFileSwitch(targetPage);
      }
      return;
    }

    appliedNavigationRequestRef.current = request.id;
    setAssistantCollapsed(false);

    if (request.type === "section") {
      setPdfNavigatorMode("outline");
      setNavMenuOpen(true);
      if (!paperSections && paper.sections) {
        setPaperSections({ paperId: paper.id, total: paper.sections.length, sections: paper.sections });
      }
      if (targetPage) {
        navigateToPage(targetPage);
      }
      return;
    }

    if (request.type === "annotation") {
      setAssistantView("annotations");
      setPdfNavigatorMode("annotations");
      const annotation = (paper.annotations ?? []).find((item) => item.id === request.annotationId);
      if (annotation) {
        jumpToAnnotation(annotation);
        return;
      }
      if (targetPage) {
        navigateToPage(targetPage);
      }
      return;
    }

    if (request.type === "text") {
      const query = request.query?.trim() ?? "";
      if (query) {
        const matches = pdfTextSearchMatches(activeFile?.parsed_text || "", query);
        const nextSearchIndex = targetPage ? matches.findIndex((match) => match.pageNumber === targetPage) : 0;
        setPdfSearchQuery(query);
        setPdfSearchIndex(Math.max(0, nextSearchIndex));
        setToolbarSearchOpen(true);
        setSearchResultsOpen(true);
        if (!targetPage && matches[0]) {
          navigateToPage(matches[0].pageNumber);
          return;
        }
      }
      if (targetPage) {
        navigateToPage(targetPage);
      }
      return;
    }

    if (request.type === "report") {
      setAssistantView("annotations");
      return;
    }

    setAssistantView("metadata");
  }, [activeFile?.id, activeFile?.parsed_text, files, navigationRequest, paper.annotations, paper.id, paper.sections, paperSections, pages, pageLayout]);

  function beginEditAnnotation(annotation: NonNullable<Paper["annotations"]>[number]) {
    const isCurrentFileAnnotation = !annotation.file_id || annotation.file_id === activeFile?.id;
    const alignment = isCurrentFileAnnotation ? annotationAlignments[annotation.id] : undefined;
    const initialPage =
      alignment?.status === "reanchored" && alignment.pageNumber
        ? alignment.pageNumber
        : annotationPageNumber(annotation);
    setEditingAnnotationId(annotation.id);
    setAnnotationDraft({
      text: annotation.text ?? "",
      translation: annotation.translation ?? "",
      note: annotation.note ?? "",
      pageNumber: String(initialPage ?? ""),
      color: annotation.color ?? "#facc15"
    });
    setReaderFocusMode(false);
    setAssistantCollapsed(false);
    setAssistantView("annotations");
  }

  function cancelEditAnnotation() {
    setEditingAnnotationId(null);
    setAnnotationDraft(null);
  }

  async function saveEditedAnnotation() {
    if (annotationWorking) {
      return;
    }
    if (!editingAnnotationId || !annotationDraft) {
      return;
    }
    const text = annotationDraft.text.trim();
    if (!text) {
      setMessage("批注原文不能为空。");
      return;
    }
    const pageNumberText = annotationDraft.pageNumber.trim();
    const pageNumber = pageNumberText ? Number(pageNumberText) : null;
    if (pageNumber !== null && (!Number.isInteger(pageNumber) || pageNumber < 1)) {
      setMessage("页码必须是大于 0 的整数。");
      return;
    }
    const targetAnnotation = (paper.annotations ?? []).find((item) => item.id === editingAnnotationId);
    const isCurrentFileAnnotation =
      targetAnnotation && (!targetAnnotation.file_id || targetAnnotation.file_id === activeFile?.id);
    const alignment = isCurrentFileAnnotation ? annotationAlignments[editingAnnotationId] : undefined;
    const reanchoredPosition =
      alignment?.status === "reanchored" &&
      alignment.position &&
      targetAnnotation &&
      targetAnnotation.text.trim() === text
        ? alignment.position
        : undefined;
    setAnnotationWorking(true);
    try {
      await api.updateAnnotation(paper.id, editingAnnotationId, {
        text,
        translation: annotationDraft.translation.trim() || null,
        note: annotationDraft.note.trim() || null,
        pageNumber,
        color: annotationDraft.color || "#facc15",
        ...(reanchoredPosition ? { position: reanchoredPosition } : {})
      });
      cancelEditAnnotation();
      await onRefresh();
      setMessage("批注已更新");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setAnnotationWorking(false);
    }
  }

  async function deleteAnnotation(annotation: NonNullable<Paper["annotations"]>[number]) {
    if (annotationWorking) {
      return;
    }
    confirmDialog.ask(
      {
        title: "确认删除这条批注吗？",
        detail: "此操作只删除本软件里的记录，不会写回 Zotero/Mendeley。",
        confirmLabel: "删除",
        danger: true
      },
      async () => {
        setAnnotationWorking(true);
        try {
          await api.deleteAnnotation(paper.id, annotation.id);
          if (editingAnnotationId === annotation.id) {
            cancelEditAnnotation();
          }
          await onRefresh();
          setMessage("批注已删除");
        } catch (error) {
          setMessage(error instanceof Error ? error.message : String(error));
        } finally {
          setAnnotationWorking(false);
        }
      }
    );
  }

  async function quickUpdateAnnotationColor(annotation: NonNullable<Paper["annotations"]>[number], color: string) {
    if (annotationWorking) {
      return;
    }
    setAnnotationWorking(true);
    try {
      await api.updateAnnotation(paper.id, annotation.id, { color });
      await onRefresh();
      setMessage("批注高亮颜色已更新");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setAnnotationWorking(false);
    }
  }

  async function doTranslateSelection(textOverride?: string) {
    if (translationWorking) {
      return;
    }
    const targetText = (typeof textOverride === "string" ? textOverride : selectedText).trim();
    if (!targetText) {
      setMessage("请先在 PDF 中选中文本。");
      return;
    }
    if (targetText !== selectedText) {
      setSelectedText(targetText);
    }
    // 翻译结果在右侧论文面板顶部以轻量译文卡片展示。
    setAssistantCollapsed(false);
    setTranslationWorking(true);
    try {
      // 流式输出，译文逐字出现，避免等待整段翻译完成。
      let streamed = "";
      const result = await api.translateSelectionStream(paper.id, targetText, undefined, (delta) => {
        streamed += delta;
        setTranslation(streamed);
      });
      setTranslation(result.translation || streamed);
      setMessage("翻译完成，未保存为批注");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setTranslationWorking(false);
    }
  }

  async function saveSelectionAnnotation(options?: {
    text?: string;
    position?: LocalAnnotationPosition | null;
    pageNumber?: number;
    translation?: string;
    color?: string;
  }) {
    if (annotationWorking) {
      return false;
    }
    const text = (options?.text ?? selectedText).trim();
    if (!text) {
      setMessage("请先在 PDF 中选中文本。");
      return false;
    }
    const targetPage = options?.pageNumber ?? page;
    const targetPosition = options && "position" in options ? (options.position ?? null) : selectionPosition;
    setAnnotationWorking(true);
    try {
      const saved = await api.saveAnnotation(paper.id, {
        fileId: activeFile?.id,
        text,
        translation: options?.translation ?? (translation.trim() || null),
        note: note.trim() || null,
        pageNumber: targetPage,
        color: options?.color ?? annotationColor,
        position: targetPosition
      });
      await onRefresh();
      setAssistantView("annotations");
      setPdfNavigatorMode("annotations");
      setMessage(saved.merged ? "已更新同段文本的批注" : "批注已保存");
      return true;
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
      return false;
    } finally {
      setAnnotationWorking(false);
    }
  }

  async function doTranslateAndSave(options?: {
    text?: string;
    position?: LocalAnnotationPosition | null;
    pageNumber?: number;
  }) {
    if (translationWorking || annotationWorking) {
      return;
    }
    const text = (options?.text ?? selectedText).trim();
    if (!text) {
      setMessage("请先在 PDF 中选中文本。");
      return;
    }
    const targetPage = options?.pageNumber ?? page;
    const targetPosition = options && "position" in options ? (options.position ?? null) : selectionPosition;
    if (text !== selectedText) {
      setSelectedText(text);
    }
    if (targetPosition !== selectionPosition) {
      setSelectionPosition(targetPosition);
    }
    setTranslationWorking(true);
    setAnnotationWorking(true);
    try {
      // 流式翻译并实时显示，完成后自动保存为批注。
      let streamed = "";
      const result = await api.translateSelectionStream(paper.id, text, undefined, (delta) => {
        streamed += delta;
        setTranslation(streamed);
      });
      const finalTranslation = result.translation || streamed;
      setTranslation(finalTranslation);
      const saved = await api.saveAnnotation(paper.id, {
        fileId: activeFile?.id,
        text,
        translation: finalTranslation,
        note: note.trim() || null,
        pageNumber: targetPage,
        color: annotationColor,
        position: targetPosition
      });
      await onRefresh();
      setAssistantView("annotations");
      setPdfNavigatorMode("annotations");
      setMessage(saved.merged ? "翻译和批注已保存（已更新同段文本的批注）" : "翻译和批注已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setTranslationWorking(false);
      setAnnotationWorking(false);
    }
  }

  async function askCurrentPaper() {
    if (qaWorking) {
      return;
    }
    const question = qaQuestion.trim();
    if (!question) {
      setMessage("请输入要询问当前论文的问题。");
      return;
    }
    setQaWorking(true);
    try {
      const useSemanticEvidence = qaUseSemanticEvidence;
      const result = await api.askPaper(paper.id, question, useSemanticEvidence);
      setQaAnswer(result);
      const entry: QaHistoryEntry = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        paperId: paper.id,
        createdAt: new Date().toISOString(),
        question,
        useSemanticEvidence,
        answer: result
      };
      setQaHistory((current) => {
        const next = [entry, ...current.filter((item) => item.question !== question)].slice(0, 8);
        writeQaHistory(paper.id, next);
        return next;
      });
      const evidenceSuffix = result.semanticEvidence?.length ? `，引用 ${result.semanticEvidence.length} 条语义证据` : "";
      setMessage(`论文问答完成${evidenceSuffix}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setQaWorking(false);
    }
  }

  async function searchCurrentPaperContext() {
    if (contextWorking) {
      return;
    }
    const keyword = contextQuery.trim() || qaQuestion.trim() || selectedText.trim();
    if (!keyword) {
      setMessage("请输入当前论文资料检索关键词。");
      return;
    }
    setContextWorking(true);
    try {
      const result = await api.searchPaperContext(paper.id, keyword, contextScope, 8);
      setContextQuery(keyword);
      setContextResult(result);
      setMessage(`当前论文资料检索完成：找到 ${result.total} 条片段`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setContextWorking(false);
    }
  }

  function useContextResultAsQuestion(item: PaperContextSearchItem) {
    const pageText = item.pageNumber ? `第 ${item.pageNumber} 页` : "当前论文";
    setQaQuestion(`请基于这条${knowledgeChunkTypeLabel(item.type)}证据回答：${pageText}，${item.snippet}`);
  }

  function appendContextResultToQuestion(item: PaperContextSearchItem) {
    const pageText = item.pageNumber ? `第 ${item.pageNumber} 页` : "当前论文";
    const evidence = `\n\n请同时参考这条${knowledgeChunkTypeLabel(item.type)}证据：${pageText}，${item.snippet}`;
    setQaQuestion((current) => `${current.trim() || "请基于当前论文材料回答。"}${evidence}`);
  }

  function jumpToContextResult(item: PaperContextSearchItem) {
    if (item.fileId && files.some((file) => file.id === item.fileId) && item.fileId !== activeFile?.id) {
      setSelectedFileId(item.fileId);
      if (item.pageNumber) {
        setPendingPageAfterFileSwitch(item.pageNumber);
      }
    } else if (item.pageNumber) {
      navigateToPage(item.pageNumber);
    }
    if (item.type === "section") {
      setPdfNavigatorMode("outline");
      setPdfNavigatorCollapsed(false);
    } else if (item.type === "annotation") {
      setAssistantView("annotations");
      setPdfNavigatorMode("annotations");
      setPdfNavigatorCollapsed(false);
    } else if (item.type === "text") {
      setPdfSearchQuery(contextResult?.query || contextQuery || qaQuestion);
      setPdfNavigatorMode("search");
      setPdfNavigatorCollapsed(false);
    }
  }

  function restoreQaHistory(entry: QaHistoryEntry) {
    setQaQuestion(entry.question);
    setQaUseSemanticEvidence(entry.useSemanticEvidence);
    setQaAnswer(entry.answer);
    setMessage("已恢复历史问答。");
  }

  function deleteQaHistoryEntry(entryId: string) {
    setQaHistory((current) => {
      const next = current.filter((entry) => entry.id !== entryId);
      if (next.length) {
        writeQaHistory(paper.id, next);
      } else {
        clearQaHistoryStorage(paper.id);
      }
      return next;
    });
    setMessage("已删除这条问答历史。");
  }

  function clearQaHistory() {
    setQaHistory([]);
    clearQaHistoryStorage(paper.id);
    setMessage("已清空当前论文的问答历史。");
  }

  async function refreshPaperKnowledgeStatus(showMessage = true) {
    setPaperKnowledgeLoading(true);
    try {
      const status = await api.getPaperKnowledgeStatus(paper.id);
      setPaperKnowledgeStatus(status);
      if (showMessage) {
        setMessage(paperKnowledgeStatusLabel(status));
      }
      return status;
    } catch (error) {
      if (showMessage) {
        setMessage(error instanceof Error ? error.message : String(error));
      }
      return null;
    } finally {
      setPaperKnowledgeLoading(false);
    }
  }

  function openPaperKnowledgePanel() {
    setViewMenuOpen(false);
    setParseMenuOpen(false);
    setPdfNavigatorCollapsed(false);
    setPdfNavigatorMode("outline");
    void refreshPaperKnowledgeStatus(true);
  }

  async function rebuildCurrentPaperKnowledgeChunks() {
    if (knowledgeWorking) {
      return;
    }
    setKnowledgeWorking(true);
    try {
      const status = await api.rebuildPaperKnowledgeChunks(paper.id);
      const nextStatus = await refreshPaperKnowledgeStatus(false);
      const chunkCount = status.paperChunks ?? status.chunks ?? nextStatus?.chunk.chunks ?? 0;
      setMessage(`本文知识块已重建：${chunkCount} 个。`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setKnowledgeWorking(false);
    }
  }

  async function rebuildCurrentPaperEmbeddings(force = false) {
    if (knowledgeWorking) {
      return;
    }
    setKnowledgeWorking(true);
    try {
      const current = paperKnowledgeStatus ?? (await refreshPaperKnowledgeStatus(false));
      if (!current?.embedding.configured) {
        setMessage("请先在设置中配置并测试 Embedding 接口，再生成本文语义索引。");
        return;
      }
      if (!current.ready || (current.chunk.chunks ?? 0) === 0) {
        setMessage("当前论文还没有知识块，请先解析 PDF 或刷新本文知识块。");
        return;
      }
      const targetLimit = Math.max(50, Math.min(500, current.embedding.pending || current.chunk.chunks || 100));
      const result = await api.rebuildKnowledgeEmbeddings({ paperId: paper.id, limit: targetLimit, force });
      const nextStatus = await refreshPaperKnowledgeStatus(false);
      setMessage(
        `本文语义索引完成：本次处理 ${result.requested}，生成 ${result.generated}，失败 ${result.failed}，剩余 ${result.remaining ?? result.skipped ?? nextStatus?.embedding.pending ?? 0}。`
      );
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setKnowledgeWorking(false);
    }
  }

  async function copyQaAnswer() {
    if (!qaAnswer) {
      setMessage("请先完成一次论文问答。");
      return;
    }
    const evidenceLines =
      qaAnswer.semanticEvidence?.map((item, index) => {
        const pageText = item.pageNumber ? `，第 ${item.pageNumber} 页` : "";
        const scoreText = typeof item.semanticScore === "number" ? `，相似度 ${Math.round(item.semanticScore * 100)}%` : "";
        return `${index + 1}. ${knowledgeChunkTypeLabel(item.sourceType)}：${item.title || item.paperTitle}${pageText}${scoreText}`;
      }) ?? [];
    const text = [
      `# 论文问答`,
      "",
      `## 问题`,
      qaAnswer.question,
      "",
      "## 回答",
      qaAnswer.answer,
      "",
      evidenceLines.length ? "## 语义证据" : "",
      ...evidenceLines,
    ]
      .filter((line) => line !== "")
      .join("\n");
    try {
      await navigator.clipboard.writeText(text);
      setMessage("问答结果已复制。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "复制失败。");
    }
  }

  function jumpToQaEvidence(item: NonNullable<PaperQuestionAnswer["semanticEvidence"]>[number]) {
    if (item.fileId && files.some((file) => file.id === item.fileId) && item.fileId !== activeFile?.id) {
      setSelectedFileId(item.fileId);
      if (item.pageNumber) {
        setPendingPageAfterFileSwitch(item.pageNumber);
      }
    } else if (item.pageNumber) {
      navigateToPage(item.pageNumber);
    }
    if (item.sourceType === "section") {
      setPdfNavigatorMode("outline");
      setPdfNavigatorCollapsed(false);
    } else if (item.sourceType === "annotation") {
      setAssistantView("annotations");
      setPdfNavigatorMode("annotations");
      setPdfNavigatorCollapsed(false);
    } else if (item.sourceType === "text") {
      setPdfSearchQuery(qaQuestion.trim());
      setPdfNavigatorMode("search");
      setPdfNavigatorCollapsed(false);
    }
  }

  function appendQaAnswerToReport() {
    if (!qaAnswer) {
      setMessage("请先完成一次论文问答。");
      return;
    }
    const evidenceLines =
      qaAnswer.semanticEvidence?.map((item, index) => {
        const pageText = item.pageNumber ? `，第 ${item.pageNumber} 页` : "";
        const scoreText = typeof item.semanticScore === "number" ? `，相似度 ${Math.round(item.semanticScore * 100)}%` : "";
        return `${index + 1}. ${knowledgeChunkTypeLabel(item.sourceType)}：${item.title || item.paperTitle}${pageText}${scoreText}`;
      }) ?? [];
    const block = [
      "## 论文问答摘录",
      "",
      `**问题：** ${qaAnswer.question}`,
      "",
      "**回答：**",
      qaAnswer.answer,
      "",
      evidenceLines.length ? "**语义证据：**" : "",
      ...evidenceLines,
    ]
      .filter((line) => line !== "")
      .join("\n");
    setReportDraft((current) => `${current.trim() ? `${current.trim()}\n\n` : ""}${block}`);
    setMessage("已将问答结果追加到当前草稿。");
  }

  async function generate(kind: "pre_read" | "reading_report") {
    if (reportWorking) {
      return;
    }
    const run = async () => {
      setReportWorking(true);
      setReportKind(kind);
      try {
        const updated = kind === "pre_read" ? await api.generatePreRead(paper.id) : await api.generateReport(paper.id);
        setReportDraft(updated.reports?.[kind]?.content ?? "");
        await onRefresh();
        setMessage(kind === "pre_read" ? "预读卡片已生成" : "阅读报告已生成");
      } catch (error) {
        setMessage(error instanceof Error ? error.message : String(error));
      } finally {
        setReportWorking(false);
      }
    };
    if (reportDirty) {
      confirmDialog.ask(
        { title: "报告草稿尚未保存", detail: "继续生成会覆盖编辑区内容。确认继续吗？", confirmLabel: "继续生成" },
        () => void run()
      );
      return;
    }
    await run();
  }

  async function previewPrompt() {
    if (reportWorking) {
      return;
    }
    setReportWorking(true);
    setMessage("正在生成提示词预览");
    try {
      const preview = await api.previewReportPrompt(paper.id, reportKind);
      setPromptPreview(preview);
      setMessage("提示词预览已生成");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setReportWorking(false);
    }
  }

  async function saveReport() {
    if (reportWorking) {
      return;
    }
    setReportWorking(true);
    try {
      await api.saveReport(paper.id, reportKind, reportDraft);
      clearReportLocalDraft(paper.id, reportKind);
      setReportLocalDraft(null);
      await onRefresh();
      setMessage("报告已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setReportWorking(false);
    }
  }

  async function finalizeReport() {
    if (reportWorking) {
      return;
    }
    if (!currentReport) {
      setMessage("请先生成或保存报告。");
      return;
    }
    setReportWorking(true);
    try {
      await api.finalizeReport(paper.id, reportKind);
      await onRefresh();
      setMessage("已标记为最终稿");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setReportWorking(false);
    }
  }

  async function restoreReportVersion(version: ReadingReportVersion) {
    if (reportWorking) {
      return;
    }
    const run = async () => {
      setReportWorking(true);
      try {
        const updated = await api.restoreReportVersion(paper.id, reportKind, version.id);
        setReportDraft(updated.reports?.[reportKind]?.content ?? "");
        await onRefresh();
        setMessage("已恢复历史版本，恢复前的当前内容也已保留");
      } catch (error) {
        setMessage(error instanceof Error ? error.message : String(error));
      } finally {
        setReportWorking(false);
      }
    };
    if (reportDirty) {
      confirmDialog.ask(
        { title: "报告草稿尚未保存", detail: "恢复历史版本会覆盖编辑区内容。确认继续吗？", confirmLabel: "恢复版本" },
        () => void run()
      );
      return;
    }
    await run();
  }

  async function copyReportDraft() {
    if (!reportDraft.trim()) {
      setMessage("当前报告草稿为空。");
      return;
    }
    try {
      await navigator.clipboard.writeText(reportDraft);
      setMessage("当前报告草稿已复制为 Markdown。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "复制失败。");
    }
  }

  function downloadReportDraft() {
    if (!reportDraft.trim()) {
      setMessage("当前报告草稿为空。");
      return;
    }
    downloadTextFile(`${safeExportName(paper.title || "paper")}-${reportKind}-draft.md`, reportDraft, "text/markdown;charset=utf-8");
    setMessage("当前报告草稿已下载。");
  }

  function appendMissingReportHeadings() {
    const missing = reportQuality.checks.filter((check) => check.key.startsWith("heading:") && check.status !== "ok");
    if (missing.length === 0) {
      setMessage("报告必要标题已经齐全。");
      return;
    }
    const additions = missing.map((check) => `## ${check.label}\n\n待补充。`).join("\n\n");
    setReportDraft((current) => `${current.trim() ? `${current.trim()}\n\n` : ""}${additions}`);
    setMessage(`已追加 ${missing.length} 个缺失标题。`);
  }

  function restoreLocalReportDraft() {
    if (!reportLocalDraft) {
      return;
    }
    const run = () => {
      setReportDraft(reportLocalDraft.content);
      setMessage("已恢复本地自动备份。");
    };
    if (reportDirty) {
      confirmDialog.ask(
        { title: "编辑区已有未保存内容", detail: "恢复备份会覆盖当前草稿。确认继续吗？", confirmLabel: "恢复备份" },
        run
      );
      return;
    }
    run();
  }

  function discardLocalReportDraft() {
    clearReportLocalDraft(paper.id, reportKind);
    setReportLocalDraft(null);
    setMessage("已丢弃本地报告备份。");
  }

  async function parseCurrentPaper() {
    setWorking(true);
    try {
      const updated = await api.parsePaper(paper.id);
      await onRefresh();
      await refreshPaperKnowledgeStatus(false);
      const knowledgeText = updated.knowledge ? `，${autoKnowledgeLabel(updated.knowledge)}` : "";
      setMessage(`PDF 解析已更新：${updated.parsedFiles ?? 0} 个文件${knowledgeText}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function parseSectionsForCurrentPaper() {
    if (knowledgeWorking) {
      return;
    }
    setKnowledgeWorking(true);
    try {
      const result = await api.parsePaperSections(paper.id);
      setPaperSections(result);
      await refreshPaperKnowledgeStatus(false);
      const knowledgeText = result.knowledge ? `，${autoKnowledgeLabel(result.knowledge)}` : "";
      setMessage(`论文结构解析完成：${result.total} 个章节${knowledgeText}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setKnowledgeWorking(false);
    }
  }

  async function attachPdfToCurrentPaper(file: File) {
    setWorking(true);
    try {
      const updated = await api.attachPdf(paper.id, file);
      await onRefresh();
      await refreshPaperKnowledgeStatus(false);
      setPdfRenderKey((value) => value + 1);
      const knowledgeText = updated.knowledge ? `，${autoKnowledgeLabel(updated.knowledge)}` : "";
      setMessage(`PDF 已关联到当前文献${knowledgeText}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function downloadArxivPdfForCurrentPaper() {
    if (!paper.arxiv_id) {
      setMessage("这篇文献没有 arXiv ID，无法自动下载 arXiv PDF。");
      return;
    }
    setWorking(true);
    try {
      const result = await api.downloadArxivPdf(paper.id);
      await onRefresh();
      await refreshPaperKnowledgeStatus(false);
      setPdfRenderKey((value) => value + 1);
      const fileText = result.downloadedFile ? discoveryDownloadedFileLabel(result.downloadedFile) : "PDF 下载完成";
      const knowledgeText = result.knowledge ? `，${autoKnowledgeLabel(result.knowledge)}` : "";
      setMessage(`${fileText}${knowledgeText}：${result.paper.title}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function downloadMendeleyFileForCurrentPaper(file = activeFile, automatic = false) {
    if (!file || !isMendeleyRemoteFile(file)) {
      setMessage("当前文件不是 Mendeley 云端未下载文件。");
      return;
    }
    if (onDownloadMendeleyFile) {
      await onDownloadMendeleyFile(file.id, file.original_name ?? undefined);
      if (mountedRef.current) {
        await refreshPaperKnowledgeStatus(false);
      }
      return;
    }
    setWorking(true);
    try {
      if (automatic) {
        setMessage(`正在从 Mendeley 下载 PDF：${file.original_name || "remote.pdf"}`);
      }
      const result = await api.downloadMendeleyFile(paper.id, file.id);
      const downloadedFileId = result.downloadedFile?.id;
      if (downloadedFileId) {
        setSelectedFileId(downloadedFileId);
      }
      await onRefresh();
      await refreshPaperKnowledgeStatus(false);
      setPdfRenderKey((value) => value + 1);
      const fileText = result.downloadedFile ? discoveryDownloadedFileLabel(result.downloadedFile) : "Mendeley PDF 已下载";
      const knowledgeText = result.knowledge ? `，${autoKnowledgeLabel(result.knowledge)}` : "";
      setMessage(`${fileText}${knowledgeText}：${result.paper.title}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function saveMetadata() {
    if (!metaDraft.title.trim()) {
      setMessage("标题不能为空。");
      return;
    }
    setWorking(true);
    try {
      await api.updatePaper(paper.id, {
        title: metaDraft.title,
        authors: authorsFromText(metaDraft.authorsText),
        year: metaDraft.year,
        doi: metaDraft.doi,
        arxivId: metaDraft.arxivId,
        venue: metaDraft.venue,
        abstract: metaDraft.abstract,
        readStatus: metaDraft.readStatus,
        tags: namesFromText(metaDraft.tagsText),
        collections: namesFromText(metaDraft.collectionsText)
      });
      await onRefresh();
      setMessage("论文信息已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function updateReadStatus(nextStatus: string) {
    if (nextStatus === paper.read_status) {
      return;
    }
    setWorking(true);
    try {
      const updated = await api.updatePaper(paper.id, { readStatus: nextStatus });
      setMetaDraft((current) => ({ ...current, readStatus: updated.read_status }));
      await onRefresh();
      setMessage(`阅读状态已更新为：${readStatusLabel(updated.read_status)}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function enrichMetadata() {
    await applyMetadataEnrichment(false);
  }

  async function previewMetadataCandidate() {
    setWorking(true);
    try {
      const result = await api.previewMetadata(paper.id);
      setMetadataCandidate(result);
      setMessage(`已获取元数据候选：${metadataSourceLabel(String(result.candidate.source || "auto"))}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function inferTitleFromPdf() {
    setWorking(true);
    try {
      const result = await api.inferPaperTitle(paper.id, false);
      const nextTitle = result.title.trim();
      const currentTitle = metaDraft.title.trim();
      if (!nextTitle) {
        setMessage("没有从 PDF 中识别到可信标题。");
        return;
      }
      if (nextTitle === currentTitle) {
        setMessage(`PDF 标题识别结果与当前标题一致：${nextTitle}`);
        return;
      }
      const fileText = result.originalName ? `\n来源文件：${result.originalName}` : "";
      // 先把识别出的标题填入编辑框供预览，确认后再替换保存。
      setMetaDraft((current) => ({ ...current, title: nextTitle }));
      setMessage("已把 PDF 识别标题填入编辑框，确认后替换保存。");
      confirmDialog.ask(
        {
          title: "从 PDF 中识别到标题",
          detail: `${nextTitle}${fileText}\n\n是否替换当前标题并保存？`,
          confirmLabel: "替换并保存"
        },
        async () => {
          const applied = await api.inferPaperTitle(paper.id, true);
          if (applied.paper) {
            setMetaDraft(paperToDraft(applied.paper));
          } else {
            setMetaDraft((current) => ({ ...current, title: nextTitle }));
          }
          await onRefresh();
          setMessage(`已从 PDF 更新标题：${applied.title}`);
        }
      );
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function applyMetadataEnrichment(force: boolean) {
    setWorking(true);
    try {
      const result = await api.enrichMetadata(paper.id, "auto", force);
      setMetaDraft(paperToDraft(result.paper));
      setMetadataCandidate(null);
      await onRefresh();
      const fields = result.appliedFields.map(metadataFieldLabel).join("、");
      setMessage(fields ? `元数据补全完成：已更新 ${fields}` : "已找到元数据，但当前字段都已有内容，未自动覆盖。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  const annotationFilterColors = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    for (const raw of [...ANNOTATION_COLORS, ...(paper.annotations ?? []).map((item) => item.color || "")]) {
      const normalized = raw.trim().toLowerCase();
      if (!normalized || seen.has(normalized)) {
        continue;
      }
      seen.add(normalized);
      list.push(raw.trim());
    }
    return list;
  }, [paper.annotations]);

  const filteredAnnotations = useMemo(() => {
    const queryLower = annotationSearchQuery.trim().toLowerCase();
    const colorLower = annotationColorFilter ? annotationColorFilter.trim().toLowerCase() : null;
    return (paper.annotations ?? []).filter((annotation) => {
      if (editingAnnotationId !== null && annotation.id === editingAnnotationId) {
        return true;
      }
      if (colorLower && (annotation.color || "#fde047").trim().toLowerCase() !== colorLower) {
        return false;
      }
      if (!queryLower) {
        return true;
      }
      const pageStr = `第 ${annotationPageNumber(annotation) || ""} 页`;
      return [annotation.text, annotation.translation, annotation.note, pageStr]
        .filter(Boolean)
        .some((field) => String(field).toLowerCase().includes(queryLower));
    });
  }, [paper.annotations, annotationColorFilter, annotationSearchQuery, editingAnnotationId]);

  async function saveQuickNote() {
    if (annotationWorking) {
      return;
    }
    const trimmed = quickNoteText.trim();
    if (!trimmed) {
      quickNoteInputRef.current?.focus();
      setMessage("请输入要记录的笔记内容。");
      return;
    }
    const hasSelection = Boolean(selectedText.trim());
    setAnnotationWorking(true);
    try {
      const saved = await api.saveAnnotation(paper.id, {
        fileId: activeFile?.id,
        text: hasSelection ? selectedText.trim() : trimmed,
        translation: hasSelection && translation.trim() ? translation.trim() : null,
        note: hasSelection ? trimmed : null,
        pageNumber: page,
        color: annotationColor,
        position: hasSelection ? selectionPosition : null
      });
      setQuickNoteText("");
      await onRefresh();
      setAssistantView("annotations");
      setMessage(saved.merged ? "已更新同段文本的批注笔记" : "笔记已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setAnnotationWorking(false);
    }
  }

  function handleQuickAskAi() {
    const trimmed = quickNoteText.trim();
    if (trimmed && onAskAgent) {
      onAskAgent({
        paperId: paper.id,
        paperTitle: paper.title || `论文 #${paper.id}`,
        fileId: activeFile?.id ?? null,
        pageNumber: page,
        selectedText: selectedText.trim() || undefined,
        prompt: trimmed
      });
      setQuickNoteText("");
      return;
    }
    if (onToggleLeftAi) {
      onToggleLeftAi();
      return;
    }
    onAskAgent?.({
      paperId: paper.id,
      paperTitle: paper.title || `论文 #${paper.id}`,
      fileId: activeFile?.id ?? null,
      pageNumber: page,
      selectedText: selectedText.trim() || undefined
    });
  }

  function openNewAnnotationFlow() {
    setAssistantCollapsed(false);
    setAssistantView("annotations");
    window.setTimeout(() => quickNoteInputRef.current?.focus(), 0);
  }

  function exportAnnotationsMarkdown() {
    if (filteredAnnotations.length === 0) {
      setMessage("当前没有可导出的批注或笔记。");
      return;
    }
    const lines = [
      `# ${paper.title || `论文 #${paper.id}`} · 批注与笔记`,
      "",
      ...filteredAnnotations.flatMap((annotation) => {
        const pageNum = annotationPageNumber(annotation);
        const heading = `## 第 ${pageNum || "-"} 页 · ${sourceLabel(annotation.source)}`;
        const body = [
          heading,
          "",
          `> ${annotation.text}`,
          annotation.translation ? `\n**译文**：${annotation.translation}` : "",
          annotation.note ? `\n**笔记**：${annotation.note}` : "",
          ""
        ].filter(Boolean);
        return body;
      })
    ];
    downloadTextFile(`${safeExportName(paper.title || "paper")}-annotations.md`, lines.join("\n"), "text/markdown;charset=utf-8");
    setMessage(`已导出 ${filteredAnnotations.length} 条批注与笔记`);
  }

  const totalPageDisplay = pages || activeFile?.page_count || "-";
  const allAnnotationsCount = (paper.annotations ?? []).length;

  return (
    <>
      <EmbedPdfSessionProvider
        fileId={activeFile?.id}
        fileName={activeFile?.original_name}
        fileHash={activeFile?.file_hash ?? null}
        fileUrl={fileUrl}
        renderKey={pdfRenderKey}
        initialPage={page}
        scale={scale}
        viewMode={viewMode}
        pageLayout={pageLayout}
        spreadMode={spreadMode}
        rotation={pdfRotation}
        readerTheme={readerTheme}
        searchQuery={pdfSearchQuery}
        annotations={activeFileAnnotations}
        working={working}
        translationWorking={translationWorking}
        annotationWorking={annotationWorking}
        onPageChange={setPage}
        onTotalPagesChange={setPages}
        onZoomStateChange={handlePdfZoomStateChange}
        onSelectionCaptured={handlePdfSelectionCaptured}
        onTranslateSelection={(text) => void doTranslateSelection(text)}
        onSaveSelectionAnnotation={saveSelectionAnnotation}
        onTranslateAndSave={doTranslateAndSave}
        onQuickUpdateAnnotationColor={quickUpdateAnnotationColor}
        onEditAnnotation={beginEditAnnotation}
        onDeleteAnnotation={(annotation) => void deleteAnnotation(annotation)}
        onJumpToReference={jumpToReference}
        onRetry={() => setPdfRenderKey((value) => value + 1)}
        onLoadError={setMessage}
        onMessage={setMessage}
      >
        <EmbedPdfBridgeSync onStateChange={setPdfSessionState} actionsRef={pdfActionsRef} />
        <div
          className={`workspace reader-logically ${assistantCollapsed ? "assistant-collapsed" : ""} ${readerFocusMode ? "reader-focus-mode" : ""}`}
          data-tour-id="reader-workspace"
        >
          <section className="pdf-column" data-tour-id="reader-pdf-column">
            <input
              ref={attachFileInput}
              type="file"
              accept="application/pdf"
              hidden
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) void attachPdfToCurrentPaper(file);
                event.target.value = "";
              }}
            />

            <div className="pdf-toolbar" ref={toolbarRef} data-tour-id="reader-toolbar">
              {/* Left: AI assistant toggle, compact navigator popover, and quick new-note button */}
              <div className="pdf-toolbar-group pdf-toolbar-left">
                {(onToggleLeftAi || onAskAgent) && (
                  <button
                    type="button"
                    className={`lg-toolbar-pill lg-ai-toggle ${leftAiOpen ? "active" : ""}`}
                    onClick={() => {
                      if (onToggleLeftAi) {
                        onToggleLeftAi();
                      } else if (onAskAgent) {
                        onAskAgent({
                          paperId: paper.id,
                          paperTitle: paper.title || `论文 #${paper.id}`,
                          fileId: activeFile?.id ?? null,
                          pageNumber: page,
                          selectedText: selectedText.trim() || undefined
                        });
                      }
                    }}
                    title="展开/收起左侧 AI 助手 (Cmd/Ctrl + J)"
                  >
                    <Sparkles size={13} />
                    <span>AI 助手</span>
                  </button>
                )}

                <div className="toolbar-dropdown-container" data-tour-id="reader-nav">
                  <button
                    type="button"
                    className={`lg-toolbar-pill ${navMenuOpen ? "active" : ""}`}
                    onClick={() => {
                      setViewMenuOpen(false);
                      setParseMenuOpen(false);
                      setSearchResultsOpen(false);
                      setNavMenuOpen((open) => !open);
                    }}
                    title="目录、缩略图、页码与书签"
                  >
                    <ListTree size={13} />
                    <span>目录</span>
                    <ChevronDown size={12} />
                  </button>
                  {navMenuOpen && (
                    <div className="lg-nav-popover" data-tour-id="reader-nav-panel" role="dialog" aria-label="PDF 导航面板">
                      <div className="lg-nav-popover-tabs" role="tablist" aria-label="PDF 阅读导航">
                        <button
                          className={pdfNavigatorMode === "outline" ? "selected" : ""}
                          onClick={() => setPdfNavigatorMode("outline")}
                          type="button"
                        >
                          目录
                        </button>
                        <button
                          className={pdfNavigatorMode === "thumbnails" ? "selected" : ""}
                          onClick={() => setPdfNavigatorMode("thumbnails")}
                          type="button"
                        >
                          缩略图
                        </button>
                        <button
                          className={pdfNavigatorMode === "pages" ? "selected" : ""}
                          onClick={() => setPdfNavigatorMode("pages")}
                          type="button"
                        >
                          页码
                        </button>
                        <button
                          className={pdfNavigatorMode === "bookmarks" ? "selected" : ""}
                          onClick={() => setPdfNavigatorMode("bookmarks")}
                          type="button"
                        >
                          书签
                        </button>
                      </div>
                      <div className="lg-nav-popover-body">
                        {pdfNavigatorMode === "outline" && (
                          <div className="pdf-outline-nav-list">
                            {pdfSessionState.outlineLoading ? (
                              <p className="pdf-nav-empty">正在读取 PDF 目录...</p>
                            ) : pdfSessionState.outlineItems.length > 0 ? (
                              pdfSessionState.outlineItems.map((item) => (
                                <button
                                  className={item.pageNumber === page ? "selected" : ""}
                                  key={item.id}
                                  onClick={() => {
                                    pdfActionsRef.current.activateOutlineItem(item.refKey);
                                    setNavMenuOpen(false);
                                  }}
                                  style={{ "--outline-depth": item.depth } as CSSProperties}
                                  type="button"
                                >
                                  <strong>{item.title}</strong>
                                  <span>{item.pageNumber ? `第 ${item.pageNumber} 页` : "文档内书签"}</span>
                                </button>
                              ))
                            ) : (
                              <p className="pdf-nav-empty">当前 PDF 没有内置目录。</p>
                            )}

                            <div className="pdf-nav-sections-block">
                              <div className="pdf-nav-sections-header">
                                <span>自动解析章节 ({paperSections?.sections.length ?? 0})</span>
                                <button type="button" onClick={parseSectionsForCurrentPaper} disabled={knowledgeWorking}>
                                  {knowledgeWorking ? <Loader2 className="spin" size={12} /> : <RefreshCw size={12} />}
                                  解析
                                </button>
                              </div>
                              {paperSections && paperSections.sections.length > 0 ? (
                                paperSections.sections.map((section) => (
                                  <button
                                    key={section.id}
                                    className={section.pageStart === page ? "selected" : ""}
                                    disabled={!section.pageStart}
                                    onClick={() => {
                                      jumpToPaperSection(section);
                                      setNavMenuOpen(false);
                                    }}
                                    type="button"
                                  >
                                    <strong>{section.order}. {section.title}</strong>
                                    <span>{sectionPageLabel(section)}</span>
                                  </button>
                                ))
                              ) : (
                                <p className="pdf-nav-empty">点击“解析”可从已提取正文自动识别章节导航。</p>
                              )}
                            </div>
                          </div>
                        )}

                        {pdfNavigatorMode === "thumbnails" && (
                          <div className="pdf-thumbnail-nav-list">
                            {!fileUrl ? (
                              <p className="pdf-nav-empty">打开 PDF 后显示页面缩略图。</p>
                            ) : (
                              <EmbedPdfThumbnailList
                                pageCount={pdfPageCount}
                                currentPage={page}
                                annotations={activeFileAnnotations}
                                searchMatches={pdfSearchMatches}
                                onSelectPage={(targetPage) => {
                                  navigateToPage(targetPage, { recordHistory: true });
                                  setNavMenuOpen(false);
                                }}
                              />
                            )}
                            {pdfPageCount > pdfNavigationPages.length && (
                              <p className="pdf-nav-empty">已显示前 {pdfNavigationPages.length} 页，可用页码框跳转更后面的页面。</p>
                            )}
                          </div>
                        )}

                        {pdfNavigatorMode === "pages" && (
                          <div className="pdf-page-nav-list">
                            {pdfNavigationPages.length === 0 ? (
                              <p className="pdf-nav-empty">打开 PDF 后显示页码导航。</p>
                            ) : (
                              pdfNavigationPages.map((item) => (
                                <button
                                  className={item.pageNumber === page ? "selected" : ""}
                                  key={item.pageNumber}
                                  onClick={() => {
                                    navigateToPage(item.pageNumber);
                                    setNavMenuOpen(false);
                                  }}
                                  type="button"
                                >
                                  <strong>第 {item.pageNumber} 页</strong>
                                  <span>
                                    {item.annotationCount > 0 ? `${item.annotationCount} 条批注` : "无批注"}
                                    {item.searchCount > 0 ? ` · ${item.searchCount} 个匹配` : ""}
                                  </span>
                                </button>
                              ))
                            )}
                          </div>
                        )}

                        {pdfNavigatorMode === "bookmarks" && (
                          <div className="pdf-bookmark-nav-list">
                            <button
                              className={currentPageBookmark ? "selected" : ""}
                              onClick={togglePageBookmark}
                              disabled={!activeFile}
                              type="button"
                            >
                              <Bookmark size={14} />
                              <strong>{currentPageBookmark ? `取消第 ${page} 页书签` : `收藏第 ${page} 页`}</strong>
                              <span>{currentPageBookmark ? "已收藏" : "点击添加"}</span>
                            </button>
                            {pdfBookmarks.length === 0 ? (
                              <p className="pdf-nav-empty">当前 PDF 还没有手动书签。</p>
                            ) : (
                              pdfBookmarks.map((bookmark) => (
                                <button
                                  className={bookmark.page === page ? "selected" : ""}
                                  key={bookmark.id}
                                  onClick={() => {
                                    navigateToPage(bookmark.page, { recordHistory: true });
                                    setNavMenuOpen(false);
                                  }}
                                  type="button"
                                >
                                  <Bookmark size={14} />
                                  <strong>{bookmark.label}</strong>
                                  <span>{formatBookmarkTime(bookmark.createdAt)}</span>
                                  <span
                                    className="pdf-bookmark-delete"
                                    role="button"
                                    tabIndex={0}
                                    title="删除书签"
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      deleteBookmark(bookmark.id);
                                    }}
                                    onKeyDown={(event) => {
                                      if (event.key === "Enter" || event.key === " ") {
                                        event.preventDefault();
                                        event.stopPropagation();
                                        deleteBookmark(bookmark.id);
                                      }
                                    }}
                                  >
                                    <Trash2 size={13} />
                                  </span>
                                </button>
                              ))
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  className="lg-toolbar-pill"
                  onClick={openNewAnnotationFlow}
                  title="新建批注或笔记"
                >
                  <Plus size={13} />
                  <span>新建批注</span>
                </button>
              </div>

              {/* Center: Page stepper, zoom, layout, and annotation interaction tools */}
              <div className="pdf-toolbar-group pdf-toolbar-center">
                <button
                  onClick={previousPage}
                  disabled={page <= 1}
                  title="上一页"
                  type="button"
                  className="toolbar-icon-btn"
                  aria-label="上一页"
                >
                  <ChevronLeft size={15} />
                </button>
                <span className="page-indicator">
                  <input
                    aria-label="当前页码"
                    inputMode="numeric"
                    value={pageInput}
                    onChange={(event) => setPageInput(event.target.value.replace(/[^\d]/g, ""))}
                    onBlur={jumpToTypedPage}
                    onKeyDown={(event) => { if (event.key === "Enter") jumpToTypedPage(); }}
                    className="page-input"
                  />
                  <span className="page-total">/ {totalPageDisplay}</span>
                </span>
                <button
                  onClick={nextPage}
                  disabled={page >= (pages || activeFile?.page_count || 1)}
                  title="下一页"
                  type="button"
                  className="toolbar-icon-btn"
                  aria-label="下一页"
                >
                  <ChevronRight size={15} />
                </button>
                {pdfSessionState.canJumpBack && pdfSessionState.jumpBackPage !== null && (
                  <button
                    onClick={() => pdfActionsRef.current.jumpBack()}
                    title={`返回跳转前的第 ${pdfSessionState.jumpBackPage} 页`}
                    type="button"
                    className="lg-toolbar-pill epdf-toolbar-jumpback"
                  >
                    <ArrowLeft size={13} />
                    <span>返回 p.{pdfSessionState.jumpBackPage}</span>
                  </button>
                )}

                <span className="toolbar-divider" aria-hidden="true" />

                <button
                  type="button"
                  className="toolbar-icon-btn"
                  onClick={() => stepPdfZoom(-1)}
                  title="缩小 (Cmd/Ctrl + -)"
                  aria-label="缩小"
                >
                  <ZoomOut size={15} />
                </button>
                <button
                  type="button"
                  className="toolbar-icon-btn"
                  onClick={() => stepPdfZoom(1)}
                  title="放大 (Cmd/Ctrl + +)"
                  aria-label="放大"
                >
                  <ZoomIn size={15} />
                </button>
                <label className="lg-zoom-select" title={`缩放比例 (当前: ${zoomLabel})`}>
                  <select
                    aria-label="PDF 缩放比例"
                    value={
                      viewMode === "auto" || viewMode === "fit-width" || viewMode === "fit-page"
                        ? viewMode
                        : String(scale)
                    }
                    onChange={(event) => applyPdfZoomOption(event.target.value)}
                  >
                    <option value="auto">自适应</option>
                    <option value="fit-width">适合页宽</option>
                    <option value="fit-page">适合整页</option>
                    <option value="0.75">75%</option>
                    <option value="1">100%</option>
                    <option value="1.25">125%</option>
                    <option value="1.5">150%</option>
                    <option value="2">200%</option>
                    {viewMode === "custom" && !["0.75", "1", "1.25", "1.5", "2"].includes(String(scale)) && (
                      <option value={String(scale)}>{zoomLabel}</option>
                    )}
                  </select>
                </label>

                <button
                  type="button"
                  className={`toolbar-icon-btn ${spreadMode !== "none" ? "active" : ""}`}
                  onClick={() => setSpreadMode((prev) => (prev === "none" ? "odd" : "none"))}
                  title={spreadMode === "none" ? "切换双页阅读" : "切换单列视图"}
                  aria-label="单双页切换"
                >
                  <Columns2 size={15} />
                </button>

                <div className="toolbar-dropdown-container">
                  <button
                    className={`toolbar-icon-btn ${viewMenuOpen ? "active" : ""}`}
                    onClick={() => {
                      setNavMenuOpen(false);
                      setParseMenuOpen(false);
                      setSearchResultsOpen(false);
                      setViewMenuOpen((open) => !open);
                    }}
                    type="button"
                    title={`纸张主题与排版选项 (${zoomLabel})`}
                    aria-label="视图与纸张主题"
                  >
                    <Palette size={15} />
                  </button>
                  {viewMenuOpen && (
                    <div className="toolbar-dropdown-menu">
                      <div className="dropdown-section-title">缩放比例</div>
                      <button className={viewMode === "auto" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); applyPdfZoomOption("auto"); }} type="button">自适应大小</button>
                      <button className={viewMode === "fit-width" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); applyPdfZoomOption("fit-width"); }} type="button">适合页宽</button>
                      <button className={viewMode === "fit-page" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); applyPdfZoomOption("fit-page"); }} type="button">适合整页</button>
                      <button className={viewMode === "custom" && Math.abs(scale - 1) < 0.05 ? "selected" : ""} onClick={() => { setViewMenuOpen(false); applyPdfZoomOption("1"); }} type="button">100% 原始大小</button>
                      <button className={viewMode === "custom" && Math.abs(scale - 1.25) < 0.05 ? "selected" : ""} onClick={() => { setViewMenuOpen(false); applyPdfZoomOption("1.25"); }} type="button">125% 舒适阅读</button>
                      <button className={viewMode === "custom" && Math.abs(scale - 1.5) < 0.05 ? "selected" : ""} onClick={() => { setViewMenuOpen(false); applyPdfZoomOption("1.5"); }} type="button">150% 放大</button>
                      <div className="dropdown-divider" />
                      <div className="dropdown-section-title">页面与旋转</div>
                      <button onClick={() => { setViewMenuOpen(false); setPageLayout((v) => v === "single" ? "continuous" : "single"); }} type="button">
                        切换为 {pageLayout === "continuous" ? "单页翻页" : "连续滚动"}
                      </button>
                      <button className={spreadMode === "none" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); setSpreadMode("none"); }} type="button">单列视图</button>
                      <button className={spreadMode === "odd" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); setSpreadMode("odd"); }} type="button">双页阅读（封面独立）</button>
                      <button className={spreadMode === "even" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); setSpreadMode("even"); }} type="button">双页并排</button>
                      <button onClick={() => { setViewMenuOpen(false); rotatePdfClockwise(); }} type="button">
                        顺时针旋转 (当前 {pdfRotation}°)
                      </button>
                      <div className="dropdown-divider" />
                      <div className="dropdown-section-title">纸张色调</div>
                      <button className={readerTheme === "light" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); setReaderTheme("light"); }} type="button">纯净白底</button>
                      <button className={readerTheme === "warm" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); setReaderTheme("warm"); }} type="button">护眼米黄</button>
                      <button className={readerTheme === "dark" ? "selected" : ""} onClick={() => { setViewMenuOpen(false); setReaderTheme("dark"); }} type="button">深色夜间</button>
                    </div>
                  )}
                </div>

                <span className="toolbar-divider" aria-hidden="true" />

                <div className="toolbar-segmented-tools" role="group" aria-label="阅读与批注工具">
                  <button
                    type="button"
                    className={`toolbar-icon-btn ${pdfSessionState.activeTool === "pointer" ? "active" : ""}`}
                    onClick={() => pdfActionsRef.current.setActiveTool("pointer")}
                    title="选择文本与批注"
                    aria-label="选择工具"
                  >
                    <MousePointer2 size={14} />
                  </button>
                  <button
                    type="button"
                    className={`toolbar-icon-btn ${pdfSessionState.activeTool === "pan" ? "active" : ""}`}
                    onClick={() => pdfActionsRef.current.setActiveTool("pan")}
                    title="抓手拖拽页面"
                    aria-label="抓手工具"
                  >
                    <Hand size={14} />
                  </button>
                  <button
                    type="button"
                    className={`toolbar-icon-btn ${pdfSessionState.activeTool === "snapshot" ? "active" : ""}`}
                    onClick={() => pdfActionsRef.current.setActiveTool("snapshot")}
                    title="框选图表/公式截图标注"
                    aria-label="框选区域工具"
                  >
                    <Camera size={14} />
                  </button>
                  <button
                    type="button"
                    className={`toolbar-icon-btn ${currentPageBookmark ? "active" : ""}`}
                    onClick={togglePageBookmark}
                    disabled={!activeFile}
                    title={currentPageBookmark ? `取消第 ${page} 页书签` : `收藏第 ${page} 页`}
                    aria-label="书签当前页"
                  >
                    <Bookmark size={14} />
                  </button>
                </div>
              </div>

              {/* Right: Inline Logically Search Box, Read Status, File Actions, Focus, Inspector Toggle */}
              <div className="pdf-toolbar-group pdf-toolbar-right-actions">
                <div className="toolbar-search-container">
                  <div className={`lg-toolbar-search${pdfSearchQuery.trim() ? " has-query" : ""}`}>
                    <Search size={13} />
                    <input
                      ref={pdfSearchInputRef}
                      value={pdfSearchQuery}
                      onFocus={() => {
                        if (pdfSearchQuery.trim()) {
                          setSearchResultsOpen(true);
                        }
                      }}
                      onChange={(event) => {
                        const val = event.target.value;
                        setPdfSearchQuery(val);
                        setPdfSearchIndex(0);
                        setSearchResultsOpen(Boolean(val.trim()));
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          jumpToPdfSearchMatch(activePdfSearchIndex + (event.shiftKey ? -1 : 1));
                        } else if (event.key === "Escape") {
                          setSearchResultsOpen(false);
                        }
                      }}
                      placeholder="搜索正文..."
                      aria-label="搜索 PDF 正文"
                    />
                    {pdfSearchQuery.trim() && (
                      <>
                        <span className="search-count-badge">
                          {pdfSearchMatches.length ? `${activePdfSearchIndex + 1}/${pdfSearchMatches.length}` : "0"}
                        </span>
                        <button
                          onClick={() => jumpToPdfSearchMatch(activePdfSearchIndex - 1)}
                          disabled={pdfSearchMatches.length === 0}
                          type="button"
                          className="search-nav-btn"
                          aria-label="上一处匹配"
                        >
                          <ChevronLeft size={12} />
                        </button>
                        <button
                          onClick={() => jumpToPdfSearchMatch(activePdfSearchIndex + 1)}
                          disabled={pdfSearchMatches.length === 0}
                          type="button"
                          className="search-nav-btn"
                          aria-label="下一处匹配"
                        >
                          <ChevronRight size={12} />
                        </button>
                        <button
                          onClick={() => {
                            setPdfSearchQuery("");
                            setSearchResultsOpen(false);
                          }}
                          type="button"
                          className="search-close-btn"
                          aria-label="清空正文搜索"
                        >
                          <X size={12} />
                        </button>
                      </>
                    )}
                  </div>
                  {searchResultsOpen && pdfSearchQuery.trim() && (
                    <div className="lg-search-popover" role="region" aria-label="正文搜索结果">
                      <div className="lg-search-popover-header">
                        <span>正文匹配 ({pdfSearchMatches.length})</span>
                        <button type="button" className="icon-button" onClick={() => setSearchResultsOpen(false)} aria-label="关闭搜索结果">
                          <X size={13} />
                        </button>
                      </div>
                      <div className="pdf-search-result-list">
                        {pdfSearchMatches.length === 0 ? (
                          <p className="pdf-nav-empty">
                            {pdfSessionState.ready && pdfSessionState.searchStatus === "searching"
                              ? "正在 PDF 正文中检索..."
                              : pdfSessionState.ready || activeFile?.parsed_text
                                ? "没有找到匹配片段。"
                                : "正在等待 PDF 加载或尚未解析正文。"}
                          </p>
                        ) : (
                          pdfSearchMatches.slice(0, 60).map((match, index) => (
                            <button
                              className={index === activePdfSearchIndex ? "selected" : ""}
                              key={`${match.pageNumber}-${match.index}-${index}`}
                              onClick={() => jumpToPdfSearchMatch(index)}
                              type="button"
                            >
                              <strong>第 {match.pageNumber} 页 · 匹配 {index + 1}</strong>
                              <span>{match.snippet}</span>
                            </button>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <label className="toolbar-pills-select" title="阅读状态">
                  <select aria-label="阅读状态" value={paper.read_status} disabled={working} onChange={(event) => updateReadStatus(event.target.value)}>
                    {READ_STATUS_OPTIONS.map((opt) => (
                      <option value={opt.value} key={opt.value}>{opt.label}</option>
                    ))}
                  </select>
                </label>

                <div className="toolbar-dropdown-container">
                  <button
                    className={`toolbar-icon-btn ${parseMenuOpen ? "active" : ""}`}
                    onClick={() => {
                      setNavMenuOpen(false);
                      setViewMenuOpen(false);
                      setSearchResultsOpen(false);
                      setParseMenuOpen((open) => !open);
                    }}
                    type="button"
                    title="文件与解析"
                    aria-label="更多文件操作"
                  >
                    <MoreHorizontal size={15} />
                  </button>
                  {parseMenuOpen && (
                    <div className="toolbar-dropdown-menu" style={{ right: 0, left: "auto" }}>
                      <div className="dropdown-section-title">解析与文件</div>
                      <button onClick={() => { setParseMenuOpen(false); parseCurrentPaper().catch((err) => setMessage(err.message)); }} disabled={working || !activeFile || activeFileIsRemote} type="button">重新解析 PDF</button>
                      {files.length > 1 && (
                        <>
                          <div className="dropdown-divider" />
                          <div className="dropdown-section-title">切换 PDF 附件</div>
                          {files.map((file, idx) => (
                            <button
                              key={file.id}
                              className={file.id === activeFile?.id ? "selected" : ""}
                              onClick={() => {
                                setParseMenuOpen(false);
                                setSelectedFileId(file.id);
                              }}
                              type="button"
                            >
                              {fileDisplayName(file, idx)}
                            </button>
                          ))}
                        </>
                      )}
                      <div className="dropdown-divider" />
                      <div className="dropdown-section-title">文件管理</div>
                      {activeFileIsRemote && (
                        <button onClick={() => { setParseMenuOpen(false); downloadMendeleyFileForCurrentPaper().catch((err) => setMessage(err.message)); }} disabled={working || activeFileDownloading} type="button">下载 Mendeley PDF</button>
                      )}
                      <button onClick={() => { setParseMenuOpen(false); attachFileInput.current?.click(); }} disabled={working} type="button">关联 PDF 文件</button>
                      {paper.arxiv_id && files.length === 0 && (
                        <button onClick={() => { setParseMenuOpen(false); downloadArxivPdfForCurrentPaper().catch((err) => setMessage(err.message)); }} disabled={working} type="button">下载 arXiv PDF</button>
                      )}
                    </div>
                  )}
                </div>

                <button
                  className={`toolbar-icon-btn ${readerFocusMode ? "active" : ""}`}
                  onClick={() => setReaderFocusMode((v) => !v)}
                  type="button"
                  title={readerFocusMode ? "退出专注阅读" : "专注阅读模式"}
                  aria-label="专注阅读"
                >
                  {readerFocusMode ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
                </button>

                {assistantCollapsed && (
                  <button
                    className="toolbar-icon-btn"
                    onClick={() => setAssistantCollapsed(false)}
                    type="button"
                    title="展开右侧信息与批注"
                    aria-label="展开右侧面板"
                  >
                    <PanelRight size={15} />
                  </button>
                )}
              </div>
            </div>

            <EmbedPdfStage
              fileUrl={fileUrl}
              fileName={activeFile?.original_name}
              fileHash={activeFile?.file_hash ?? null}
              hasExtractableText={
                activeFile ? Boolean(activeFile.parsed_text?.trim()) || activeFile.parse_status !== "done" : true
              }
              isRemote={activeFileIsRemote}
              remoteDownloading={activeFileDownloading}
              readerTheme={readerTheme}
              annotations={activeFileAnnotations}
              onAnnotationAlignmentsChange={setAnnotationAlignments}
              working={working}
              translationWorking={translationWorking}
              annotationWorking={annotationWorking}
              onRetry={() => setPdfRenderKey((value) => value + 1)}
              onParse={() => {
                parseCurrentPaper().catch((err) => setMessage(err instanceof Error ? err.message : String(err)));
              }}
              onAttachPdf={() => attachFileInput.current?.click()}
              onDownloadRemote={() => {
                downloadMendeleyFileForCurrentPaper().catch((err) => setMessage(err instanceof Error ? err.message : String(err)));
              }}
              onDownloadArxivPdf={
                paper.arxiv_id && files.length === 0
                  ? () => {
                      downloadArxivPdfForCurrentPaper().catch((err) => setMessage(err instanceof Error ? err.message : String(err)));
                    }
                  : undefined
              }
              onTranslateSelection={(text) => void doTranslateSelection(text)}
              onSaveSelectionAnnotation={saveSelectionAnnotation}
              onTranslateAndSave={doTranslateAndSave}
              onQuickUpdateAnnotationColor={quickUpdateAnnotationColor}
              onEditAnnotation={beginEditAnnotation}
              onDeleteAnnotation={(annotation) => void deleteAnnotation(annotation)}
              onJumpToReference={jumpToReference}
              onMessage={setMessage}
            />
          </section>

          <aside ref={assistantPaneRef} className="assistant-pane" data-tour-id="reader-assistant">
            <div className="lg-inspector-top">
              <div className="assistant-tabs assistant-tabs-compact" role="tablist" aria-label="论文面板切换" data-tour-id="reader-assistant-tabs">
                <button
                  className={assistantView === "metadata" ? "selected" : ""}
                  onClick={() => setAssistantView("metadata")}
                  type="button"
                >
                  文献信息
                </button>
                <button
                  className={assistantView === "annotations" ? "selected" : ""}
                  onClick={() => setAssistantView("annotations")}
                  type="button"
                >
                  批注与笔记
                  {allAnnotationsCount > 0 && <span className="lg-tab-count">{allAnnotationsCount}</span>}
                </button>
              </div>
              <div className="lg-inspector-top-actions">
                {readerBusy && <small className="lg-busy-badge">{readerStatusText}</small>}
                <button
                  type="button"
                  className="icon-button collapse-button"
                  onClick={() => setAssistantCollapsed(true)}
                  title="收起右侧面板"
                  aria-label="收起右侧面板"
                >
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>

            {(translationWorking || translation) && (
              <div className="quick-translation-card" data-testid="quick-translation-card">
                <div className="quick-translation-header">
                  <strong>
                    {translationWorking ? <Loader2 size={13} className="spin" /> : <Wand2 size={13} />}
                    {translationWorking ? "正在翻译划词..." : "划词译文"}
                  </strong>
                  <div className="quick-translation-actions">
                    {selectedText.trim() && (
                      <button
                        type="button"
                        onClick={() => void saveSelectionAnnotation({ text: selectedText, translation })}
                        disabled={annotationWorking || translationWorking}
                      >
                        存为批注
                      </button>
                    )}
                    {onAskAgent && selectedText.trim() && (
                      <button
                        type="button"
                        onClick={() =>
                          onAskAgent({
                            paperId: paper.id,
                            paperTitle: paper.title || `论文 #${paper.id}`,
                            fileId: activeFile?.id ?? null,
                            pageNumber: page,
                            selectedText: selectedText.trim()
                          })
                        }
                      >
                        Ask AI
                      </button>
                    )}
                    <button type="button" className="icon-button" onClick={() => setTranslation("")} aria-label="关闭译文卡片">
                      <X size={13} />
                    </button>
                  </div>
                </div>
                {selectedText.trim() && <p className="quick-translation-source">{selectedText.trim().slice(0, 220)}</p>}
                <div className="quick-translation-body">
                  {translation ? <MarkdownContent content={translation} /> : "正在等待译文返回..."}
                </div>
              </div>
            )}

            <div className="assistant-workspace">
              <div className="assistant-subnav-container">
                {assistantView === "metadata" && (
                  <section className="panel metadata-panel" data-tour-id="reader-metadata">
                    <label>
                      标题
                      <input value={metaDraft.title} onChange={(event) => setMetaDraft({ ...metaDraft, title: event.target.value })} />
                    </label>
                    <label>
                      作者
                      <textarea
                        className="authors-editor"
                        value={metaDraft.authorsText}
                        onChange={(event) => setMetaDraft({ ...metaDraft, authorsText: event.target.value })}
                        placeholder="每行一个作者"
                      />
                    </label>
                    <div className="metadata-grid">
                      <label>
                        年份
                        <input value={metaDraft.year} onChange={(event) => setMetaDraft({ ...metaDraft, year: event.target.value })} />
                      </label>
                      <label>
                        阅读状态
                        <select value={metaDraft.readStatus} onChange={(event) => setMetaDraft({ ...metaDraft, readStatus: event.target.value })}>
                          {READ_STATUS_OPTIONS.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <label>
                      期刊 / 会议
                      <input value={metaDraft.venue} onChange={(event) => setMetaDraft({ ...metaDraft, venue: event.target.value })} />
                    </label>
                    <div className="metadata-grid">
                      <label>
                        DOI
                        <input value={metaDraft.doi} onChange={(event) => setMetaDraft({ ...metaDraft, doi: event.target.value })} />
                      </label>
                      <label>
                        arXiv
                        <input value={metaDraft.arxivId} onChange={(event) => setMetaDraft({ ...metaDraft, arxivId: event.target.value })} />
                      </label>
                    </div>
                    <label>
                      摘要
                      <textarea
                        className="abstract-editor"
                        value={metaDraft.abstract}
                        onChange={(event) => setMetaDraft({ ...metaDraft, abstract: event.target.value })}
                      />
                    </label>
                    <div className="metadata-grid">
                      <label>
                        标签
                        <textarea
                          className="taxonomy-editor"
                          value={metaDraft.tagsText}
                          onChange={(event) => setMetaDraft({ ...metaDraft, tagsText: event.target.value })}
                          placeholder="每行一个标签"
                        />
                      </label>
                      <label>
                        集合
                        <textarea
                          className="taxonomy-editor"
                          value={metaDraft.collectionsText}
                          onChange={(event) => setMetaDraft({ ...metaDraft, collectionsText: event.target.value })}
                          placeholder="每行一个集合"
                        />
                      </label>
                    </div>
                    <div className="metadata-actions">
                      <button type="button" onClick={previewMetadataCandidate} disabled={working || (!metaDraft.doi.trim() && !metaDraft.arxivId.trim() && !metaDraft.title.trim())} title="查看 DOI、arXiv 或标题匹配到的候选元数据">
                        {working ? <Loader2 className="spin" size={14} /> : <Search size={14} />}
                        预览候选
                      </button>
                      <button type="button" onClick={enrichMetadata} disabled={working || (!metaDraft.doi.trim() && !metaDraft.arxivId.trim() && !metaDraft.title.trim())} title="根据 DOI、arXiv 或标题补全空字段">
                        {working ? <Loader2 className="spin" size={14} /> : <Sparkles size={14} />}
                        补全元数据
                      </button>
                      <button type="button" onClick={inferTitleFromPdf} disabled={working || files.length === 0} title="从当前文献关联的 PDF 元数据或首页正文识别论文标题">
                        {working ? <Loader2 className="spin" size={14} /> : <FileCheck2 size={14} />}
                        识别标题
                      </button>
                      <button type="button" className="primary-action metadata-save-btn" onClick={saveMetadata} disabled={working}>
                        <Save size={14} />
                        保存论文信息
                      </button>
                    </div>
                    {metadataCandidate && (
                      <div className="metadata-candidate">
                        <div className="metadata-candidate-heading">
                          <strong>
                            候选来源：{metadataSourceLabel(String(metadataCandidate.candidate.source || "auto"))} · {metadataMatchedByLabel(String(metadataCandidate.candidate.matchedBy || ""))}
                          </strong>
                          {typeof metadataCandidate.candidate.confidence === "number" && <span>可信度 {Math.round(Number(metadataCandidate.candidate.confidence) * 100)}%</span>}
                        </div>
                        <div className="metadata-candidate-list">
                          {metadataCandidate.diff.slice(0, 7).map((item) => (
                            <div className={item.wouldApply ? "will-apply" : ""} key={item.field}>
                              <span>{metadataFieldLabel(item.field)}</span>
                              <p>{metadataValuePreview(item.candidate)}</p>
                              <small>{item.wouldApply ? "将填入空字段" : item.changed ? "已有内容，默认不覆盖" : "内容一致"}</small>
                            </div>
                          ))}
                        </div>
                        <div className="metadata-candidate-actions">
                          <button type="button" onClick={() => applyMetadataEnrichment(false)} disabled={working}>
                            <Sparkles size={14} />
                            填空字段
                          </button>
                          <button type="button" className="danger-outline-button" onClick={() => applyMetadataEnrichment(true)} disabled={working}>
                            覆盖应用
                          </button>
                        </div>
                      </div>
                    )}
                  </section>
                )}

                {assistantView === "annotations" && (
                  <section className="panel annotations lg-notes-panel" data-tour-id="reader-annotations">
                    <div className="lg-notes-controls">
                      <div className="lg-notes-search-row">
                        <label className="lg-notes-search-box">
                          <Search size={13} />
                          <input
                            value={annotationSearchQuery}
                            onChange={(event) => setAnnotationSearchQuery(event.target.value)}
                            placeholder="搜索批注与笔记..."
                            aria-label="搜索批注与笔记"
                          />
                          {annotationSearchQuery && (
                            <button
                              type="button"
                              className="lg-clear-input-btn"
                              onClick={() => setAnnotationSearchQuery("")}
                              aria-label="清空批注搜索"
                            >
                              <X size={12} />
                            </button>
                          )}
                        </label>
                        <button
                          type="button"
                          className="lg-notes-export-btn"
                          onClick={exportAnnotationsMarkdown}
                          disabled={filteredAnnotations.length === 0}
                          title="导出批注为 Markdown"
                          aria-label="导出批注"
                        >
                          <Download size={14} />
                        </button>
                      </div>

                      <div className="lg-color-filter-row" role="group" aria-label="按颜色筛选批注">
                        <span className="lg-color-filter-label">按颜色筛选：</span>
                        <div className="lg-color-dots">
                          {annotationFilterColors.map((color) => {
                            const active = annotationColorFilter?.toLowerCase() === color.toLowerCase();
                            return (
                              <button
                                key={color}
                                type="button"
                                className={`lg-color-dot${active ? " active" : ""}`}
                                style={{ backgroundColor: color }}
                                title={active ? "点击取消颜色筛选" : `筛选颜色 ${color}`}
                                aria-pressed={active}
                                onClick={() =>
                                  setAnnotationColorFilter((prev) =>
                                    prev?.toLowerCase() === color.toLowerCase() ? null : color
                                  )
                                }
                              />
                            );
                          })}
                          {(annotationColorFilter || annotationSearchQuery.trim()) && (
                            <button
                              type="button"
                              className="lg-filter-reset"
                              onClick={() => {
                                setAnnotationColorFilter(null);
                                setAnnotationSearchQuery("");
                              }}
                            >
                              清除
                            </button>
                          )}
                        </div>
                      </div>
                    </div>

                    {allAnnotationsCount === 0 ? (
                      <div className="lg-notes-empty">
                        <FileText size={20} strokeWidth={1.6} />
                        <strong>还没有批注或笔记</strong>
                        <span>在 PDF 中划选文本即可高亮或翻译，也可以在下方记一条速记。</span>
                      </div>
                    ) : filteredAnnotations.length === 0 ? (
                      <div className="lg-notes-empty">
                        <Search size={18} strokeWidth={1.6} />
                        <strong>没有匹配的批注</strong>
                        <span>尝试更改搜索词或取消颜色筛选。</span>
                      </div>
                    ) : (
                      <div className="lg-notes-list">
                        {filteredAnnotations.map((annotation) => {
                          const draft = editingAnnotationId === annotation.id ? annotationDraft : null;
                          const badgeColor = annotation.color || "#fde047";
                          const isCurrentFileAnnotation = !annotation.file_id || annotation.file_id === activeFile?.id;
                          const alignment = isCurrentFileAnnotation ? annotationAlignments[annotation.id] : undefined;
                          const displayPage =
                            alignment?.status === "reanchored" && alignment.pageNumber
                              ? alignment.pageNumber
                              : annotationPageNumber(annotation);
                          return (
                            <div key={annotation.id} className={`annotation-card lg-annotation-card ${draft ? "editing" : ""}`}>
                              {draft ? (
                                <div className="annotation-edit-form">
                                  <div className="annotation-edit-grid">
                                    <label>
                                      页码
                                      <input
                                        type="number"
                                        min="1"
                                        value={draft.pageNumber}
                                        onChange={(event) => setAnnotationDraft({ ...draft, pageNumber: event.target.value })}
                                      />
                                    </label>
                                    <label>
                                      颜色
                                      <input
                                        type="color"
                                        value={draft.color}
                                        onChange={(event) => setAnnotationDraft({ ...draft, color: event.target.value })}
                                      />
                                    </label>
                                  </div>
                                  <label>
                                    原文
                                    <textarea
                                      value={draft.text}
                                      onChange={(event) => setAnnotationDraft({ ...draft, text: event.target.value })}
                                    />
                                  </label>
                                  <label>
                                    翻译
                                    <textarea
                                      value={draft.translation}
                                      onChange={(event) => setAnnotationDraft({ ...draft, translation: event.target.value })}
                                    />
                                  </label>
                                  <label>
                                    笔记
                                    <textarea
                                      value={draft.note}
                                      onChange={(event) => setAnnotationDraft({ ...draft, note: event.target.value })}
                                    />
                                  </label>
                                  <div className="annotation-actions">
                                    <button type="button" className="primary-action" onClick={saveEditedAnnotation} disabled={annotationWorking}>
                                      <Save size={13} />
                                      保存
                                    </button>
                                    <button type="button" onClick={cancelEditAnnotation} disabled={annotationWorking}>
                                      <X size={13} />
                                      取消
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <>
                                  <div className="annotation-card-header">
                                    <span className="lg-annotation-meta">
                                      <i className="lg-annotation-swatch" style={{ backgroundColor: badgeColor }} aria-hidden="true" />
                                      <span>第 {displayPage || "-"} 页 · {sourceLabel(annotation.source)}</span>
                                      {alignment?.status === "stale" && (
                                        <span
                                          className="lg-annotation-status is-stale"
                                          title="原批注文本在当前版本 PDF 中未匹配到，已隐藏错位高亮"
                                        >
                                          位置已过期
                                        </span>
                                      )}
                                      {alignment?.status === "reanchored" && (
                                        <span
                                          className="lg-annotation-status is-reanchored"
                                          title="原批注位置在当前 PDF 中发生了移动，已按正文文本自动重定位"
                                        >
                                          已重定位
                                        </span>
                                      )}
                                    </span>
                                    <div className="annotation-actions">
                                      <button type="button" onClick={() => jumpToAnnotation(annotation)} disabled={annotationWorking} title="跳转到正文位置">
                                        定位
                                      </button>
                                      <button type="button" onClick={() => beginEditAnnotation(annotation)} disabled={annotationWorking} title="编辑批注">
                                        <Pencil size={12} />
                                      </button>
                                      <button type="button" className="danger-button" onClick={() => deleteAnnotation(annotation)} disabled={annotationWorking} title="删除批注">
                                        <Trash2 size={12} />
                                      </button>
                                    </div>
                                  </div>
                                  <p className="lg-annotation-quote">{annotation.text}</p>
                                  {annotation.translation && <em className="lg-annotation-translation">{annotation.translation}</em>}
                                  {annotation.note && <strong className="lg-annotation-note">{annotation.note}</strong>}
                                </>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </section>
                )}
              </div>
            </div>

            {/* Bottom Quick Note & Ask AI Composer (Logically Notes footer) */}
            {assistantView === "annotations" && (
            <footer className="lg-inspector-composer">
              <div className="lg-quick-note-box">
                <textarea
                  ref={quickNoteInputRef}
                  rows={2}
                  value={quickNoteText}
                  onChange={(event) => setQuickNoteText(event.target.value)}
                  onKeyDown={(event) => {
                    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
                      event.preventDefault();
                      void saveQuickNote();
                    }
                  }}
                  placeholder={selectedText.trim() ? `为选中文本记一条笔记（第 ${page} 页）...` : `记一条快速笔记（第 ${page} 页）...`}
                  disabled={annotationWorking}
                />
                <div className="lg-quick-note-footer">
                  <div className="lg-quick-note-left">
                    <button
                      type="button"
                      className={`lg-ask-ai-pill${leftAiOpen ? " active" : ""}`}
                      onClick={handleQuickAskAi}
                      title="展开 AI 助手或直接发送问题"
                    >
                      <Sparkles size={12} />
                      <span>Ask AI</span>
                    </button>
                    <div className="lg-quick-color-row" role="group" aria-label="快捷笔记高亮颜色">
                      {ANNOTATION_COLORS.map((color) => (
                        <button
                          key={color}
                          type="button"
                          className={`lg-quick-color-dot${annotationColor.toLowerCase() === color.toLowerCase() ? " selected" : ""}`}
                          style={{ backgroundColor: color }}
                          onClick={() => setAnnotationColor(color)}
                          title={`高亮颜色 ${color}`}
                          aria-label={`选择颜色 ${color}`}
                        />
                      ))}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="lg-quick-save-btn"
                    onClick={() => void saveQuickNote()}
                    disabled={annotationWorking || !quickNoteText.trim()}
                    title="保存笔记 (Cmd/Ctrl + Enter)"
                    aria-label="保存快速笔记"
                  >
                    <Send size={13} />
                  </button>
                </div>
              </div>
            </footer>
            )}
          </aside>
        </div>
      </EmbedPdfSessionProvider>
      {confirmDialog.dialog}
    </>
  );
}
