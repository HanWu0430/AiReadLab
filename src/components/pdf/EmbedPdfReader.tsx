import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode
} from "react";
import {
  Viewer,
  DocumentGate,
  copyImage,
  epdfTheme,
  saveFile,
  useDocument,
  useDocuments,
  usePageList
} from "@embedpdf/react/runtime";
import type { OpenInput, PageContextValue } from "@embedpdf/react/runtime";
import { Stage, Scrollbar, stagePlugin, useStage, useStageEvent, useStageState, type Viewpoint } from "@embedpdf/react/stage";
import {
  RenderLayer,
  SnapshotLayer,
  SnapshotMenu,
  renderPlugin,
  useRender,
  useSnapshot
} from "@embedpdf/react/render";
import { PageView } from "@embedpdf/react/page-view";
import { interactionPlugin, useInteraction, useInteractionState } from "@embedpdf/react/interaction";
import {
  SelectionClipboard,
  SelectionHandles,
  SelectionLayer,
  SelectionMenu,
  copySelection,
  selectionPlugin,
  useSelection,
  useSelectionEvent
} from "@embedpdf/react/selection";
import { SearchLayer, searchPlugin, useSearch, useSearchHits, useSearchState } from "@embedpdf/react/search";
import type { SearchHit } from "@embedpdf/plugin-search";
import { LinkLayer, linkPlugin, useLink } from "@embedpdf/react/link";
import { outlinePlugin, useOutline, useOutlineState } from "@embedpdf/react/outline";
import {
  ArrowLeft,
  Camera,
  Check,
  Copy,
  Download,
  ExternalLink,
  Highlighter,
  KeyRound,
  Loader2,
  Pencil,
  Save,
  Trash2,
  Wand2,
  X
} from "lucide-react";
import { ANNOTATION_COLORS } from "../../constants";
import type { Paper } from "../../types";
import type {
  LocalAnnotationPosition,
  PdfInteractionTool,
  PdfPageLayout,
  PdfReaderTheme,
  PdfSearchMatch,
  PdfSpreadMode,
  PdfViewMode
} from "../../ui-types";
import { colorWithAlpha, openExternalUrl } from "../../lib/utils";
import { getSharedEmbedPdfEngine } from "./embedpdf-engine";
import {
  applyAnnotationPositionResolutions,
  attachStageShiftWheelPan,
  buildAnnotationVerificationQueries,
  buildEmbedOutlineItems,
  buildNormalizedPositionFromPageRects,
  buildSavedPageHighlightSegments,
  extractCitationNumberFromSelection,
  fromEmbedPdfZoomMode,
  hitTestAnnotationAtNormalizedPoint,
  mapSearchHitsToMatches,
  parseSavedAnnotationPosition,
  resolveAnnotationFromSearchHits,
  resolveInitialAnnotationPosition,
  toEmbedPdfFlow,
  toEmbedPdfRotation,
  toEmbedPdfZoomSpec,
  type AnnotationPositionResolution,
  type EmbedOutlineEntry
} from "./embedpdf-helpers";
import { PdfStatusPlaceholder } from "./PdfPlaceholders";

type AnnotationItem = NonNullable<Paper["annotations"]>[number];

function annotationVerificationCacheKey(annotation: AnnotationItem, fileHash?: string | null): string {
  const pos = parseSavedAnnotationPosition(annotation.position);
  const posSig = pos
    ? `${pos.pageNumber}:${pos.geometry ?? ""}:${pos.fileHash ?? ""}:${pos.rects.length}:${pos.rects[0]?.x ?? ""},${pos.rects[0]?.y ?? ""}`
    : "none";
  return `${annotation.id}|${fileHash?.trim() ?? ""}|${posSig}|${annotation.text.trim()}`;
}

export type JumpHistoryEntry = {
  pageNumber: number;
  viewpoint: Viewpoint;
};

export type EmbedPdfBridgeState = {
  ready: boolean;
  loadingSlow: boolean;
  currentPage: number;
  totalPages: number | null;
  zoomLevel: number;
  viewMode: PdfViewMode;
  activeTool: PdfInteractionTool;
  outlineItems: EmbedOutlineEntry[];
  outlineLoading: boolean;
  searchMatches: PdfSearchMatch[];
  searchStatus: string;
  activeSearchHitIndex: number;
  canJumpBack: boolean;
  jumpBackPage: number | null;
};

export type EmbedPdfSessionActions = {
  goToPage: (pageNumber: number, options?: { behavior?: "smooth" | "instant"; recordHistory?: boolean }) => void;
  previousPage: () => void;
  nextPage: () => void;
  zoomIn: () => void;
  zoomOut: () => void;
  applyZoomOption: (value: string) => void;
  setActiveTool: (tool: PdfInteractionTool) => void;
  jumpBack: () => void;
  searchNext: () => void;
  searchPrevious: () => void;
  goToSearchHit: (index: number) => void;
  activateOutlineItem: (refKey: string) => void;
  clearSelection: () => void;
  recordJumpPoint: () => void;
};

type EmbedPdfSessionContextValue = {
  state: EmbedPdfSessionState;
  actions: EmbedPdfSessionActions;
  activeDocumentReady: boolean;
};

type EmbedPdfSessionState = EmbedPdfBridgeState;

export const DEFAULT_BRIDGE_STATE: EmbedPdfSessionState = {
  ready: false,
  loadingSlow: false,
  currentPage: 1,
  totalPages: null,
  zoomLevel: 1,
  viewMode: "auto",
  activeTool: "pointer",
  outlineItems: [],
  outlineLoading: false,
  searchMatches: [],
  searchStatus: "idle",
  activeSearchHitIndex: -1,
  canJumpBack: false,
  jumpBackPage: null
};

export const NOOP_ACTIONS: EmbedPdfSessionActions = {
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

const EmbedPdfSessionContext = createContext<EmbedPdfSessionContextValue>({
  state: DEFAULT_BRIDGE_STATE,
  actions: NOOP_ACTIONS,
  activeDocumentReady: false
});

export function useEmbedPdfSession() {
  return useContext(EmbedPdfSessionContext);
}

export function EmbedPdfBridgeSync({
  onStateChange,
  actionsRef
}: {
  onStateChange: (state: EmbedPdfBridgeState) => void;
  actionsRef: React.MutableRefObject<EmbedPdfSessionActions>;
}) {
  const { state, actions } = useEmbedPdfSession();
  actionsRef.current = actions;
  const onStateChangeRef = useRef(onStateChange);
  onStateChangeRef.current = onStateChange;

  useEffect(() => {
    onStateChangeRef.current(state);
  }, [state]);

  return null;
}

export type EmbedPdfSessionProps = {
  fileId?: number;
  fileName?: string;
  fileHash?: string | null;
  fileUrl: string | null;
  renderKey: number;
  initialPage: number;
  scale: number;
  viewMode: PdfViewMode;
  pageLayout: PdfPageLayout;
  spreadMode: PdfSpreadMode;
  rotation: number;
  readerTheme: PdfReaderTheme;
  searchQuery: string;
  annotations: AnnotationItem[];
  working: boolean;
  translationWorking: boolean;
  annotationWorking: boolean;
  onPageChange: (page: number) => void;
  onTotalPagesChange: (pages: number) => void;
  onZoomStateChange: (viewMode: PdfViewMode, scale: number) => void;
  onSelectionCaptured: (text: string, position: LocalAnnotationPosition | null, pageNumber: number) => void;
  onTranslateSelection: (text: string) => void;
  onSaveSelectionAnnotation: (payload: {
    text: string;
    position: LocalAnnotationPosition | null;
    pageNumber: number;
    color?: string;
  }) => Promise<boolean>;
  onTranslateAndSave: (payload: {
    text: string;
    position: LocalAnnotationPosition | null;
    pageNumber: number;
  }) => Promise<void>;
  onQuickUpdateAnnotationColor: (annotation: AnnotationItem, color: string) => Promise<void>;
  onEditAnnotation: (annotation: AnnotationItem) => void;
  onDeleteAnnotation: (annotation: AnnotationItem) => void;
  onJumpToReference: (citationNumber: string) => void;
  onRetry: () => void;
  onLoadError: (message: string) => void;
  onMessage: (message: string) => void;
  children: ReactNode;
};

type RuntimeBridgeInternal = {
  stageRef: React.MutableRefObject<ReturnType<typeof useStage> | null>;
  searchRef: React.MutableRefObject<ReturnType<typeof useSearch> | null>;
  outlineRef: React.MutableRefObject<ReturnType<typeof useOutline> | null>;
  selectionRef: React.MutableRefObject<ReturnType<typeof useSelection> | null>;
  interactionRef: React.MutableRefObject<ReturnType<typeof useInteraction> | null>;
  renderRef: React.MutableRefObject<ReturnType<typeof useRender> | null>;
  pushJumpHistory: () => void;
  jumpHistory: JumpHistoryEntry[];
  popJumpHistory: () => void;
  clearJumpHistory: () => void;
  setBridgeState: React.Dispatch<React.SetStateAction<EmbedPdfSessionState>>;
};

export function EmbedPdfSessionProvider(props: EmbedPdfSessionProps) {
  const {
    fileId,
    fileUrl,
    renderKey,
    initialPage,
    scale,
    viewMode,
    pageLayout,
    spreadMode,
    rotation,
    children
  } = props;

  if (!fileUrl) {
    return (
      <EmbedPdfSessionContext.Provider
        value={{
          state: DEFAULT_BRIDGE_STATE,
          actions: NOOP_ACTIONS,
          activeDocumentReady: false
        }}
      >
        {children}
      </EmbedPdfSessionContext.Provider>
    );
  }

  return (
    <EmbedPdfViewerMount
      key={`${fileId ?? "file"}-${fileUrl}-${renderKey}`}
      {...props}
      fileUrl={fileUrl}
      initialPage={initialPage}
      scale={scale}
      viewMode={viewMode}
      pageLayout={pageLayout}
      spreadMode={spreadMode}
      rotation={rotation}
    >
      {children}
    </EmbedPdfViewerMount>
  );
}

function EmbedPdfViewerMount(props: Omit<EmbedPdfSessionProps, "fileUrl"> & { fileUrl: string }) {
  const {
    fileId,
    fileHash,
    fileUrl,
    initialPage,
    scale,
    viewMode,
    pageLayout,
    spreadMode,
    rotation,
    searchQuery,
    onPageChange,
    onTotalPagesChange,
    onZoomStateChange,
    onSelectionCaptured,
    onJumpToReference,
    onRetry,
    onLoadError,
    onMessage,
    children
  } = props;

  const [bridgeState, setBridgeState] = useState<EmbedPdfSessionState>({
    ...DEFAULT_BRIDGE_STATE,
    currentPage: Math.max(1, initialPage),
    zoomLevel: scale,
    viewMode
  });
  const [jumpHistory, setJumpHistory] = useState<JumpHistoryEntry[]>([]);

  const stageRef = useRef<ReturnType<typeof useStage> | null>(null);
  const searchRef = useRef<ReturnType<typeof useSearch> | null>(null);
  const outlineRef = useRef<ReturnType<typeof useOutline> | null>(null);
  const selectionRef = useRef<ReturnType<typeof useSelection> | null>(null);
  const interactionRef = useRef<ReturnType<typeof useInteraction> | null>(null);
  const renderRef = useRef<ReturnType<typeof useRender> | null>(null);

  const engine = useMemo(() => getSharedEmbedPdfEngine(), []);

  // Capture initial stage configuration once per Viewer mount; subsequent updates go via stage.updateSettings().
  const initialFlow = useRef(toEmbedPdfFlow(pageLayout));
  const initialSpread = useRef(spreadMode);
  const initialZoom = useRef(toEmbedPdfZoomSpec(viewMode, scale));
  const initialRotation = useRef(toEmbedPdfRotation(rotation));

  const plugins = useMemo(
    () => [
      stagePlugin({
        flow: initialFlow.current,
        spread: initialSpread.current,
        zoom: initialZoom.current,
        viewRotation: initialRotation.current,
        padding: 24,
        gap: 18,
        minZoom: 0.5,
        maxZoom: 4,
        zoomGestures: true,
        panFallback: true,
        responsive: []
      }),
      renderPlugin(),
      interactionPlugin(),
      selectionPlugin(),
      searchPlugin(),
      linkPlugin(),
      outlinePlugin()
    ],
    []
  );

  const initialDocuments = useMemo(
    () => [
      {
        source: async (signal: AbortSignal): Promise<OpenInput> => {
          const response = await fetch(fileUrl, { signal });
          if (!response.ok) {
            throw new Error(`无法读取 PDF 文件（HTTP ${response.status}）`);
          }
          const bytes = new Uint8Array(await response.arrayBuffer());
          return {
            kind: "bytes",
            id: `paper-file-${fileId ?? "doc"}`,
            bytes
          };
        }
      }
    ],
    [fileId, fileUrl]
  );

  const pushJumpHistory = useCallback(() => {
    const stage = stageRef.current;
    if (!stage) {
      return;
    }
    const pageNumber = stage.getCurrentPageIndex() + 1;
    const viewpoint = stage.getViewpoint();
    setJumpHistory((prev) => {
      const top = prev[prev.length - 1];
      if (top && top.pageNumber === pageNumber && Math.abs(top.viewpoint.anchor.fractionY - viewpoint.anchor.fractionY) < 0.03) {
        return prev;
      }
      return [...prev.slice(-19), { pageNumber, viewpoint }];
    });
  }, []);

  const popJumpHistory = useCallback(() => {
    setJumpHistory((prev) => {
      if (prev.length === 0) {
        return prev;
      }
      const entry = prev[prev.length - 1];
      stageRef.current?.goToPage(entry.pageNumber - 1, {
        viewpoint: entry.viewpoint,
        behavior: "smooth"
      });
      return prev.slice(0, -1);
    });
  }, []);

  const clearJumpHistory = useCallback(() => setJumpHistory([]), []);

  const actions = useMemo<EmbedPdfSessionActions>(
    () => ({
      goToPage: (pageNumber, options) => {
        const stage = stageRef.current;
        if (!stage) {
          return;
        }
        if (options?.recordHistory) {
          pushJumpHistory();
        }
        const total = Math.max(1, stage.getPageCount());
        const bounded = Math.min(Math.max(Math.floor(pageNumber), 1), total);
        stage.goToPage(bounded - 1, { behavior: options?.behavior ?? "smooth" });
      },
      previousPage: () => {
        stageRef.current?.previousPage({ behavior: "smooth" });
      },
      nextPage: () => {
        stageRef.current?.nextPage({ behavior: "smooth" });
      },
      zoomIn: () => {
        stageRef.current?.zoomIn();
      },
      zoomOut: () => {
        stageRef.current?.zoomOut();
      },
      applyZoomOption: (value) => {
        const stage = stageRef.current;
        if (!stage) {
          return;
        }
        if (value === "auto") {
          stage.fitAutomatic();
          return;
        }
        if (value === "fit-page") {
          stage.fitPage();
          return;
        }
        if (value === "fit-width") {
          stage.fitWidth();
          return;
        }
        if (value === "actual") {
          stage.zoomTo(1);
          return;
        }
        const parsed = Number(value);
        if (Number.isFinite(parsed)) {
          stage.zoomTo(Math.max(0.5, Math.min(4, Number(parsed.toFixed(2)))));
        }
      },
      setActiveTool: (tool) => {
        if (tool !== "snapshot") {
          renderRef.current?.clearSnapshot();
        }
        interactionRef.current?.activateTool(tool);
      },
      jumpBack: popJumpHistory,
      searchNext: () => {
        const search = searchRef.current;
        if (!search) {
          return;
        }
        if (search.getHitCount() > 0) {
          pushJumpHistory();
          search.nextHit();
        }
      },
      searchPrevious: () => {
        const search = searchRef.current;
        if (!search) {
          return;
        }
        if (search.getHitCount() > 0) {
          pushJumpHistory();
          search.previousHit();
        }
      },
      goToSearchHit: (index) => {
        const search = searchRef.current;
        if (!search) {
          return;
        }
        if (search.getHitCount() > 0) {
          pushJumpHistory();
          search.goToHit(index);
        }
      },
      activateOutlineItem: (refKey) => {
        const outline = outlineRef.current;
        if (!outline) {
          return;
        }
        const match = outline.list().find((item) => String(item.ref.objectNumber) === refKey);
        if (!match) {
          return;
        }
        pushJumpHistory();
        outline.activate(match.ref);
      },
      clearSelection: () => {
        selectionRef.current?.clear();
        renderRef.current?.clearSnapshot();
      },
      recordJumpPoint: pushJumpHistory
    }),
    [popJumpHistory, pushJumpHistory]
  );

  const runtimeInternal = useMemo<RuntimeBridgeInternal>(
    () => ({
      stageRef,
      searchRef,
      outlineRef,
      selectionRef,
      interactionRef,
      renderRef,
      pushJumpHistory,
      jumpHistory,
      popJumpHistory,
      clearJumpHistory,
      setBridgeState
    }),
    [clearJumpHistory, jumpHistory, popJumpHistory, pushJumpHistory]
  );

  const contextValue = useMemo<EmbedPdfSessionContextValue>(
    () => ({
      state: {
        ...bridgeState,
        canJumpBack: jumpHistory.length > 0,
        jumpBackPage: jumpHistory[jumpHistory.length - 1]?.pageNumber ?? null
      },
      actions,
      activeDocumentReady: bridgeState.ready
    }),
    [actions, bridgeState, jumpHistory]
  );

  return (
    <EmbedPdfSessionContext.Provider value={contextValue}>
      <Viewer
        engine={engine}
        plugins={plugins}
        initialDocuments={initialDocuments}
        renderError={() => {
          return (
            <PdfStatusPlaceholder
              status="error"
              fileName={props.fileName}
              fileUrl={fileUrl}
              onRetry={onRetry}
            />
          );
        }}
      >
        <EmbedPdfController
          internal={runtimeInternal}
          fileHash={fileHash}
          initialPage={initialPage}
          pageLayout={pageLayout}
          spreadMode={spreadMode}
          rotation={rotation}
          searchQuery={searchQuery}
          onPageChange={onPageChange}
          onTotalPagesChange={onTotalPagesChange}
          onZoomStateChange={onZoomStateChange}
          onSelectionCaptured={onSelectionCaptured}
          onLoadError={onLoadError}
          onMessage={onMessage}
          onJumpToReference={onJumpToReference}
        />
        {children}
      </Viewer>
    </EmbedPdfSessionContext.Provider>
  );
}

function EmbedPdfController({
  internal,
  fileHash,
  initialPage,
  pageLayout,
  spreadMode,
  rotation,
  searchQuery,
  onPageChange,
  onTotalPagesChange,
  onZoomStateChange,
  onSelectionCaptured,
  onLoadError
}: {
  internal: RuntimeBridgeInternal;
  fileHash?: string | null;
  initialPage: number;
  pageLayout: PdfPageLayout;
  spreadMode: PdfSpreadMode;
  rotation: number;
  searchQuery: string;
  onPageChange: (page: number) => void;
  onTotalPagesChange: (pages: number) => void;
  onZoomStateChange: (viewMode: PdfViewMode, scale: number) => void;
  onSelectionCaptured: (text: string, position: LocalAnnotationPosition | null, pageNumber: number) => void;
  onLoadError: (message: string) => void;
  onMessage: (message: string) => void;
  onJumpToReference: (citationNumber: string) => void;
}) {
  const doc = useDocument();
  const pageList = usePageList();
  const stage = useStage();
  const search = useSearch();
  const outline = useOutline();
  const selection = useSelection();
  const interaction = useInteraction();
  const render = useRender();

  const stageState = useStageState();
  const outlineState = useOutlineState();
  const searchState = useSearchState();
  const interactionState = useInteractionState();
  const allSearchHits = useSearchHits();

  internal.stageRef.current = stage;
  internal.searchRef.current = search;
  internal.outlineRef.current = outline;
  internal.selectionRef.current = selection;
  internal.interactionRef.current = interaction;
  internal.renderRef.current = render;

  const initialPageAppliedRef = useRef(false);
  const ready = doc.status === "ready" && pageList.length > 0;
  const callbacksRef = useRef({
    fileHash,
    onPageChange,
    onTotalPagesChange,
    onZoomStateChange,
    onSelectionCaptured,
    onLoadError
  });
  callbacksRef.current = {
    fileHash,
    onPageChange,
    onTotalPagesChange,
    onZoomStateChange,
    onSelectionCaptured,
    onLoadError
  };

  // Slow-load indicator timer
  useEffect(() => {
    if (doc.status !== "loading") {
      internal.setBridgeState((prev) => (prev.loadingSlow ? { ...prev, loadingSlow: false } : prev));
      return;
    }
    const timer = window.setTimeout(() => {
      internal.setBridgeState((prev) => ({ ...prev, loadingSlow: true }));
    }, 4500);
    return () => window.clearTimeout(timer);
  }, [doc.status, internal]);

  // Report document load errors
  useEffect(() => {
    if (doc.status === "error" && doc.error) {
      callbacksRef.current.onLoadError(doc.error.message || "PDF 渲染引擎加载失败");
    }
  }, [doc.error, doc.status]);

  // Load outline & jump to restored page once ready
  useEffect(() => {
    if (!ready) {
      return;
    }
    callbacksRef.current.onTotalPagesChange(pageList.length);
    void outline.ensureLoaded().catch(() => {});
    if (!initialPageAppliedRef.current) {
      initialPageAppliedRef.current = true;
      const targetIndex = Math.min(Math.max(Math.floor(initialPage) - 1, 0), pageList.length - 1);
      if (targetIndex > 0) {
        stage.goToPage(targetIndex, { behavior: "instant" });
      }
    }
  }, [initialPage, outline, pageList.length, ready, stage]);

  // Sync stage settings (layout / spread / rotation)
  useEffect(() => {
    if (!ready) {
      return;
    }
    stage.updateSettings({
      flow: toEmbedPdfFlow(pageLayout),
      spread: spreadMode,
      viewRotation: toEmbedPdfRotation(rotation)
    });
  }, [pageLayout, ready, rotation, spreadMode, stage]);

  // Sync page changes back to PaperWorkspace
  useStageEvent(
    (cap) => cap.onPageChanged,
    (event) => {
      if (!ready || !initialPageAppliedRef.current) {
        return;
      }
      callbacksRef.current.onPageChange(event.pageIndex + 1);
    }
  );

  // Sync zoom changes back to PaperWorkspace
  useStageEvent(
    (cap) => cap.onZoomChanged,
    (event) => {
      if (!ready) {
        return;
      }
      callbacksRef.current.onZoomStateChange(fromEmbedPdfZoomMode(event.mode), Number(event.level.toFixed(2)));
    }
  );

  // Sync text selection commits back to PaperWorkspace assistant
  useSelectionEvent(
    (cap) => cap.onCommitted,
    () => {
      if (!ready) {
        return;
      }
      void (async () => {
        try {
          const text = (await selection.readText()).trim();
          if (!text) {
            return;
          }
          const pages = selection.listSelectedPages();
          const targetRef = pages[pages.length - 1] ?? stage.getCurrentPage();
          const pageInfo = targetRef
            ? pageList.find((item) => item.ref.objectNumber === targetRef.objectNumber)
            : undefined;
          const rects = targetRef ? selection.listRects(targetRef) : [];
          const pageNumber = pageInfo ? pageInfo.index + 1 : stage.getCurrentPageIndex() + 1;
          const position =
            pageInfo && rects.length > 0
              ? buildNormalizedPositionFromPageRects(
                  rects,
                  pageNumber,
                  pageInfo.size,
                  "pdfium-text",
                  callbacksRef.current.fileHash
                )
              : null;
          callbacksRef.current.onSelectionCaptured(text, position, pageNumber);
        } catch {
          // Ignore cancelled text reads when selection clears mid-flight.
        }
      })();
    }
  );

  // Sync search query to EmbedPDF SearchCapability
  useEffect(() => {
    if (!ready) {
      return;
    }
    const trimmed = searchQuery.trim();
    if (!trimmed) {
      search.clear();
      return;
    }
    const timer = window.setTimeout(() => {
      void search.search({ text: trimmed, matchCase: false }).catch(() => {});
    }, 150);
    return () => window.clearTimeout(timer);
  }, [ready, search, searchQuery]);

  // Memoize derived outline and search matches for UI panels
  const outlineItems = useMemo(
    () => buildEmbedOutlineItems(outlineState.items, pageList),
    [outlineState.items, pageList]
  );

  const searchMatches = useMemo(() => mapSearchHitsToMatches(allSearchHits), [allSearchHits]);

  const activeTool: PdfInteractionTool =
    interactionState.activeToolId === "pan" || interactionState.activeToolId === "snapshot"
      ? interactionState.activeToolId
      : "pointer";

  useEffect(() => {
    internal.setBridgeState((prev) => ({
      ...prev,
      ready,
      currentPage: ready ? stageState.currentPageIndex + 1 : prev.currentPage,
      totalPages: ready ? pageList.length : prev.totalPages,
      zoomLevel: ready ? Number(stageState.zoomLevel.toFixed(2)) : prev.zoomLevel,
      viewMode: ready ? fromEmbedPdfZoomMode(stageState.zoomMode) : prev.viewMode,
      activeTool,
      outlineItems,
      outlineLoading: ready && (outlineState.status === "idle" || outlineState.status === "loading"),
      searchMatches,
      searchStatus: searchState.status,
      activeSearchHitIndex: searchState.activeHitIndex
    }));
  }, [
    activeTool,
    internal,
    outlineItems,
    outlineState.status,
    pageList.length,
    ready,
    searchMatches,
    searchState.activeHitIndex,
    searchState.status,
    stageState.currentPageIndex,
    stageState.zoomLevel,
    stageState.zoomMode
  ]);

  return null;
}

/**
 * Thumbnail list backed directly by the open EmbedPDF document (no duplicate PDF load).
 * Uses IntersectionObserver to lazily render <PageView thumbnail> only near the viewport.
 */
export function EmbedPdfThumbnailList({
  pageCount,
  currentPage,
  annotations,
  searchMatches,
  onSelectPage
}: {
  pageCount: number;
  currentPage: number;
  annotations: AnnotationItem[];
  searchMatches: PdfSearchMatch[];
  onSelectPage: (pageNumber: number) => void;
}) {
  const { activeDocumentReady } = useEmbedPdfSession();
  const count = Math.min(Math.max(pageCount, 0), 300);

  const counts = useMemo(() => {
    const ann = new Map<number, number>();
    const hits = new Map<number, number>();
    for (const item of annotations) {
      const p = item.page_number ?? (item.position as { pageNumber?: number } | undefined)?.pageNumber;
      if (typeof p === "number" && p > 0) {
        ann.set(p, (ann.get(p) ?? 0) + 1);
      }
    }
    for (const match of searchMatches) {
      hits.set(match.pageNumber, (hits.get(match.pageNumber) ?? 0) + 1);
    }
    return { ann, hits };
  }, [annotations, searchMatches]);

  if (!activeDocumentReady || count === 0) {
    return <p className="pdf-nav-empty">打开 PDF 后显示页面缩略图。</p>;
  }

  return (
    <div className="pdf-thumbnail-nav-list">
      <div className="pdf-thumbnail-document">
        {Array.from({ length: count }, (_, idx) => {
          const pageNumber = idx + 1;
          const annCount = counts.ann.get(pageNumber) ?? 0;
          const matchCount = counts.hits.get(pageNumber) ?? 0;
          return (
            <LazyThumbnailItem
              key={pageNumber}
              pageNumber={pageNumber}
              selected={pageNumber === currentPage}
              annotationCount={annCount}
              searchCount={matchCount}
              onClick={() => onSelectPage(pageNumber)}
            />
          );
        })}
      </div>
      {pageCount > count && (
        <p className="pdf-nav-empty">已显示前 {count} 页，可使用工具栏页码框跳转更后页面。</p>
      )}
    </div>
  );
}

function LazyThumbnailItem({
  pageNumber,
  selected,
  annotationCount,
  searchCount,
  onClick
}: {
  pageNumber: number;
  selected: boolean;
  annotationCount: number;
  searchCount: number;
  onClick: () => void;
}) {
  const hostRef = useRef<HTMLButtonElement | null>(null);
  const [visible, setVisible] = useState(pageNumber <= 10);

  useEffect(() => {
    if (visible) {
      return;
    }
    const el = hostRef.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "260px 0px" }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [visible]);

  return (
    <button
      ref={hostRef}
      className={selected ? "selected" : ""}
      onClick={onClick}
      type="button"
    >
      <div className="epdf-thumb-frame">
        {visible ? (
          <PageView page={pageNumber - 1} width={116}>
            <RenderLayer thumbnail />
          </PageView>
        ) : (
          <div className="epdf-thumb-placeholder">P.{pageNumber}</div>
        )}
      </div>
      <span>
        第 {pageNumber} 页
        {annotationCount > 0 ? ` · ${annotationCount} 批注` : ""}
        {searchCount > 0 ? ` · ${searchCount} 匹配` : ""}
      </span>
    </button>
  );
}

export type EmbedPdfStageProps = {
  fileUrl: string | null;
  fileName?: string;
  fileHash?: string | null;
  hasExtractableText?: boolean;
  isRemote: boolean;
  remoteDownloading?: boolean;
  readerTheme: PdfReaderTheme;
  annotations: AnnotationItem[];
  onAnnotationAlignmentsChange?: (alignments: Record<number, AnnotationPositionResolution>) => void;
  working: boolean;
  translationWorking: boolean;
  annotationWorking: boolean;
  onRetry: () => void;
  onParse: () => void;
  onAttachPdf: () => void;
  onDownloadRemote: () => void;
  onDownloadArxivPdf?: () => void;
  onTranslateSelection: (text: string) => void;
  onSaveSelectionAnnotation: (payload: {
    text: string;
    position: LocalAnnotationPosition | null;
    pageNumber: number;
    color?: string;
  }) => Promise<boolean>;
  onTranslateAndSave: (payload: {
    text: string;
    position: LocalAnnotationPosition | null;
    pageNumber: number;
  }) => Promise<void>;
  onQuickUpdateAnnotationColor: (annotation: AnnotationItem, color: string) => Promise<void>;
  onEditAnnotation: (annotation: AnnotationItem) => void;
  onDeleteAnnotation: (annotation: AnnotationItem) => void;
  onJumpToReference: (citationNumber: string) => void;
  onMessage: (message: string) => void;
};

export function EmbedPdfStage(props: EmbedPdfStageProps) {
  const {
    fileUrl,
    fileName,
    isRemote,
    remoteDownloading = false,
    readerTheme,
    working,
    onRetry,
    onParse,
    onAttachPdf,
    onDownloadRemote,
    onDownloadArxivPdf
  } = props;

  if (isRemote) {
    return (
      <div className={`pdf-stage epdf-stage-host epdf-theme-${readerTheme}`} data-tour-id="reader-pdf">
        <PdfStatusPlaceholder
          status="remote"
          fileName={fileName}
          onDownloadRemote={onDownloadRemote}
          downloadDisabled={remoteDownloading || working}
          onAttachPdf={onAttachPdf}
          attachDisabled={working}
        />
      </div>
    );
  }

  if (!fileUrl) {
    return (
      <div className={`pdf-stage epdf-stage-host epdf-theme-${readerTheme}`} data-tour-id="reader-pdf">
        <PdfStatusPlaceholder
          status="empty"
          onParse={onParse}
          parseDisabled={working}
          onAttachPdf={onAttachPdf}
          attachDisabled={working}
          onDownloadArxivPdf={onDownloadArxivPdf}
          arxivDownloadDisabled={working}
        />
      </div>
    );
  }

  return <EmbedPdfActiveStage {...props} fileUrl={fileUrl} />;
}

function EmbedPdfActiveStage(props: Omit<EmbedPdfStageProps, "fileUrl"> & { fileUrl: string }) {
  const {
    fileUrl,
    fileName,
    readerTheme,
    annotations,
    working,
    onRetry,
    onParse,
    onMessage
  } = props;
  const { state, actions } = useEmbedPdfSession();
  const documents = useDocuments();
  const doc = useDocument();
  const [passwordInput, setPasswordInput] = useState("");
  const [unlocking, setUnlocking] = useState(false);

  const handleUnlock = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!passwordInput || unlocking) {
      return;
    }
    setUnlocking(true);
    try {
      await documents.unlock(doc.id, { password: passwordInput });
      setPasswordInput("");
    } catch (error) {
      onMessage(error instanceof Error ? error.message : "密码不正确，请重试。");
    } finally {
      setUnlocking(false);
    }
  };

  return (
    <div className={`pdf-stage epdf-stage-host epdf-theme-${readerTheme}`} data-tour-id="reader-pdf">
      <DocumentGate
        fallback={
          <PdfStatusPlaceholder
            status={state.loadingSlow ? "slow" : "loading"}
            fileName={fileName}
            fileUrl={fileUrl}
            onRetry={onRetry}
            onParse={onParse}
            parseDisabled={working}
          />
        }
        locked={(lockedDoc) => (
          <div className="pdf-placeholder epdf-locked-card">
            <KeyRound size={24} />
            <strong>该 PDF 受密码保护</strong>
            <span>{lockedDoc.passwordProvided ? "密码不正确，请重新输入打开密码。" : "请输入密码以解锁并阅读当前论文 PDF。"}</span>
            <form className="epdf-unlock-form" onSubmit={handleUnlock}>
              <input
                type="password"
                value={passwordInput}
                onChange={(event) => setPasswordInput(event.target.value)}
                placeholder="输入 PDF 打开密码"
                autoFocus
              />
              <button className="primary-action" type="submit" disabled={unlocking || !passwordInput}>
                {unlocking ? <Loader2 className="spin" size={15} /> : <Check size={15} />}
                解锁
              </button>
            </form>
          </div>
        )}
        error={() => (
          <PdfStatusPlaceholder
            status="error"
            fileName={fileName}
            fileUrl={fileUrl}
            onRetry={onRetry}
            onParse={onParse}
            parseDisabled={working}
          />
        )}
      >
        <EmbedPdfStageInner {...props} onJumpBack={actions.jumpBack} canJumpBack={state.canJumpBack} jumpBackPage={state.jumpBackPage} onRecordJump={actions.recordJumpPoint} />
      </DocumentGate>
    </div>
  );
}

function EmbedPdfStageInner({
  fileName,
  fileHash,
  hasExtractableText,
  readerTheme,
  annotations,
  translationWorking,
  annotationWorking,
  onAnnotationAlignmentsChange,
  onTranslateSelection,
  onSaveSelectionAnnotation,
  onTranslateAndSave,
  onQuickUpdateAnnotationColor,
  onEditAnnotation,
  onDeleteAnnotation,
  onJumpToReference,
  onMessage,
  onRecordJump,
  canJumpBack,
  jumpBackPage,
  onJumpBack
}: Omit<EmbedPdfStageProps, "fileUrl"> & {
  fileUrl: string;
  onRecordJump: () => void;
  canJumpBack: boolean;
  jumpBackPage: number | null;
  onJumpBack: () => void;
}) {
  const doc = useDocument();
  const stage = useStage();
  const stageState = useStageState();
  const selection = useSelection();
  const search = useSearch();
  const linkCap = useLink();
  const render = useRender();
  const pageList = usePageList();
  const snapshot = useSnapshot();
  const activeTool = useInteractionState((s) => s.activeToolId);

  const stageHostRef = useRef<HTMLDivElement | null>(null);
  const pointerDownRef = useRef<{ x: number; y: number; time: number } | null>(null);

  const [inspected, setInspected] = useState<{
    annotation: AnnotationItem;
    pageNumber: number;
    left: number;
    top: number;
  } | null>(null);

  const [verifiedMap, setVerifiedMap] = useState<Record<string, AnnotationPositionResolution>>({});
  const verifiedMapRef = useRef<Record<string, AnnotationPositionResolution>>({});
  verifiedMapRef.current = verifiedMap;
  const currentPageIndexRef = useRef(stageState.currentPageIndex);
  currentPageIndexRef.current = stageState.currentPageIndex;
  const onAlignmentsChangeRef = useRef(onAnnotationAlignmentsChange);
  onAlignmentsChangeRef.current = onAnnotationAlignmentsChange;

  const documentReady = doc.status === "ready" && pageList.length > 0;
  const searchSupported = documentReady && typeof search.canSearch === "function" && search.canSearch();

  const initialResolutions = useMemo(() => {
    const map: Record<number, AnnotationPositionResolution> = {};
    for (const annotation of annotations) {
      map[annotation.id] = resolveInitialAnnotationPosition(annotation, {
        activeFileHash: fileHash,
        searchSupported: !documentReady || searchSupported
      });
    }
    return map;
  }, [annotations, documentReady, fileHash, searchSupported]);

  const alignmentMap = useMemo(() => {
    const next: Record<number, AnnotationPositionResolution> = {};
    for (const annotation of annotations) {
      const initial = initialResolutions[annotation.id];
      if (!initial) {
        continue;
      }
      if (initial.status !== "pending") {
        next[annotation.id] = initial;
        continue;
      }
      const cacheKey = annotationVerificationCacheKey(annotation, fileHash);
      next[annotation.id] = verifiedMap[cacheKey] ?? initial;
    }
    return next;
  }, [annotations, fileHash, initialResolutions, verifiedMap]);

  const resolvedAnnotations = useMemo(
    () => applyAnnotationPositionResolutions(annotations, alignmentMap),
    [annotations, alignmentMap]
  );

  useEffect(() => {
    onAlignmentsChangeRef.current?.(alignmentMap);
  }, [alignmentMap]);

  useEffect(() => {
    if (!documentReady || !searchSupported) {
      return;
    }
    const visiblePage = currentPageIndexRef.current + 1;
    const pendingItems = annotations
      .filter((annotation) => {
        const initial = initialResolutions[annotation.id];
        if (!initial || initial.status !== "pending") {
          return false;
        }
        const cacheKey = annotationVerificationCacheKey(annotation, fileHash);
        return !(cacheKey in verifiedMapRef.current);
      })
      .sort((a, b) => {
        const aPage = parseSavedAnnotationPosition(a.position)?.pageNumber ?? a.page_number ?? 9999;
        const bPage = parseSavedAnnotationPosition(b.position)?.pageNumber ?? b.page_number ?? 9999;
        const aVis = aPage === visiblePage ? 0 : 1;
        const bVis = bPage === visiblePage ? 0 : 1;
        if (aVis !== bVis) {
          return aVis - bVis;
        }
        return aPage - bPage;
      });

    if (pendingItems.length === 0) {
      return;
    }

    const controller = new AbortController();
    let cancelled = false;

    void (async () => {
      let pendingBatch: Record<string, AnnotationPositionResolution> = {};
      const flushBatch = () => {
        if (Object.keys(pendingBatch).length === 0) {
          return;
        }
        const batch = pendingBatch;
        pendingBatch = {};
        setVerifiedMap((prev) => ({ ...prev, ...batch }));
      };

      for (const annotation of pendingItems) {
        if (cancelled || controller.signal.aborted) {
          return;
        }
        const cacheKey = annotationVerificationCacheKey(annotation, fileHash);
        const queries = buildAnnotationVerificationQueries(annotation.text);
        let hits: readonly SearchHit[] = [];
        let searchFailed = false;

        for (const queryText of queries) {
          try {
            const result = await search.findAll(
              { text: queryText, ignoreWhitespace: true },
              { snippets: false, signal: controller.signal }
            );
            if (cancelled || controller.signal.aborted) {
              return;
            }
            if (result.length > 0) {
              hits = result;
              break;
            }
          } catch {
            if (cancelled || controller.signal.aborted) {
              return;
            }
            searchFailed = true;
          }
        }

        const resolved: AnnotationPositionResolution = searchFailed && hits.length === 0
          ? {
              annotationId: annotation.id,
              status: "verified",
              pageNumber: parseSavedAnnotationPosition(annotation.position)?.pageNumber ?? annotation.page_number ?? null,
              position: parseSavedAnnotationPosition(annotation.position)
            }
          : resolveAnnotationFromSearchHits(annotation, hits, pageList, {
              activeFileHash: fileHash,
              hasExtractableText,
              searchSupported
            });

        pendingBatch[cacheKey] = resolved;
        const storedPage = parseSavedAnnotationPosition(annotation.position)?.pageNumber ?? annotation.page_number;
        if (storedPage === visiblePage || Object.keys(pendingBatch).length >= 5) {
          flushBatch();
        }
      }

      if (!cancelled && !controller.signal.aborted) {
        flushBatch();
      }
    })();

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [
    annotations,
    documentReady,
    fileHash,
    hasExtractableText,
    initialResolutions,
    pageList,
    search,
    searchSupported
  ]);

  const [hoveredLinkPreview, setHoveredLinkPreview] = useState<{
    pageIndex: number;
    pageNumber: number;
    left: number;
    top: number;
    preferTop: boolean;
  } | null>(null);
  const hoverTimerRef = useRef<number | null>(null);

  const pageIndexByObj = useMemo(() => {
    const map = new Map<number, number>();
    pageList.forEach((p) => map.set(p.ref.objectNumber, p.index));
    return map;
  }, [pageList]);

  useEffect(() => {
    return () => {
      if (hoverTimerRef.current !== null) {
        window.clearTimeout(hoverTimerRef.current);
      }
    };
  }, []);

  // Handle Shift+wheel horizontal panning in capture phase before EmbedPDF swaps macOS deltaX back to Y.
  useEffect(() => {
    const host = stageHostRef.current;
    if (!host) {
      return;
    }
    return attachStageShiftWheelPan(host, stage);
  }, [stage]);

  // Dismiss annotation popover if annotations change and deleted or turn stale
  useEffect(() => {
    if (!inspected) {
      return;
    }
    const fresh = resolvedAnnotations.find((item) => item.id === inspected.annotation.id);
    if (!fresh) {
      setInspected(null);
      return;
    }
    const status = alignmentMap[fresh.id]?.status;
    if (status === "stale") {
      setInspected(null);
      return;
    }
    if (fresh !== inspected.annotation) {
      setInspected((prev) => (prev ? { ...prev, annotation: fresh } : null));
    }
  }, [alignmentMap, inspected, resolvedAnnotations]);

  const handleStagePointerDownCapture = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) {
      return;
    }
    const target = event.target as HTMLElement | null;
    if (target?.closest(".epdf-floating-card, .selection-actions-bar, [data-embedpdf-scrollbar]")) {
      return;
    }
    pointerDownRef.current = { x: event.clientX, y: event.clientY, time: performance.now() };
  };

  const handleStagePointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    const down = pointerDownRef.current;
    pointerDownRef.current = null;
    if (!down || event.button !== 0) {
      return;
    }
    const target = event.target as HTMLElement | null;
    if (target?.closest(".epdf-floating-card, .selection-actions-bar, a[role='link'], [data-embedpdf-scrollbar]")) {
      return;
    }
    const moved = Math.hypot(event.clientX - down.x, event.clientY - down.y);
    if (moved > 5 || performance.now() - down.time > 450) {
      return;
    }
    if (activeTool !== "pointer" || selection.hasSelection()) {
      setInspected(null);
      return;
    }
    const host = stageHostRef.current;
    if (!host) {
      return;
    }
    const hostRect = host.getBoundingClientRect();
    const hit = stage.getPageAt({ x: event.clientX - hostRect.left, y: event.clientY - hostRect.top });
    if (!hit) {
      setInspected(null);
      return;
    }
    const pageInfo = pageList.find((p) => p.ref.objectNumber === hit.ref.objectNumber);
    if (!pageInfo || pageInfo.size.width <= 0 || pageInfo.size.height <= 0) {
      setInspected(null);
      return;
    }
    const nx = hit.point.x / pageInfo.size.width;
    const ny = hit.point.y / pageInfo.size.height;
    const matched = hitTestAnnotationAtNormalizedPoint(resolvedAnnotations, pageInfo.index + 1, nx, ny);
    if (!matched) {
      setInspected(null);
      return;
    }
    const left = Math.min(Math.max(event.clientX - hostRect.left, 160), Math.max(160, hostRect.width - 170));
    const top = Math.min(Math.max(event.clientY - hostRect.top + 12, 24), Math.max(24, hostRect.height - 210));
    setInspected({
      annotation: matched,
      pageNumber: pageInfo.index + 1,
      left,
      top
    });
  };

  const extractSelectionPayload = useCallback(async () => {
    const text = (await selection.readText()).trim();
    if (!text) {
      return null;
    }
    const pages = selection.listSelectedPages();
    const targetRef = pages[pages.length - 1] ?? stage.getCurrentPage();
    const pageInfo = targetRef
      ? pageList.find((item) => item.ref.objectNumber === targetRef.objectNumber)
      : undefined;
    const rects = targetRef ? selection.listRects(targetRef) : [];
    const pageNumber = pageInfo ? pageInfo.index + 1 : stage.getCurrentPageIndex() + 1;
    const position =
      pageInfo && rects.length > 0
        ? buildNormalizedPositionFromPageRects(rects, pageNumber, pageInfo.size, "pdfium-text", fileHash)
        : null;
    return { text, position, pageNumber };
  }, [fileHash, pageList, selection, stage]);

  const scheduleLinkPreview = useCallback(
    (destPageIndex: number, anchorElement: HTMLElement, fallbackPoint: { x: number; y: number }) => {
      if (hoverTimerRef.current !== null) {
        window.clearTimeout(hoverTimerRef.current);
      }
      const targetRectElement = (anchorElement.firstElementChild as HTMLElement | null) ?? anchorElement;
      const measuredRect = targetRectElement.getBoundingClientRect();
      const linkRect =
        measuredRect.width > 0 || measuredRect.height > 0
          ? measuredRect
          : {
              left: fallbackPoint.x - 10,
              right: fallbackPoint.x + 10,
              top: fallbackPoint.y - 8,
              bottom: fallbackPoint.y + 8,
              width: 20,
              height: 16
            };
      hoverTimerRef.current = window.setTimeout(() => {
        const host = stageHostRef.current;
        if (!host) {
          return;
        }
        const hostRect = host.getBoundingClientRect();
        const left = Math.min(
          Math.max(linkRect.left - hostRect.left + linkRect.width / 2, 160),
          Math.max(160, hostRect.width - 160)
        );
        const preferTop = linkRect.top - hostRect.top > 240;
        const top = preferTop
          ? Math.max(12, linkRect.top - hostRect.top - 10)
          : Math.min(hostRect.height - 20, linkRect.bottom - hostRect.top + 10);
        setHoveredLinkPreview({
          pageIndex: destPageIndex,
          pageNumber: destPageIndex + 1,
          left,
          top,
          preferTop
        });
      }, 240);
    },
    []
  );

  const cancelLinkPreview = useCallback(() => {
    if (hoverTimerRef.current !== null) {
      window.clearTimeout(hoverTimerRef.current);
      hoverTimerRef.current = null;
    }
    setHoveredLinkPreview(null);
  }, []);

  const stageThemeStyle = useMemo(
    () =>
      epdfTheme({
        accent: "#2563eb",
        selection: {
          color: readerTheme === "dark" ? "rgba(96, 165, 250, 0.34)" : "rgba(37, 99, 235, 0.22)"
        },
        search: {
          highlight: {
            color: readerTheme === "dark" ? "rgba(250, 204, 21, 0.38)" : "rgba(250, 204, 21, 0.42)",
            activeColor: readerTheme === "dark" ? "rgba(249, 115, 22, 0.56)" : "rgba(249, 115, 22, 0.58)",
            blendMode: readerTheme === "dark" ? "normal" : "multiply"
          }
        },
        page: {
          background: readerTheme === "dark" ? "#1e2228" : readerTheme === "warm" ? "#faf5ea" : "#ffffff",
          shadow:
            readerTheme === "dark"
              ? "0 8px 28px rgba(0, 0, 0, 0.45)"
              : "0 1px 4px rgba(9, 9, 11, 0.06), 0 8px 24px rgba(9, 9, 11, 0.04)"
        }
      }),
    [readerTheme]
  );

  return (
    <div
      ref={stageHostRef}
      className="epdf-stage-inner"
      style={stageThemeStyle}
      onPointerDownCapture={handleStagePointerDownCapture}
      onPointerUp={handleStagePointerUp}
    >
      <SelectionClipboard />

      {canJumpBack && jumpBackPage !== null && (
        <button
          type="button"
          className="epdf-jump-back-pill"
          onClick={onJumpBack}
          title={`返回跳走前位置（第 ${jumpBackPage} 页）`}
        >
          <ArrowLeft size={14} />
          <span>返回第 {jumpBackPage} 页</span>
        </button>
      )}

      <Stage
        style={{ width: "100%", height: "100%", flex: 1 }}
        overlay={
          <>
            <Scrollbar axis="y" />
            <Scrollbar axis="x" />
            <SelectionHandles />

            <SelectionMenu placement="bottom" gap={8}>
              <EmbedSelectionActionBar
                annotationWorking={annotationWorking}
                translationWorking={translationWorking}
                extractPayload={extractSelectionPayload}
                onTranslate={(text) => onTranslateSelection(text)}
                onSave={async (color) => {
                  const payload = await extractSelectionPayload();
                  if (!payload) {
                    return;
                  }
                  const ok = await onSaveSelectionAnnotation({ ...payload, color });
                  if (ok) {
                    selection.clear();
                  }
                }}
                onTranslateAndSave={async () => {
                  const payload = await extractSelectionPayload();
                  if (!payload) {
                    return;
                  }
                  await onTranslateAndSave(payload);
                  selection.clear();
                }}
                onCopy={async () => {
                  await copySelection(selection);
                  onMessage("已复制选中文本");
                }}
                onJumpToCitation={(citation) => {
                  onRecordJump();
                  selection.clear();
                  onJumpToReference(citation);
                }}
                onClose={() => selection.clear()}
              />
            </SelectionMenu>

            <SnapshotMenu placement="bottom" gap={8}>
              {snapshot && (
                <div
                  className="selection-actions-bar epdf-snapshot-bar"
                  role="toolbar"
                  aria-label="区域截图操作"
                  onPointerDown={(event) => event.stopPropagation()}
                >
                  <button
                    type="button"
                    className="selection-action"
                    onClick={async () => {
                      try {
                        await copyImage(snapshot.image);
                        onMessage("已复制图表/公式截图到剪贴板");
                        render.clearSnapshot();
                      } catch (error) {
                        onMessage(error instanceof Error ? error.message : "复制截图失败");
                      }
                    }}
                  >
                    <Copy size={13} />
                    复制截图
                  </button>
                  <button
                    type="button"
                    className="selection-action"
                    onClick={async () => {
                      try {
                        const img = await snapshot.image;
                        const blob = await img.blob();
                        const pageInfo = pageList.find((p) => p.ref.objectNumber === snapshot.page.objectNumber);
                        const pageNo = pageInfo ? pageInfo.index + 1 : 1;
                        const base = (fileName || "paper").replace(/\.pdf$/i, "");
                        saveFile(blob, `${base}-p${pageNo}.png`, img.mimeType);
                        onMessage(`已导出第 ${pageNo} 页截图`);
                        render.clearSnapshot();
                      } catch (error) {
                        onMessage(error instanceof Error ? error.message : "保存截图失败");
                      }
                    }}
                  >
                    <Download size={13} />
                    保存 PNG
                  </button>
                  <button
                    type="button"
                    className="selection-action"
                    disabled={annotationWorking}
                    onClick={async () => {
                      const pageInfo = pageList.find((p) => p.ref.objectNumber === snapshot.page.objectNumber);
                      if (!pageInfo) {
                        return;
                      }
                      const pageNumber = pageInfo.index + 1;
                      const position = buildNormalizedPositionFromPageRects(
                        [snapshot.rect],
                        pageNumber,
                        pageInfo.size,
                        "area",
                        fileHash
                      );
                      const ok = await onSaveSelectionAnnotation({
                        text: `[区域框选 · 第 ${pageNumber} 页]`,
                        position,
                        pageNumber
                      });
                      if (ok) {
                        render.clearSnapshot();
                      }
                    }}
                  >
                    <Camera size={13} />
                    存为区域批注
                  </button>
                  <button
                    type="button"
                    className="selection-action selection-cancel"
                    title="取消框选"
                    onClick={() => render.clearSnapshot()}
                  >
                    <X size={13} />
                  </button>
                </div>
              )}
            </SnapshotMenu>
          </>
        }
      >
        {(page) => (
          <>
            <div className={`epdf-render-layer-wrap epdf-render-theme-${readerTheme}`}>
              <RenderLayer />
            </div>
            <SavedPageHighlights
              page={page}
              annotations={resolvedAnnotations}
              readerTheme={readerTheme}
              inspectedId={inspected?.annotation.id ?? null}
            />
            <SearchLayer
              onHitClick={(hit) => {
                onRecordJump();
                search.goToHit(hit);
              }}
            />
            <LinkLayer
              renderLink={({ link, native }) => {
                if (link.target.kind === "uri") {
                  const uri = link.target.uri;
                  return (
                    <a
                      href={uri}
                      role="link"
                      title={`打开外部链接：${uri}`}
                      onClick={(event) => {
                        event.preventDefault();
                        event.stopPropagation();
                        void openExternalUrl(uri);
                      }}
                      onPointerDown={(event) => event.stopPropagation()}
                      style={{
                        position: "absolute",
                        left: link.bounds.x * page.transform.viewScale,
                        top: link.bounds.y * page.transform.viewScale,
                        width: link.bounds.width * page.transform.viewScale,
                        height: link.bounds.height * page.transform.viewScale,
                        cursor: "pointer",
                        pointerEvents: "auto"
                      }}
                      className="epdf-pdf-link epdf-pdf-link-uri"
                    />
                  );
                }
                if (link.target.kind === "goto") {
                  const destIndex = pageIndexByObj.get(link.target.destination.page.objectNumber);
                  const destPage = typeof destIndex === "number" ? destIndex + 1 : null;
                  return (
                    <div
                      className="epdf-link-wrapper"
                      style={{ display: "contents" }}
                      onPointerEnter={(event) => {
                        if (typeof destIndex === "number") {
                          scheduleLinkPreview(destIndex, event.currentTarget, { x: event.clientX, y: event.clientY });
                        }
                      }}
                      onPointerLeave={cancelLinkPreview}
                      onClickCapture={() => {
                        cancelLinkPreview();
                        onRecordJump();
                      }}
                      title={destPage ? `跳转到第 ${destPage} 页（悬停可预览）` : linkCap.getLabel(link)}
                    >
                      {native}
                    </div>
                  );
                }
                return native;
              }}
            />
            <SelectionLayer />
            <SnapshotLayer />
          </>
        )}
      </Stage>

      {hoveredLinkPreview && (
        <div
          className={`epdf-link-preview-card ${hoveredLinkPreview.preferTop ? "place-above" : "place-below"}`}
          style={{ left: hoveredLinkPreview.left, top: hoveredLinkPreview.top }}
          aria-hidden="true"
        >
          <div className="epdf-link-preview-header">
            <ExternalLink size={12} />
            <span>目标页面预览 · 第 {hoveredLinkPreview.pageNumber} 页</span>
          </div>
          <div className="epdf-link-preview-body">
            <PageView page={hoveredLinkPreview.pageIndex} width={280}>
              <RenderLayer thumbnail />
            </PageView>
          </div>
        </div>
      )}

      {inspected && (
        <div
          className="epdf-floating-card epdf-annotation-popover"
          style={{ left: inspected.left, top: inspected.top }}
          onPointerDown={(event) => event.stopPropagation()}
        >
          <div className="epdf-popover-header">
            <span className="epdf-popover-badge">
              <Highlighter size={13} />
              第 {inspected.pageNumber} 页批注
              {alignmentMap[inspected.annotation.id]?.status === "reanchored" && (
                <small className="epdf-popover-reanchored"> · 已重定位</small>
              )}
            </span>
            <div className="epdf-popover-colors">
              {ANNOTATION_COLORS.map((color) => (
                <button
                  key={color}
                  type="button"
                  className={inspected.annotation.color === color ? "selected" : ""}
                  style={{ background: color }}
                  title={`切换高亮颜色 ${color}`}
                  onClick={() => void onQuickUpdateAnnotationColor(inspected.annotation, color)}
                />
              ))}
              <button
                type="button"
                className="epdf-popover-close"
                title="关闭"
                onClick={() => setInspected(null)}
              >
                <X size={13} />
              </button>
            </div>
          </div>
          <p className="epdf-popover-text">{inspected.annotation.text}</p>
          {inspected.annotation.translation && (
            <div className="epdf-popover-translation">{inspected.annotation.translation}</div>
          )}
          {inspected.annotation.note && (
            <div className="epdf-popover-note">{inspected.annotation.note}</div>
          )}
          <div className="epdf-popover-actions">
            <button
              type="button"
              onClick={() => {
                onEditAnnotation(inspected.annotation);
                setInspected(null);
              }}
            >
              <Pencil size={13} />
              编辑详情
            </button>
            <button
              type="button"
              className="danger-button"
              onClick={() => {
                const target = inspected.annotation;
                setInspected(null);
                onDeleteAnnotation(target);
              }}
            >
              <Trash2 size={13} />
              删除
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function EmbedSelectionActionBar({
  annotationWorking,
  translationWorking,
  extractPayload,
  onTranslate,
  onSave,
  onTranslateAndSave,
  onCopy,
  onJumpToCitation,
  onClose
}: {
  annotationWorking: boolean;
  translationWorking: boolean;
  extractPayload: () => Promise<{ text: string; position: LocalAnnotationPosition | null; pageNumber: number } | null>;
  onTranslate: (text: string) => void;
  onSave: (color?: string) => Promise<void>;
  onTranslateAndSave: () => Promise<void>;
  onCopy: () => Promise<void>;
  onJumpToCitation: (citationNumber: string) => void;
  onClose: () => void;
}) {
  const selection = useSelection();
  const [previewText, setPreviewText] = useState("");

  useEffect(() => {
    let alive = true;
    void selection
      .readText()
      .then((text) => {
        if (alive) {
          setPreviewText(text.trim());
        }
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [selection]);

  const citationNumber = useMemo(() => extractCitationNumberFromSelection(previewText), [previewText]);

  return (
    <div
      className="selection-actions-bar epdf-selection-bar"
      role="toolbar"
      aria-label="选区快捷操作"
      onPointerDown={(event) => event.stopPropagation()}
      onMouseDown={(event) => event.preventDefault()}
    >
      <span className="selection-actions-colors" role="group" aria-label="高亮颜色">
        {ANNOTATION_COLORS.map((color) => (
          <button
            key={color}
            type="button"
            className="selection-color-swatch"
            style={{ background: color }}
            title="用该颜色标注"
            aria-label="用该颜色标注"
            disabled={annotationWorking}
            onClick={() => void onSave(color)}
          />
        ))}
      </span>
      <span className="selection-actions-divider" aria-hidden="true" />
      <button
        type="button"
        className="selection-action"
        disabled={translationWorking}
        onClick={async () => {
          const payload = await extractPayload();
          if (payload?.text) {
            onTranslate(payload.text);
          }
        }}
      >
        <Wand2 size={13} />
        翻译
      </button>
      <button
        type="button"
        className="selection-action"
        disabled={annotationWorking}
        onClick={() => void onSave()}
      >
        <Save size={13} />
        保存批注
      </button>
      <button
        type="button"
        className="selection-action"
        disabled={translationWorking || annotationWorking}
        onClick={() => void onTranslateAndSave()}
      >
        <Highlighter size={13} />
        翻译并保存
      </button>
      <button type="button" className="selection-action" onClick={() => void onCopy()}>
        <Copy size={13} />
        复制
      </button>
      {citationNumber && (
        <button
          type="button"
          className="selection-action"
          onClick={() => onJumpToCitation(citationNumber)}
          title={`跳转到参考文献 [${citationNumber}]`}
        >
          文献 [{citationNumber}]
        </button>
      )}
      <button
        type="button"
        className="selection-action selection-cancel"
        title="取消"
        aria-label="取消选区操作"
        onClick={onClose}
      >
        <X size={13} />
      </button>
    </div>
  );
}

function SavedPageHighlights({
  page,
  annotations,
  readerTheme,
  inspectedId
}: {
  page: PageContextValue;
  annotations: AnnotationItem[];
  readerTheme: PdfReaderTheme;
  inspectedId: number | null;
}) {
  const pageNumber = page.pageIndex + 1;
  const segments = useMemo(
    () => buildSavedPageHighlightSegments(annotations, pageNumber),
    [annotations, pageNumber]
  );

  if (segments.length === 0) {
    return null;
  }

  return (
    <div className={`highlight-layer epdf-saved-highlights theme-${readerTheme}`} aria-hidden="true">
      {segments.map((segment, index) => {
        const isActive = inspectedId !== null && segment.annotationId === inspectedId;
        const style: CSSProperties = segment.isArea
          ? {
              left: `${segment.rect.x * 100}%`,
              top: `${segment.rect.y * 100}%`,
              width: `${segment.rect.width * 100}%`,
              height: `${segment.rect.height * 100}%`,
              backgroundColor: colorWithAlpha(segment.color, readerTheme === "dark" ? 0.16 : 0.14),
              border: `2px solid ${segment.color}`,
              boxShadow: isActive ? `0 0 0 2px ${colorWithAlpha(segment.color, 0.55)}` : undefined
            }
          : {
              left: `${segment.rect.x * 100}%`,
              top: `${segment.rect.y * 100}%`,
              width: `${segment.rect.width * 100}%`,
              height: `${segment.rect.height * 100}%`,
              backgroundColor: colorWithAlpha(segment.color, readerTheme === "dark" ? 0.34 : 0.38),
              outline: isActive ? `2px solid ${segment.color}` : undefined
            };
        return (
          <span
            // eslint-disable-next-line react/no-array-index-key
            key={`${segment.annotationId}-${index}`}
            className={`pdf-highlight-segment ${segment.isArea ? "is-area" : ""}`}
            style={style}
          />
        );
      })}
    </div>
  );
}
