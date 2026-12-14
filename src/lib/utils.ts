// 纯工具函数(从 App.tsx 抽离)。仅含无 JSX 的逻辑。
type PdfOutlineDocumentLike = {
  numPages: number;
  getOutline: () => Promise<unknown>;
  getDestination: (dest: string) => Promise<unknown>;
  getPageIndex: (ref: unknown) => Promise<number>;
};
import {
  BRIEF_ONBOARDING_STEPS,
  DETAILED_ONBOARDING_STEPS,
  DISCOVERY_TAB,
  KNOWLEDGE_QA_HISTORY_KEY,
  LIBRARY_TAB,
  ONBOARDING_READER_PENDING_KEY,
  ONBOARDING_STATUS_KEY,
  PDF_ZOOM_OPTIONS,
  QA_HISTORY_KEY_PREFIX,
  READ_STATUS_OPTIONS,
  UI_FONT_SCALE,
  WORKSPACE_SESSION_KEY
} from "../constants";
import type {
  DOMRectLike,
  KnowledgeGuidanceAction,
  KnowledgeQaHistoryEntry,
  LocalAnnotationPosition,
  LocalHighlightRect,
  MetadataDraft,
  OnboardingMode,
  OnboardingReaderPending,
  OnboardingRunMode,
  OnboardingStatus,
  OnboardingStep,
  PdfBookmark,
  PdfOutlineItem,
  PdfReaderState,
  PdfSearchMatch,
  PdfViewMode,
  QaHistoryEntry,
  RawPdfOutlineNode,
  ReaderNavigationRequest,
  ReadinessStatus,
  ReportLocalDraft,
  ReportQuality,
  ReportQualityCheck,
  WorkspaceSessionState,
  WorkspaceTab
} from "../ui-types";
import type {
  DiscoveryBatchImportItem,
  DiscoveryCandidate,
  DiscoveryCandidatePoolItem,
  DiscoveryDownloadedFile,
  DiscoveryPdfCheckResult,
  KnowledgeChunkListResult,
  KnowledgeChunkStatus,
  KnowledgeEmbeddingStatus,
  KnowledgeQuestionAnswer,
  LibrarySearchResult,
  Paper,
  PaperFile,
  PaperKnowledgeStatus,
  ReportTemplateSettings,
  Settings,
  SyncHistoryItem,
  SyncResult
} from "../types";


export function applyUiPreferences(settings: Settings) {
  const root = document.documentElement;
  const uiFontScale = settings.uiFontScale ?? "normal";
  root.dataset.uiFont = settings.uiFontFamily ?? "system";
  root.dataset.uiFontScale = uiFontScale;
  root.dataset.uiDensity = settings.uiDensity ?? "cozy";
  root.dataset.uiTheme = settings.uiTheme ?? "jade";
  root.style.setProperty("--ui-font-scale", UI_FONT_SCALE[uiFontScale] ?? "1");
}

/**
 * Open a URL in the system default browser.
 *
 * Tauri webviews block `window.open` / `target="_blank"` navigation, so the
 * desktop build must go through the shell plugin; the plain browser fallback
 * keeps the Vite dev mode working.
 */
export async function openExternalUrl(url: string): Promise<boolean> {
  if (typeof window !== "undefined" && "__TAURI_INTERNALS__" in window) {
    try {
      const { open } = await import("@tauri-apps/plugin-shell");
      await open(url);
      return true;
    } catch {
      return false;
    }
  }
  const popup = window.open(url, "_blank", "noopener");
  if (popup) {
    popup.opener = null;
  }
  return Boolean(popup);
}

export function paperTabId(paperId: number) {
  return `paper-${paperId}`;
}

export function readWorkspaceSessionState(): WorkspaceSessionState {
  if (typeof window === "undefined") {
    return {};
  }
  try {
    const raw = window.localStorage.getItem(WORKSPACE_SESSION_KEY);
    if (!raw) {
      return {};
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed)) {
      return {};
    }
    const tabs = Array.isArray(parsed.tabs)
      ? parsed.tabs
          .filter((item): item is { paperId: number; title: string } => {
            if (!isRecord(item) || typeof item.paperId !== "number" || !Number.isInteger(item.paperId) || item.paperId <= 0) {
              return false;
            }
            return typeof item.title === "string";
          })
          .slice(0, 12)
      : undefined;
    return {
      activeTabId: typeof parsed.activeTabId === "string" ? parsed.activeTabId : undefined,
      tabs
    };
  } catch {
    return {};
  }
}

export function restoreWorkspaceTabs(state: WorkspaceSessionState): WorkspaceTab[] {
  const seen = new Set<number>();
  const restored = (state.tabs ?? [])
    .filter((tab) => {
      if (seen.has(tab.paperId)) {
        return false;
      }
      seen.add(tab.paperId);
      return true;
    })
    .map((tab) => ({
      kind: "paper" as const,
      id: paperTabId(tab.paperId),
      paperId: tab.paperId,
      title: tab.title || "未命名论文"
    }));
  return [LIBRARY_TAB, DISCOVERY_TAB, ...restored];
}

export function chooseInitialWorkspaceTab(tabs: WorkspaceTab[], activeTabId?: string) {
  return activeTabId && tabs.some((tab) => tab.id === activeTabId) ? activeTabId : LIBRARY_TAB.id;
}

export function writeWorkspaceSessionState(tabs: WorkspaceTab[], activeTabId: string) {
  if (typeof window === "undefined") {
    return;
  }
  try {
    const paperTabs = tabs
      .filter((tab): tab is Extract<WorkspaceTab, { kind: "paper" }> => tab.kind === "paper")
      .slice(-12)
      .map((tab) => ({ paperId: tab.paperId, title: tab.title }));
    window.localStorage.setItem(WORKSPACE_SESSION_KEY, JSON.stringify({ activeTabId, tabs: paperTabs }));
  } catch {
    // Workspace session recovery is best-effort only.
  }
}

export function qaHistoryKey(paperId: number) {
  return `${QA_HISTORY_KEY_PREFIX}${paperId}`;
}

export function readQaHistory(paperId: number): QaHistoryEntry[] {
  if (typeof window === "undefined") {
    return [];
  }
  try {
    const raw = window.localStorage.getItem(qaHistoryKey(paperId));
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed
      .filter((item): item is QaHistoryEntry => {
        if (!isRecord(item) || typeof item.id !== "string" || typeof item.paperId !== "number" || typeof item.question !== "string") {
          return false;
        }
        return typeof item.createdAt === "string" && typeof item.useSemanticEvidence === "boolean" && isRecord(item.answer);
      })
      .slice(0, 8);
  } catch {
    return [];
  }
}

export function writeQaHistory(paperId: number, entries: QaHistoryEntry[]) {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(qaHistoryKey(paperId), JSON.stringify(entries.slice(0, 8)));
  } catch {
    // QA history is a convenience cache; ignore quota/private-mode failures.
  }
}

export function clearQaHistoryStorage(paperId: number) {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.removeItem(qaHistoryKey(paperId));
  } catch {
    // QA history is a convenience cache; ignore private-mode failures.
  }
}

export function readKnowledgeQaHistory(): KnowledgeQaHistoryEntry[] {
  if (typeof window === "undefined") {
    return [];
  }
  try {
    const raw = window.localStorage.getItem(KNOWLEDGE_QA_HISTORY_KEY);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed
      .filter((item): item is KnowledgeQaHistoryEntry => {
        if (!isRecord(item) || typeof item.id !== "string" || typeof item.question !== "string" || typeof item.createdAt !== "string") {
          return false;
        }
        return typeof item.sourceType === "string" && isRecord(item.answer);
      })
      .slice(0, 10);
  } catch {
    return [];
  }
}

export function writeKnowledgeQaHistory(entries: KnowledgeQaHistoryEntry[]) {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(KNOWLEDGE_QA_HISTORY_KEY, JSON.stringify(entries.slice(0, 10)));
  } catch {
    // Knowledge QA history is a convenience cache; ignore quota/private-mode failures.
  }
}

export function clearKnowledgeQaHistoryStorage() {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.removeItem(KNOWLEDGE_QA_HISTORY_KEY);
  } catch {
    // Knowledge QA history is a convenience cache; ignore private-mode failures.
  }
}

export function readOnboardingStatus(): OnboardingStatus | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(ONBOARDING_STATUS_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || parsed.version !== 1 || (parsed.state !== "completed" && parsed.state !== "skipped")) {
      return null;
    }
    return {
      version: 1,
      state: parsed.state,
      mode: parsed.mode === "brief" || parsed.mode === "detailed" ? parsed.mode : undefined,
      completedAt: typeof parsed.completedAt === "string" ? parsed.completedAt : undefined,
      skippedAt: typeof parsed.skippedAt === "string" ? parsed.skippedAt : undefined
    };
  } catch {
    return null;
  }
}

export function writeOnboardingStatus(status: OnboardingStatus) {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(ONBOARDING_STATUS_KEY, JSON.stringify(status));
  } catch {
    // Onboarding is a convenience preference; ignore storage failures.
  }
}

export function readOnboardingReaderPending(): OnboardingReaderPending | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    const raw = window.localStorage.getItem(ONBOARDING_READER_PENDING_KEY);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || (parsed.mode !== "brief" && parsed.mode !== "detailed") || typeof parsed.stepId !== "string") {
      return null;
    }
    return {
      mode: parsed.mode,
      stepId: parsed.stepId,
      createdAt: typeof parsed.createdAt === "string" ? parsed.createdAt : new Date().toISOString()
    };
  } catch {
    return null;
  }
}

export function writeOnboardingReaderPending(pending: OnboardingReaderPending | null) {
  if (typeof window === "undefined") {
    return;
  }
  try {
    if (pending) {
      window.localStorage.setItem(ONBOARDING_READER_PENDING_KEY, JSON.stringify(pending));
    } else {
      window.localStorage.removeItem(ONBOARDING_READER_PENDING_KEY);
    }
  } catch {
    // Onboarding resume is best-effort only.
  }
}

export function onboardingStepsForMode(mode: OnboardingMode, knowledgeModeEnabled = true): OnboardingStep[] {
  const source = mode === "brief" ? BRIEF_ONBOARDING_STEPS : mode === "detailed" ? DETAILED_ONBOARDING_STEPS : [];
  if (knowledgeModeEnabled) {
    return source;
  }
  const knowledgeOnlySteps = new Set([
    "detailed-settings-embedding"
  ]);
  const readingCopy: Record<string, Partial<OnboardingStep>> = {
    "brief-settings": { body: "设置中可以配置工作模式、Zotero/Mendeley 同步、Mendeley OAuth、AI 模型路由和界面偏好；之后也能在这里重新播放新手指引。" },
    "detailed-agent": { body: "AI 助手支持围绕当前阅读论文、文献库与外部学术检索展开对话、翻译解释、整理批注与生成报告草稿，点击引用可直接跳回对应 PDF 页码。" }
  };
  return source
    .filter((step) => !knowledgeOnlySteps.has(step.id))
    .map((step) => ({ ...step, ...readingCopy[step.id] }));
}

export function onboardingStepIndexForId(mode: OnboardingRunMode, stepId: string, knowledgeModeEnabled = true) {
  const steps = onboardingStepsForMode(mode, knowledgeModeEnabled);
  const exact = steps.findIndex((step) => step.id === stepId);
  if (exact >= 0) {
    return exact;
  }
  const firstReaderStep = steps.findIndex((step) => step.requiresPaper);
  return firstReaderStep >= 0 ? firstReaderStep : 0;
}

export function selectionToPosition(selection: Selection, pageElement: HTMLElement, pageNumber: number, rotation = 0): LocalAnnotationPosition | null {
  if (selection.rangeCount === 0) {
    return null;
  }
  const pageRect = pageElement.getBoundingClientRect();
  if (pageRect.width <= 0 || pageRect.height <= 0) {
    return null;
  }
  const range = selection.getRangeAt(0);
  const rects = Array.from(range.getClientRects())
    .map((rect) => intersectRect(rect, pageRect))
    .filter((rect): rect is DOMRectLike => Boolean(rect && rect.width > 1 && rect.height > 1))
    .map((rect) => trimLineTrailingSpace(rect, pageElement))
    .map((rect) => rotateHighlightRect(
      {
      x: roundRatio(rect.left / pageRect.width),
      y: roundRatio(rect.top / pageRect.height),
      width: roundRatio(rect.width / pageRect.width),
      height: roundRatio(rect.height / pageRect.height)
      },
      360 - normalizePdfRotation(rotation)
    ));

  if (rects.length === 0) {
    return null;
  }

  return {
    schema: "pdf-text-selection-v1",
    pageNumber,
    pageWidth: Math.round(pageRect.width),
    pageHeight: Math.round(pageRect.height),
    rects
  };
}

/**
 * PDF.js text-item boxes include the advance width of trailing spaces, which
 * paints blank page area right of the last word of a selected line. When the
 * line rect reaches the right edge of its last text item, shrink it by that
 * trailing-space slack so highlights hug the selected text only.
 */
function trimLineTrailingSpace(rect: DOMRectLike, pageElement: HTMLElement): DOMRectLike {
  const rightEdge = rect.left + rect.width;
  let lastItem: { left: number; right: number; text: string } | null = null;
  for (const item of Array.from(pageElement.querySelectorAll<HTMLElement>(".textLayer span"))) {
    const box = item.getBoundingClientRect();
    if (box.width <= 0) {
      continue;
    }
    const overlap =
      Math.min(rect.top + rect.height, box.bottom) - Math.max(rect.top, box.top);
    if (overlap > 0 && box.right <= rightEdge + 1 && box.right > (lastItem?.right ?? -Infinity)) {
      lastItem = { left: box.left, right: box.right, text: item.textContent ?? "" };
    }
  }
  if (!lastItem || Math.abs(lastItem.right - rightEdge) > 2) {
    // Selection ends mid-line (partial selection) or no item matched: keep as-is.
    return rect;
  }
  const trailing = (lastItem.text.match(/\s+$/) ?? [""])[0].length;
  if (!trailing || lastItem.text.length === 0) {
    return rect;
  }
  const charWidth = (lastItem.right - lastItem.left) / lastItem.text.length;
  const slack = charWidth * trailing;
  if (slack <= 0.5 || slack >= rect.width) {
    return rect;
  }
  return { ...rect, width: Math.max(rect.width - slack, 2) };
}

export function selectionPageFrame(selection: Selection, fallback: HTMLDivElement | null): HTMLDivElement | null {
  const candidates = [selection.anchorNode, selection.focusNode];
  for (const node of candidates) {
    const element = node instanceof HTMLElement ? node : node?.parentElement;
    const frame = element?.closest<HTMLDivElement>(".pdf-page-frame");
    if (frame) {
      return frame;
    }
  }
  return fallback;
}

export function annotationHighlightRects(annotation: NonNullable<Paper["annotations"]>[number], pageNumber: number): LocalHighlightRect[] {
  if (annotationPageNumber(annotation) !== pageNumber || !isLocalAnnotationPosition(annotation.position)) {
    return [];
  }
  return annotation.position.rects.filter(
    (rect) =>
      isFiniteRatio(rect.x) &&
      isFiniteRatio(rect.y) &&
      rect.width > 0 &&
      rect.height > 0 &&
      rect.x < 1 &&
      rect.y < 1
  );
}

export function annotationPageNumber(annotation: NonNullable<Paper["annotations"]>[number]): number | null {
  if (typeof annotation.page_number === "number") {
    return annotation.page_number;
  }
  const position = annotation.position;
  if (isRecord(position)) {
    if (typeof position.pageNumber === "number") {
      return position.pageNumber;
    }
    if (typeof position.page === "number") {
      return position.page;
    }
    if (typeof position.pageIndex === "number") {
      return position.pageIndex + 1;
    }
  }
  return null;
}

export function annotationsForFile(annotations: NonNullable<Paper["annotations"]>, fileId?: number) {
  if (!fileId) {
    return annotations;
  }
  return annotations.filter((annotation) => !annotation.file_id || annotation.file_id === fileId);
}

export function isLocalAnnotationPosition(value: unknown): value is LocalAnnotationPosition {
  if (!isRecord(value) || value.schema !== "pdf-text-selection-v1" || !Array.isArray(value.rects)) {
    return false;
  }
  return value.rects.every(
    (rect) =>
      isRecord(rect) &&
      typeof rect.x === "number" &&
      typeof rect.y === "number" &&
      typeof rect.width === "number" &&
      typeof rect.height === "number"
  );
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function intersectRect(rect: DOMRect, bounds: DOMRect): DOMRectLike | null {
  const left = Math.max(rect.left, bounds.left);
  const top = Math.max(rect.top, bounds.top);
  const right = Math.min(rect.right, bounds.right);
  const bottom = Math.min(rect.bottom, bounds.bottom);
  if (right <= left || bottom <= top) {
    return null;
  }
  return {
    left: left - bounds.left,
    top: top - bounds.top,
    width: right - left,
    height: bottom - top
  };
}

export function roundRatio(value: number) {
  return Math.max(0, Math.min(1, Number(value.toFixed(5))));
}

export function isFiniteRatio(value: number) {
  return Number.isFinite(value) && value >= 0 && value <= 1;
}

export function normalizePdfRotation(value?: number | null) {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return 0;
  }
  return ((Math.round(value / 90) * 90) % 360 + 360) % 360;
}

export function rotateHighlightRect(rect: LocalHighlightRect, rotation: number): LocalHighlightRect {
  const normalized = normalizePdfRotation(rotation);
  if (normalized === 90) {
    return {
      x: roundRatio(1 - (rect.y + rect.height)),
      y: roundRatio(rect.x),
      width: roundRatio(rect.height),
      height: roundRatio(rect.width)
    };
  }
  if (normalized === 180) {
    return {
      x: roundRatio(1 - (rect.x + rect.width)),
      y: roundRatio(1 - (rect.y + rect.height)),
      width: roundRatio(rect.width),
      height: roundRatio(rect.height)
    };
  }
  if (normalized === 270) {
    return {
      x: roundRatio(rect.y),
      y: roundRatio(1 - (rect.x + rect.width)),
      width: roundRatio(rect.height),
      height: roundRatio(rect.width)
    };
  }
  return {
    x: roundRatio(rect.x),
    y: roundRatio(rect.y),
    width: roundRatio(rect.width),
    height: roundRatio(rect.height)
  };
}

/**
 * Vertical ratio a highlight keeps of the full line-box rect. DOM text-range
 * rects include leading/descender space, which makes stacked line highlights
 * look like one solid block. Shrinking the height and centering it restores a
 * per-line highlight with visible spacing between rows.
 */
export const HIGHLIGHT_TIGHTEN_RATIO = 0.68;
export const HIGHLIGHT_INSET_X = 0.004;

export function tightenHighlightRect(rect: LocalHighlightRect): LocalHighlightRect {
  const height = rect.height * HIGHLIGHT_TIGHTEN_RATIO;
  return {
    x: rect.x + rect.width * HIGHLIGHT_INSET_X,
    y: rect.y + (rect.height - height) / 2,
    width: rect.width * (1 - HIGHLIGHT_INSET_X * 2),
    height
  };
}

export function colorWithAlpha(color: string, alpha: number) {
  const match = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(color);
  if (!match) {
    return `rgba(250, 204, 21, ${alpha})`;
  }
  const [, red, green, blue] = match;
  return `rgba(${parseInt(red, 16)}, ${parseInt(green, 16)}, ${parseInt(blue, 16)}, ${alpha})`;
}

export type HighlightSegment = {
  rect: LocalHighlightRect;
  color: string;
};

/**
 * Flatten overlapping highlight rectangles into non-overlapping segments.
 *
 * Entries are ordered topmost-first: when two highlight rectangles overlap,
 * the earlier entry wins and the later one is cut away from the shared area,
 * like a paper highlighter where the newer layer covers the older. Every pixel
 * region is rendered exactly once, so stacked semi-transparent highlights no
 * longer accumulate and darken the middle lines of overlapping annotations.
 */
export function flattenHighlightRects(entries: Array<{ rect: LocalHighlightRect; color: string }>): HighlightSegment[] {
  const segments: HighlightSegment[] = [];
  for (const entry of entries) {
    for (const fragment of subtractRects(entry.rect, segments.map((segment) => segment.rect))) {
      if (fragment.width > 1e-4 && fragment.height > 1e-4) {
        segments.push({ rect: fragment, color: entry.color });
      }
    }
  }
  return segments;
}

function subtractRects(rect: LocalHighlightRect, claims: LocalHighlightRect[]): LocalHighlightRect[] {
  let parts = [rect];
  for (const claim of claims) {
    const next: LocalHighlightRect[] = [];
    for (const part of parts) {
      const overlapLeft = Math.max(part.x, claim.x);
      const overlapRight = Math.min(part.x + part.width, claim.x + claim.width);
      const overlapTop = Math.max(part.y, claim.y);
      const overlapBottom = Math.min(part.y + part.height, claim.y + claim.height);
      if (overlapLeft >= overlapRight || overlapTop >= overlapBottom) {
        next.push(part);
        continue;
      }
      const partRight = part.x + part.width;
      if (overlapLeft > part.x) {
        next.push({ x: part.x, y: part.y, width: overlapLeft - part.x, height: part.height });
      }
      if (partRight > overlapRight) {
        next.push({ x: overlapRight, y: part.y, width: partRight - overlapRight, height: part.height });
      }
      if (overlapTop > part.y) {
        next.push({ x: overlapLeft, y: part.y, width: overlapRight - overlapLeft, height: overlapTop - part.y });
      }
      const partBottom = part.y + part.height;
      if (partBottom > overlapBottom) {
        next.push({ x: overlapLeft, y: overlapBottom, width: overlapRight - overlapLeft, height: partBottom - overlapBottom });
      }
    }
    parts = next;
  }
  return parts;
}

export function pdfTextSearchMatches(parsedText: string, query: string): PdfSearchMatch[] {
  const keyword = query.trim().toLocaleLowerCase();
  if (!parsedText.trim() || !keyword) {
    return [];
  }
  const matches: PdfSearchMatch[] = [];
  for (const page of parsedPdfPages(parsedText)) {
    const haystack = page.text.toLocaleLowerCase();
    let index = haystack.indexOf(keyword);
    while (index >= 0 && matches.length < 200) {
      matches.push({
        pageNumber: page.pageNumber,
        index,
        snippet: textSnippet(page.text, index, query.length)
      });
      index = haystack.indexOf(keyword, index + Math.max(keyword.length, 1));
    }
  }
  return matches;
}

export function parsedPdfPages(parsedText: string) {
  const marker = /^\[Page\s+(\d+)\]\s*$/gim;
  const pages: Array<{ pageNumber: number; text: string }> = [];
  const markers = [...parsedText.matchAll(marker)];
  if (markers.length === 0) {
    return [{ pageNumber: 1, text: parsedText }];
  }
  markers.forEach((match, index) => {
    const start = (match.index ?? 0) + match[0].length;
    const end = index + 1 < markers.length ? markers[index + 1].index ?? parsedText.length : parsedText.length;
    pages.push({
      pageNumber: Number(match[1]) || index + 1,
      text: parsedText.slice(start, end).trim()
    });
  });
  return pages;
}

export function textSnippet(text: string, index: number, length: number) {
  const compact = text.replace(/\s+/g, " ").trim();
  const safeIndex = Math.max(0, Math.min(index, compact.length));
  const start = Math.max(0, safeIndex - 42);
  const end = Math.min(compact.length, safeIndex + Math.max(length, 1) + 64);
  return `${start > 0 ? "..." : ""}${compact.slice(start, end)}${end < compact.length ? "..." : ""}`;
}

export function renderPdfSearchTextItem(text: string, query: string) {
  const keyword = query.trim();
  if (!keyword) {
    return escapeHtml(text);
  }

  const pattern = new RegExp(escapeRegExp(keyword), "gi");
  let cursor = 0;
  let result = "";

  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    const value = match[0] ?? "";
    if (!value) {
      continue;
    }
    result += escapeHtml(text.slice(cursor, index));
    result += `<mark class="pdf-search-mark">${escapeHtml(value)}</mark>`;
    cursor = index + value.length;
  }

  result += escapeHtml(text.slice(cursor));
  return result;
}

export function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function escapeHtml(value: string) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

/**
 * Wrap citation markers like [12], [3, 7] or [5-8] in clickable spans so the
 * reader can jump from an in-text citation to the bibliography entry. Input is
 * already-escaped HTML; brackets and digits are unaffected by escaping.
 * When `hitNumber` matches the first cited number, the marker gets the
 * transient `pdf-citation-hit` class instead.
 */
export function wrapCitationMarkers(html: string, hitNumber?: string | null): string {
  return html.replace(/\[(\d+(?:\s*[,\-–—]\s*\d+)*)\]/g, (match, inner: string) => {
    const first = inner.trim().split(/[\s,，\-–—]+/)[0] ?? "";
    if (!first) {
      return match;
    }
    const className = hitNumber && first === hitNumber ? "pdf-citation-hit" : "pdf-citation-marker";
    return `<span class="${className}" data-citation="${first}">${match}</span>`;
  });
}

/**
 * Decorate a PDF.js text layer in place: wrap citation markers and search hits
 * with clickable/highlighted spans across the WHOLE layer.
 *
 * PDF.js splits text into many positioned spans, so a citation like [17] is
 * often spread over several spans (e.g. "…1970s [", "17", "], fashion…") and
 * a per-span regex can never match it. This walks the spans in DOM order,
 * concatenates their text, finds matches on the concatenated text, then
 * rebuilds only the spans that intersect a match.
 */
export function decorateTextLayerSpans(layer: HTMLElement, searchQuery: string, citationNumber: string | null): boolean {
  const spans = Array.from(layer.children).filter((child): child is HTMLElement => child.tagName === "SPAN");
  if (spans.length === 0) {
    return false;
  }
  // pdf.js 在渲染完成后追加 .endOfContent 标记；未出现前文本层不完整，跳过。
  if (!layer.querySelector(".endOfContent")) {
    return false;
  }
  let full = "";
  const entries = spans.map((element) => {
    const start = full.length;
    full += element.textContent ?? "";
    return { element, start, end: full.length };
  });
  if (!full.trim()) {
    return false;
  }

  type WrapRange = { start: number; end: number; className: string; citation?: string };
  const ranges: WrapRange[] = [];
  const citationPattern = /\[(\d+(?:\s*[,\-–—]\s*\d+)*)\]/g;
  for (const match of full.matchAll(citationPattern)) {
    const first = (match[1] ?? "").trim().split(/[\s,，\-–—]+/)[0];
    if (!first) {
      continue;
    }
    ranges.push({
      start: match.index,
      end: match.index + match[0].length,
      className: citationNumber && first === citationNumber ? "pdf-citation-hit" : "pdf-citation-marker",
      citation: first
    });
  }
  const query = searchQuery.trim();
  if (query) {
    const haystack = full.toLocaleLowerCase();
    const needle = query.toLocaleLowerCase();
    let index = haystack.indexOf(needle);
    while (index >= 0 && ranges.length < 400) {
      ranges.push({ start: index, end: index + needle.length, className: "pdf-search-mark" });
      index = haystack.indexOf(needle, index + Math.max(needle.length, 1));
    }
  }
  if (ranges.length === 0) {
    return false;
  }
  ranges.sort((a, b) => a.start - b.start);

  let changed = false;
  for (const entry of entries) {
    const local = ranges.filter((range) => range.start < entry.end && range.end > entry.start);
    if (local.length === 0) {
      continue;
    }
    let html = "";
    let cursor = entry.start;
    for (const range of local) {
      // 只取该 span 与匹配区间的交集，其余字符按普通文本处理。
      const from = Math.max(range.start, entry.start);
      const to = Math.min(range.end, entry.end);
      if (to <= from) {
        continue;
      }
      if (from > cursor) {
        html += escapeHtml(full.slice(cursor, from));
      }
      const inner = full.slice(from, to);
      html +=
        range.className === "pdf-search-mark"
          ? `<mark class="pdf-search-mark">${escapeHtml(inner)}</mark>`
          : `<span class="${range.className}" data-citation="${range.citation}">${escapeHtml(inner)}</span>`;
      cursor = to;
    }
    if (cursor < entry.end) {
      html += escapeHtml(full.slice(cursor, entry.end));
    }
    if (entry.element.innerHTML !== html) {
      entry.element.innerHTML = html;
      changed = true;
    }
  }
  return changed;
}

export function fileDisplayName(file: NonNullable<Paper["files"]>[number], index: number) {
  const name = file.original_name || file.path?.split(/[\\/]/).pop() || `PDF ${index + 1}`;
  const pages = file.page_count ? ` · ${file.page_count} 页` : "";
  const status =
    file.parse_status === "parsed" ? " · 已解析" : file.parse_status === "remote" ? " · 云端未下载" : file.parse_status === "missing" ? " · 文件丢失" : "";
  return `${index + 1}. ${name}${pages}${status}`;
}

export function isMendeleyRemoteFile(file?: PaperFile | null) {
  return Boolean(file && (file.parse_status === "remote" || (file.source === "mendeley-api" && file.path?.startsWith("mendeley-api://"))));
}

export function isEditableKeyboardTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tagName = target.tagName.toLowerCase();
  return tagName === "input" || tagName === "textarea" || tagName === "select" || target.isContentEditable;
}

export function pdfReaderStateKey(paperId: number) {
  return `paper-agent.pdfReaderState.${paperId}`;
}

export function readPdfReaderState(paperId: number): PdfReaderState {
  try {
    const raw = window.localStorage.getItem(pdfReaderStateKey(paperId));
    if (!raw) {
      return {};
    }
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed)) {
      return {};
    }
    const filePages: Record<string, number> | undefined = isRecord(parsed.filePages) ? {} : undefined;
    if (filePages && isRecord(parsed.filePages)) {
      for (const [key, value] of Object.entries(parsed.filePages)) {
        const page = Number(value);
        if (key && Number.isInteger(page) && page > 0) {
          filePages[key] = page;
        }
      }
    }
    const bookmarks: Record<string, PdfBookmark[]> | undefined = isRecord(parsed.bookmarks) ? {} : undefined;
    if (bookmarks && isRecord(parsed.bookmarks)) {
      for (const [key, value] of Object.entries(parsed.bookmarks)) {
        if (!Array.isArray(value)) {
          continue;
        }
        const items = value
          .filter((item): item is PdfBookmark => {
            if (!isRecord(item)) {
              return false;
            }
            return (
              typeof item.id === "string" &&
              typeof item.label === "string" &&
              typeof item.createdAt === "string" &&
              typeof item.page === "number" &&
              Number.isInteger(item.page) &&
              item.page > 0
            );
          })
          .slice(0, 80)
          .sort((left, right) => left.page - right.page || left.createdAt.localeCompare(right.createdAt));
        if (key && items.length > 0) {
          bookmarks[key] = items;
        }
      }
    }
    const viewMode =
      parsed.viewMode === "custom" || parsed.viewMode === "fit-width" || parsed.viewMode === "fit-page" || parsed.viewMode === "auto"
        ? parsed.viewMode
        : undefined;
    const pageLayout = parsed.pageLayout === "continuous" || parsed.pageLayout === "single" ? parsed.pageLayout : undefined;
    const spreadMode = parsed.spreadMode === "none" || parsed.spreadMode === "odd" || parsed.spreadMode === "even" ? parsed.spreadMode : undefined;
    const readerTheme = parsed.readerTheme === "light" || parsed.readerTheme === "warm" || parsed.readerTheme === "dark" ? parsed.readerTheme : undefined;
    const rotation = typeof parsed.rotation === "number" && Number.isFinite(parsed.rotation) ? normalizePdfRotation(parsed.rotation) : undefined;
    return {
      fileId: typeof parsed.fileId === "number" && Number.isInteger(parsed.fileId) ? parsed.fileId : null,
      page: typeof parsed.page === "number" && Number.isInteger(parsed.page) && parsed.page > 0 ? parsed.page : undefined,
      filePages,
      bookmarks,
      scale: typeof parsed.scale === "number" && Number.isFinite(parsed.scale) ? parsed.scale : undefined,
      viewMode,
      pageLayout,
      ...(spreadMode ? { spreadMode } : {}),
      ...(readerTheme ? { readerTheme } : {}),
      rotation
    };
  } catch {
    return {};
  }
}

export function updatePdfReaderState(paperId: number, updater: (current: PdfReaderState) => PdfReaderState) {
  try {
    const next = updater(readPdfReaderState(paperId));
    window.localStorage.setItem(pdfReaderStateKey(paperId), JSON.stringify(next));
  } catch {
    // Reading state is a convenience preference; storage failures should not block reading.
  }
}

export function chooseReaderFileId(files: NonNullable<Paper["files"]>, preferredFileId?: number | null) {
  const preferred = preferredFileId ? files.find((file) => file.id === preferredFileId) : undefined;
  if (preferred && !isMendeleyRemoteFile(preferred)) {
    return preferred.id;
  }
  return files.find((file) => !isMendeleyRemoteFile(file))?.id ?? preferred?.id ?? files[0]?.id ?? null;
}

export function readerPageForFile(state: PdfReaderState, fileId?: number | null) {
  if (!fileId || !state.filePages) {
    return undefined;
  }
  const page = state.filePages[String(fileId)];
  return Number.isInteger(page) && page > 0 ? page : undefined;
}

export function pdfBookmarksForFile(state: PdfReaderState, fileId?: number | null) {
  if (!fileId || !state.bookmarks) {
    return [];
  }
  return [...(state.bookmarks[String(fileId)] ?? [])].sort((left, right) => left.page - right.page || left.createdAt.localeCompare(right.createdAt));
}

export function formatBookmarkTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "手动书签";
  }
  return date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
}

export function clampPdfPage(value: number, maxPage?: number | null) {
  const page = Number.isInteger(value) && value > 0 ? value : 1;
  return maxPage && maxPage > 0 ? Math.min(page, maxPage) : page;
}

export function clampPdfScale(value?: number) {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return 1.05;
  }
  return Math.max(0.5, Math.min(4, Number(value.toFixed(2))));
}

export function pdfZoomLabel(viewMode: PdfViewMode, scale: number) {
  if (viewMode === "auto") {
    return "自动缩放";
  }
  if (viewMode === "fit-page") {
    return "适合页面";
  }
  if (viewMode === "fit-width") {
    return "适合页宽";
  }
  return `${Math.round(clampPdfScale(scale) * 100)}%`;
}

export function pdfZoomSelectValue(scale: number) {
  const clamped = clampPdfScale(scale);
  const exact = PDF_ZOOM_OPTIONS.find((option) => Number(option.value) === clamped);
  return exact?.value ?? String(clamped);
}

export function pdfPageSizingProps(viewMode: PdfViewMode, scale: number, fitWidth?: number, fitPageHeight?: number) {
  if ((viewMode === "auto" || viewMode === "fit-width") && fitWidth) {
    return { width: fitWidth };
  }
  if (viewMode === "fit-page" && fitPageHeight) {
    return { height: fitPageHeight };
  }
  return { scale: clampPdfScale(scale) };
}

export function totalPdfPageCount(pages?: number | null, filePages?: number | null, fallbackPage = 1) {
  const candidates = [pages, filePages, fallbackPage].filter((value): value is number => typeof value === "number" && Number.isFinite(value) && value > 0);
  return Math.max(1, ...candidates.map((value) => Math.floor(value)));
}

export function buildPdfNavigationPages(
  pageCount: number,
  annotations: NonNullable<Paper["annotations"]>,
  matches: PdfSearchMatch[]
) {
  const count = Math.min(Math.max(pageCount, 0), 300);
  const annotationCounts = new Map<number, number>();
  const searchCounts = new Map<number, number>();
  annotations.forEach((annotation) => {
    const pageNumber = annotationPageNumber(annotation);
    if (pageNumber) {
      annotationCounts.set(pageNumber, (annotationCounts.get(pageNumber) ?? 0) + 1);
    }
  });
  matches.forEach((match) => {
    searchCounts.set(match.pageNumber, (searchCounts.get(match.pageNumber) ?? 0) + 1);
  });
  return Array.from({ length: count }, (_, index) => {
    const pageNumber = index + 1;
    return {
      pageNumber,
      annotationCount: annotationCounts.get(pageNumber) ?? 0,
      searchCount: searchCounts.get(pageNumber) ?? 0
    };
  });
}

export async function flattenPdfOutline(pdf: PdfOutlineDocumentLike): Promise<PdfOutlineItem[]> {
  const outline = (await pdf.getOutline()) as RawPdfOutlineNode[] | null;
  if (!outline?.length) {
    return [];
  }
  const items: PdfOutlineItem[] = [];

  async function visit(nodes: RawPdfOutlineNode[], depth: number, prefix: string) {
    for (let index = 0; index < nodes.length && items.length < 250; index += 1) {
      const node = nodes[index];
      const id = `${prefix}-${index}`;
      const title = node.title?.trim() || "未命名目录项";
      items.push({
        id,
        title,
        pageNumber: await resolvePdfOutlinePage(pdf, node.dest),
        depth: Math.min(depth, 6)
      });
      if (node.items?.length) {
        await visit(node.items, depth + 1, id);
      }
    }
  }

  await visit(outline, 0, "outline");
  return items;
}

export async function resolvePdfOutlinePage(pdf: PdfOutlineDocumentLike, dest: RawPdfOutlineNode["dest"]): Promise<number | null> {
  if (!dest) {
    return null;
  }
  try {
    const explicitDest = typeof dest === "string" ? await pdf.getDestination(dest) : dest;
    if (!Array.isArray(explicitDest) || !explicitDest[0]) {
      return null;
    }
    const target = explicitDest[0];
    if (typeof target === "number") {
      return Math.max(1, Math.min(pdf.numPages, target + 1));
    }
    const pageIndex = await pdf.getPageIndex(target);
    return Math.max(1, Math.min(pdf.numPages, pageIndex + 1));
  } catch {
    return null;
  }
}

export function singleLine(value: string, maxLength = 96) {
  const compact = value.replace(/\s+/g, " ").trim();
  return compact.length > maxLength ? `${compact.slice(0, maxLength)}...` : compact || "空内容";
}

export function sectionPageLabel(section: { pageStart?: number | null; pageEnd?: number | null }) {
  if (!section.pageStart && !section.pageEnd) {
    return "页码待识别";
  }
  if (section.pageStart && section.pageEnd && section.pageStart !== section.pageEnd) {
    return `第 ${section.pageStart}-${section.pageEnd} 页`;
  }
  return `第 ${section.pageStart || section.pageEnd} 页`;
}

export function sectionPreview(text: string, length = 220) {
  const compact = text.replace(/\s+/g, " ").trim();
  return compact.length > length ? `${compact.slice(0, length)}...` : compact || "该章节暂未提取到正文片段。";
}

export function paperToDraft(paper: Paper): MetadataDraft {
  return {
    title: paper.title ?? "",
    authorsText: (paper.authors ?? []).map((author) => author.name).join("\n"),
    year: paper.year ?? "",
    doi: paper.doi ?? "",
    arxivId: paper.arxiv_id ?? "",
    venue: paper.venue ?? "",
    abstract: paper.abstract ?? "",
    readStatus: READ_STATUS_OPTIONS.some((option) => option.value === paper.read_status) ? paper.read_status : "unread",
    tagsText: (paper.tags ?? []).join("\n"),
    collectionsText: (paper.collections ?? []).join("\n")
  };
}

export function authorsFromText(value: string) {
  return namesFromText(value).map((name) => ({ name, role: "author" }));
}

export function namesFromText(value: string) {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const raw of value.split(/\r?\n/)) {
    const name = raw.trim();
    const key = name.toLocaleLowerCase();
    if (name && !seen.has(key)) {
      names.push(name);
      seen.add(key);
    }
  }
  return names;
}

export function authorsSummary(authors: Paper["authors"]) {
  const names = (authors ?? []).map((author) => author.name).filter(Boolean);
  if (names.length === 0) {
    return "未知作者";
  }
  if (names.length === 1) {
    return names[0];
  }
  return `${names[0]} 等 ${names.length} 人`;
}

export function paperFileCount(paper: Paper) {
  return paper.file_count ?? paper.files?.length ?? 0;
}

export function paperAvailableFileCount(paper: Paper) {
  return paper.available_file_count ?? paper.files?.filter((file) => !isMendeleyRemoteFile(file) && file.parse_status !== "missing").length ?? 0;
}

export function paperAnnotationCount(paper: Paper) {
  return paper.annotation_count ?? paper.annotations?.length ?? 0;
}

export function syncDetailParts(
  result: SyncResult,
  options: { fileLabel?: string; includeCollections?: boolean; includeDownloads?: boolean } = {}
) {
  const fileLabel = options.fileLabel ?? "文件";
  const parts = [
    `${result.papers} 篇论文`,
    `新增 ${result.createdPapers ?? 0}`,
    `更新 ${result.updatedPapers ?? 0}`
  ];
  if (typeof result.files === "number") {
    parts.push(`${result.files} 个${fileLabel}`);
    if (typeof result.createdFiles === "number" || typeof result.updatedFiles === "number") {
      parts.push(`${fileLabel}新增 ${result.createdFiles ?? 0}`);
      parts.push(`${fileLabel}更新 ${result.updatedFiles ?? 0}`);
    }
  }
  if (typeof result.annotations === "number") {
    parts.push(`${result.annotations} 条批注`);
    if (typeof result.createdAnnotations === "number" || typeof result.updatedAnnotations === "number") {
      parts.push(`批注新增 ${result.createdAnnotations ?? 0}`);
      parts.push(`批注更新 ${result.updatedAnnotations ?? 0}`);
    }
  }
  if (options.includeCollections && typeof result.collections === "number") {
    parts.push(`${result.collections} 个文件夹`);
  }
  if (options.includeDownloads && result.downloadedFiles) {
    parts.push(`下载 ${result.downloadedFiles} 个文件`);
  }
  if (options.includeDownloads && result.failedDownloads) {
    parts.push(`下载失败 ${result.failedDownloads} 个`);
  }
  return parts;
}

export function syncSummary(
  prefix: string,
  result: SyncResult,
  options: { fileLabel?: string; includeCollections?: boolean; includeDownloads?: boolean } = {}
) {
  const parts = syncDetailParts(result, options);
  return `${prefix}：${parts.join("，")}`;
}

export function sourceLabel(source: string) {
  const labels: Record<string, string> = {
    zotero: "Zotero",
    "mendeley-local": "Mendeley",
    "mendeley-api": "Mendeley 云端",
    metadata: "元数据",
    local: "本地"
  };
  return labels[source] ?? source;
}

export function syncActionLabel(action: string) {
  const labels: Record<string, string> = {
    import: "同步",
    "import-local": "本地导入",
    sync: "官方同步"
  };
  return labels[action] ?? action;
}

export function syncStatusLabel(status: string) {
  const labels: Record<string, string> = {
    success: "成功",
    failed: "失败"
  };
  return labels[status] ?? status;
}

export function diagnosticStatusLabel(status: string) {
  const labels: Record<string, string> = {
    ok: "正常",
    warning: "待处理",
    error: "失败"
  };
  return labels[status] ?? status;
}

export function diagnosticStatusClass(status: string) {
  return status === "ok" ? "ok" : status === "error" ? "error" : "warning";
}

export function syncHistoryOptions(run: SyncHistoryItem) {
  return {
    fileLabel: run.source === "mendeley-api" ? "文件" : "PDF",
    includeCollections: run.source === "zotero" || run.source === "mendeley-api",
    includeDownloads: run.source === "mendeley-api"
  };
}

export function syncHistorySummary(run: SyncHistoryItem) {
  return syncDetailParts(run.summary, syncHistoryOptions(run)).join("，");
}

export function readStatusLabel(status: string) {
  return READ_STATUS_OPTIONS.find((option) => option.value === status)?.label ?? status;
}

export function fileFilterLabel(value: string) {
  const labels: Record<string, string> = {
    available: "可阅读 PDF",
    all: "全部文献",
    remote: "云端未下载",
    without: "无 PDF",
    missing: "文件丢失",
    with: "有 PDF"
  };
  return labels[value] ?? value;
}

export function librarySearchScopeLabel(value: string) {
  const labels: Record<string, string> = {
    all: "全部内容",
    metadata: "元数据",
    text: "PDF 正文",
    sections: "论文结构",
    annotations: "批注笔记",
    reports: "阅读报告"
  };
  return labels[value] ?? value;
}

export function librarySearchTypeLabel(value: string) {
  const labels: Record<string, string> = {
    metadata: "元数据",
    text: "PDF 正文",
    section: "章节",
    annotation: "批注",
    report: "报告"
  };
  return labels[value] ?? value;
}

export function librarySearchIndexLabel(index: LibrarySearchResult["index"]) {
  if (!index?.available) {
    return "普通检索";
  }
  const rebuilt = index.rebuilt ? "，刚刚更新" : index.stale ? "，待更新" : "";
  return `FTS 索引：${index.documents ?? 0} 个片段${rebuilt}`;
}

export function knowledgeChunkStatusLabel(status: KnowledgeChunkStatus) {
  const suffix = status.rebuilt ? "，刚刚更新" : status.stale ? "，待重建" : "";
  return `知识块：${status.chunks ?? 0} 个 / ${status.papers ?? 0} 篇${suffix}`;
}

export function knowledgeEmbeddingStatusLabel(status: KnowledgeEmbeddingStatus) {
  if (!status.configured) {
    return status.provider === "disabled" ? "语义索引：未启用" : "语义索引：配置不完整";
  }

  const suffix = status.stale ? `，待处理 ${status.pending}` : "，已就绪";
  return `语义索引：${status.embedded}/${status.chunks}${suffix}`;
}

export function paperKnowledgeStatusLabel(status: PaperKnowledgeStatus) {
  if (!status.ready) {
    return status.embedding.configured ? "本文尚未进入知识库，请先解析 PDF 或刷新本文知识块。" : "本文尚未进入知识库，且 Embedding 未启用。";
  }
  const chunkText = `知识块 ${status.chunk.chunks} 个`;
  if (!status.embedding.configured) {
    return `${chunkText}；语义索引未启用。`;
  }
  const failedText = status.embedding.failed ? `，失败 ${status.embedding.failed}` : "";
  const staleText = status.embedding.staleEmbeddings ? `，过期 ${status.embedding.staleEmbeddings}` : "";
  return `${chunkText}；语义索引 ${status.embedding.embedded}/${status.embedding.chunks}，待处理 ${status.embedding.pending}${failedText}${staleText}。`;
}

export function knowledgeChunkTypeLabel(value: string) {
  const labels: Record<string, string> = {
    metadata: "元数据",
    text: "PDF 正文",
    section: "论文结构",
    annotation: "批注",
    report: "报告"
  };
  return labels[value] ?? value;
}

export function knowledgeMaterialStatusLabel(value: string) {
  const labels: Record<string, string> = {
    grounded: "证据较充分",
    limited: "证据覆盖有限",
    insufficient: "证据不足"
  };
  return labels[value] ?? value;
}

export function getKnowledgeGuidance(
  status: KnowledgeChunkStatus | null,
  embedding: KnowledgeEmbeddingStatus | null,
  list: KnowledgeChunkListResult | null,
  answer: KnowledgeQuestionAnswer | null
): { tone: "info" | "warning" | "danger" | "ok"; title: string; detail: string; actions: KnowledgeGuidanceAction[] } | null {
  if (!status) {
    return {
      tone: "info",
      title: "知识库状态尚未加载",
      detail: "先刷新知识块状态，确认本地文献是否已经进入可检索、可问答的知识库。",
      actions: ["refresh", "rebuildChunks"]
    };
  }
  if ((status.chunks ?? 0) === 0) {
    return {
      tone: "danger",
      title: "当前没有可用知识块",
      detail: "请先导入或关联 PDF，并重建知识块；只有进入知识块的内容才能被语义检索和全库问答引用。",
      actions: ["rebuildChunks"]
    };
  }
  if (status.stale) {
    return {
      tone: "warning",
      title: "知识块可能不是最新",
      detail: "文献、批注、报告或解析正文发生变化后，需要重建知识块，避免问答引用旧内容。",
      actions: ["rebuildChunks", "refresh"]
    };
  }
  if (embedding && embedding.configured && ((embedding.pending ?? 0) > 0 || embedding.stale)) {
    return {
      tone: "warning",
      title: "语义索引待更新",
      detail: "仍可使用关键词检索和混合检索，但生成语义索引后，自然语言问题召回会更稳。",
      actions: ["rebuildEmbeddings", "search"]
    };
  }
  if (embedding && !embedding.configured) {
    return {
      tone: "info",
      title: "语义索引未启用",
      detail: "当前会以关键词证据为主；如需更自然的跨论文召回，可在设置中配置 Embedding 后生成语义索引。",
      actions: ["search", "ask"]
    };
  }
  if (list && list.items.length === 0) {
    return {
      tone: "warning",
      title: "当前条件没有匹配知识块",
      detail: "可以放宽筛选范围、换一个关键词，或直接用自然语言发起全库问答让系统重新召回证据。",
      actions: ["refresh", "search", "ask"]
    };
  }
  if (answer?.materialStatus?.level === "insufficient") {
    return {
      tone: "danger",
      title: "全库问答证据不足",
      detail: "系统没有召回可引用材料。建议重建知识块、生成语义索引，或调整问题关键词后再试。",
      actions: ["rebuildChunks", "rebuildEmbeddings", "search"]
    };
  }
  return null;
}

export function knowledgeGuidanceActionLabel(action: KnowledgeGuidanceAction) {
  const labels: Record<KnowledgeGuidanceAction, string> = {
    rebuildChunks: "重建知识块",
    rebuildEmbeddings: "生成语义索引",
    refresh: "刷新知识块",
    search: "证据检索",
    ask: "全库问答"
  };
  return labels[action];
}

export function readerNavigationType(value: string): ReaderNavigationRequest["type"] {
  if (value === "text" || value === "section" || value === "annotation" || value === "report" || value === "metadata") {
    return value;
  }
  if (value === "sections") {
    return "section";
  }
  if (value === "annotations") {
    return "annotation";
  }
  if (value === "reports") {
    return "report";
  }
  return "metadata";
}

export function readerNavigationMessage(request: ReaderNavigationRequest) {
  if (request.type === "section") {
    return request.pageNumber ? `已打开章节定位：第 ${request.pageNumber} 页` : "已打开章节结果";
  }
  if (request.type === "annotation") {
    return request.pageNumber ? `已打开批注定位：第 ${request.pageNumber} 页` : "已打开批注结果";
  }
  if (request.type === "text") {
    return request.pageNumber ? `已打开正文匹配：第 ${request.pageNumber} 页` : "已打开正文匹配";
  }
  if (request.type === "report") {
    return "已打开报告结果";
  }
  return "已打开文献信息";
}

export function discoverySourceLabel(value: string) {
  const labels: Record<string, string> = {
    auto: "全部来源",
    arxiv: "arXiv",
    openalex: "OpenAlex",
    semantic_scholar: "Semantic Scholar",
    crossref: "Crossref"
  };
  return labels[value] ?? value;
}

export function discoveryCandidateStatusLabel(value: string) {
  const labels: Record<string, string> = {
    new: "新候选",
    saved: "已收藏",
    ignored: "已忽略",
    imported: "已导入"
  };
  return labels[value] ?? value;
}

export function dateTimeLabel(value?: string | null) {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  });
}

export function discoveryAuthorsPreview(authors: Array<{ name: string }>) {
  const names = authors.map((author) => author.name).filter(Boolean);
  if (names.length === 0) {
    return "作者信息暂缺";
  }
  if (names.length <= 3) {
    return names.join("，");
  }
  return `${names.slice(0, 3).join("，")} 等 ${names.length} 人`;
}

export function discoveryCandidateKey(candidate: DiscoveryCandidate) {
  return `${candidate.source}:${candidate.doi || candidate.arxiv_id || candidate.externalId || candidate.title}`;
}

export function discoveryPdfCheckLabel(result?: DiscoveryPdfCheckResult | null, hasPdfUrl = false) {
  if (!result) {
    return hasPdfUrl ? "PDF 未检查" : "无 PDF";
  }
  const labels: Record<string, string> = {
    available: "PDF 可下载",
    missing: "无 PDF",
    unauthorized: "需权限",
    not_found: "链接失效",
    timeout: "检查超时",
    non_pdf: "非 PDF",
    error: "检查失败",
    unknown: "待确认"
  };
  return labels[result.status] ?? result.status;
}

export function discoveryPdfCheckMessage(result: DiscoveryPdfCheckResult) {
  const detail = result.httpStatus ? `HTTP ${result.httpStatus}` : result.contentType || "";
  return [discoveryPdfCheckLabel(result, Boolean(result.url)), result.message, detail].filter(Boolean).join(" · ");
}

export function selectedDiscoveryCandidates(candidates: DiscoveryCandidate[], selectedKeys: string[]) {
  const selected = new Set(selectedKeys);
  return candidates.filter((candidate) => selected.has(discoveryCandidateKey(candidate)));
}

export function filterAndSortDiscoveryCandidates(
  candidates: DiscoveryCandidate[],
  options: { sort: "submitted-desc" | "relevance" | "year-desc" | "citations-desc"; onlyOpenAccess: boolean; onlyWithPdf: boolean; hideExisting: boolean }
) {
  const filtered = candidates.filter((candidate) => {
    if (options.onlyOpenAccess && !candidate.isOpenAccess) {
      return false;
    }
    if (options.onlyWithPdf && !candidate.pdfUrl) {
      return false;
    }
    if (options.hideExisting && candidate.existingPaperId) {
      return false;
    }
    return true;
  });
  if (options.sort === "relevance") {
    return filtered;
  }
  return [...filtered].sort((left, right) => {
    if (options.sort === "submitted-desc") {
      return discoverySubmittedValue(right) - discoverySubmittedValue(left) || discoveryYearValue(right) - discoveryYearValue(left);
    }
    if (options.sort === "year-desc") {
      return discoveryYearValue(right) - discoveryYearValue(left) || discoveryCitationValue(right) - discoveryCitationValue(left);
    }
    return discoveryCitationValue(right) - discoveryCitationValue(left) || discoveryYearValue(right) - discoveryYearValue(left);
  });
}

export function discoverySubmittedValue(candidate: DiscoveryCandidate) {
  const value = Date.parse(candidate.submittedAt || candidate.updatedAt || "");
  return Number.isFinite(value) ? value : 0;
}

export function discoveryYearValue(candidate: DiscoveryCandidate) {
  const year = Number(candidate.year);
  return Number.isFinite(year) ? year : 0;
}

export function discoveryCitationValue(candidate: DiscoveryCandidate) {
  return typeof candidate.citationCount === "number" && Number.isFinite(candidate.citationCount) ? candidate.citationCount : -1;
}

export function discoveryBatchStatusLabel(value: string) {
  const labels: Record<string, string> = {
    created: "已新建",
    existing: "已存在",
    failed: "失败"
  };
  return labels[value] ?? value;
}

export function discoveryBatchStatusClass(value: string) {
  if (value === "created") return "ok";
  if (value === "failed") return "error";
  return "muted";
}

export function discoveryDownloadedFileLabel(file: DiscoveryDownloadedFile) {
  const status = file.status === "existing" ? "PDF 已存在" : file.status === "downloaded" ? "PDF 已下载" : `PDF ${file.status}`;
  const pageText = file.pageCount ? `，${file.pageCount} 页` : "";
  const sectionText = file.sectionsCreated ? `，已解析 ${file.sectionsCreated} 个章节` : "";
  const parseText = file.parseQueued ? "，正文解析已排队" : "";
  return `${status}${pageText}${sectionText}${parseText}`;
}

export function discoveryCandidatesToMarkdown(
  candidates: DiscoveryCandidate[],
  options: { title: string; exportedAt: string; query?: string | null }
) {
  const lines = [`# ${options.title}`, "", `导出时间：${options.exportedAt}`, `候选数量：${candidates.length}`];
  if (options.query) {
    lines.push(`检索条件：${options.query}`);
  }
  lines.push("");
  candidates.forEach((candidate, index) => {
    const poolItem = candidate as Partial<DiscoveryCandidatePoolItem>;
    lines.push(`## ${index + 1}. ${candidate.title || "未命名候选"}`);
    lines.push(`- 来源：${discoverySourceLabel(candidate.source)}`);
    lines.push(`- 作者：${discoveryAuthorsPreview(candidate.authors || [])}`);
    lines.push(`- 年份：${candidate.year || ""}`);
    lines.push(`- DOI：${candidate.doi || ""}`);
    lines.push(`- arXiv：${candidate.arxiv_id || ""}`);
    lines.push(`- 分类/venue：${candidate.categories?.join(", ") || candidate.venue || ""}`);
    lines.push(`- arXiv comment：${candidate.comment || ""}`);
    lines.push(`- PDF：${candidate.pdfUrl || ""}`);
    lines.push(`- PDF 状态：${discoveryPdfCheckLabel(candidate.pdfCheck, Boolean(candidate.pdfUrl))}`);
    if (poolItem.status) {
      lines.push(`- 候选状态：${discoveryCandidateStatusLabel(poolItem.status)}`);
    }
    if (poolItem.note) {
      lines.push(`- 备注：${poolItem.note}`);
    }
    if (candidate.url) {
      lines.push(`- 来源链接：${candidate.url}`);
    }
    if (candidate.abstract) {
      lines.push("");
      lines.push(truncateExportText(candidate.abstract, 900));
    }
    lines.push("");
  });
  return lines.join("\n");
}

export function discoveryCandidatesToCsv(candidates: DiscoveryCandidate[]) {
  const header = ["title", "authors", "year", "source", "doi", "arxiv_id", "venue", "categories", "comment", "pdf_url", "pdf_status", "status", "note", "url", "abstract"];
  const rows = candidates.map((candidate) => {
    const poolItem = candidate as Partial<DiscoveryCandidatePoolItem>;
    return [
      candidate.title,
      (candidate.authors || []).map((author) => author.name).filter(Boolean).join("; "),
      candidate.year || "",
      candidate.source,
      candidate.doi || "",
      candidate.arxiv_id || "",
      candidate.venue || "",
      candidate.categories?.join("; ") || "",
      candidate.comment || "",
      candidate.pdfUrl || "",
      discoveryPdfCheckLabel(candidate.pdfCheck, Boolean(candidate.pdfUrl)),
      poolItem.status || "",
      poolItem.note || "",
      candidate.url || "",
      candidate.abstract || ""
    ];
  });
  return [header, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n");
}

export function csvCell(value: unknown) {
  const text = String(value ?? "");
  return `"${text.replace(/"/g, '""')}"`;
}

export function truncateExportText(value: string, maxLength: number) {
  const text = value.replace(/\s+/g, " ").trim();
  return text.length > maxLength ? `${text.slice(0, maxLength)}...` : text;
}

export function downloadTextFile(filename: string, content: string, type: string) {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function autoKnowledgeLabel(value: { enabled?: boolean; sections?: number; chunks?: number } | null | undefined) {
  if (!value) {
    return "";
  }
  if (value.enabled === false) {
    return typeof value.sections === "number" ? `已解析章节 ${value.sections}` : "已完成正文解析";
  }
  const parts = [];
  if (typeof value.sections === "number") {
    parts.push(`章节 ${value.sections}`);
  }
  if (typeof value.chunks === "number") {
    parts.push(`知识块 ${value.chunks}`);
  }
  return parts.length ? `已进入知识库（${parts.join("，")}）` : "已进入知识库";
}

export function discoveryBatchResultDetail(item: DiscoveryBatchImportItem) {
  if (item.status === "failed") {
    return item.error || "导入失败，未创建本地文献。";
  }
  const fields = item.appliedFields.length > 0 ? `写入字段：${item.appliedFields.map(metadataFieldLabel).join("、")}` : "没有可安全写入的新字段。";
  const knowledgeText = item.knowledge
    ? `；${autoKnowledgeLabel(item.knowledge)}`
    : item.knowledgeQueued
      ? "；知识库材料已转入后台构建"
      : item.downloadedFile
        ? "；未自动构建知识库材料"
        : "";
  if (item.downloadedFile) {
    return `${fields}；${discoveryDownloadedFileLabel(item.downloadedFile)}${knowledgeText}`;
  }
  return `${fields}${knowledgeText}`;
}

export function metadataFieldLabel(value: string) {
  const labels: Record<string, string> = {
    title: "标题",
    authors: "作者",
    year: "年份",
    doi: "DOI",
    arxiv_id: "arXiv",
    venue: "期刊/会议",
    abstract: "摘要"
  };
  return labels[value] ?? value;
}

export function metadataSourceLabel(value: string) {
  const labels: Record<string, string> = {
    crossref: "Crossref",
    arxiv: "arXiv",
    auto: "自动"
  };
  return labels[value] ?? value;
}

export function metadataMatchedByLabel(value: string) {
  const labels: Record<string, string> = {
    doi: "DOI 匹配",
    arxiv_id: "arXiv 匹配",
    title: "标题匹配"
  };
  return labels[value] ?? (value || "候选匹配");
}

export function batchMetadataStatusLabel(value: string) {
  const labels: Record<string, string> = {
    updated: "已更新",
    skipped: "已跳过",
    failed: "失败"
  };
  return labels[value] ?? value;
}

export function batchMetadataStatusClass(value: string) {
  if (value === "updated") return "ok";
  if (value === "failed") return "error";
  return "muted";
}

export function metadataValuePreview(value: unknown) {
  if (Array.isArray(value)) {
    const names = value
      .map((item) => (typeof item === "object" && item && "name" in item ? String((item as { name?: unknown }).name ?? "") : String(item)))
      .filter(Boolean);
    return names.slice(0, 6).join("；") || "-";
  }
  return String(value ?? "-");
}

export function reportVersionReasonLabel(reason: string) {
  const labels: Record<string, string> = {
    manual_save: "手动保存前",
    ai_generate: "重新生成前",
    restore: "恢复旧版前"
  };
  return labels[reason] ?? reason;
}

export function reportProviderLabel(provider?: string, model?: string) {
  if (!provider) {
    return "未知来源";
  }
  if (provider === "manual") {
    return "手动编辑";
  }
  return model ? `${provider} / ${model}` : provider;
}

export function getReportReadiness(paper: Paper, kind: "pre_read" | "reading_report") {
  const files = paper.files ?? [];
  const annotations = paper.annotations ?? [];
  const hasTitle = Boolean((paper.title || "").trim());
  const hasAuthors = paper.authors.some((author) => (author.name || "").trim());
  const hasIdentifier = Boolean((paper.doi || paper.arxiv_id || "").trim());
  const hasAbstract = Boolean((paper.abstract || "").trim());
  const parsedFiles = files.filter((file) => file.parse_status === "parsed" || (file.parsed_text || "").trim().length > 200);
  const pendingFiles = files.filter((file) => file.parse_status === "pending");
  const remoteFiles = files.filter((file) => isMendeleyRemoteFile(file));
  const missingFiles = files.filter((file) => file.parse_status === "missing");
  const metadataScore = [hasTitle, hasAuthors, Boolean(paper.year), hasIdentifier].filter(Boolean).length;
  const hasEvidence = hasAbstract || parsedFiles.length > 0;

  const items = [
    {
      key: "metadata",
      label: "基础信息",
      value: metadataScore >= 3 ? "较完整" : metadataScore >= 2 ? "可用" : "偏少",
      status: metadataScore >= 3 ? "ok" : metadataScore >= 2 ? "warning" : "error",
      detail: `${hasAuthors ? "有作者" : "缺作者"} · ${paper.year ? "有年份" : "缺年份"} · ${hasIdentifier ? "有 DOI/arXiv" : "缺标识"}`
    },
    {
      key: "abstract",
      label: "摘要",
      value: hasAbstract ? "可用" : "缺失",
      status: hasAbstract ? "ok" : "warning",
      detail: hasAbstract ? `${Math.min((paper.abstract || "").length, 9999)} 字符` : "可先用 DOI/arXiv 补全元数据"
    },
    {
      key: "pdf",
      label: "PDF 正文",
      value: parsedFiles.length > 0 ? `${parsedFiles.length} 个已解析` : remoteFiles.length > 0 ? "云端未下载" : files.length > 0 ? "未解析" : "无 PDF",
      status: parsedFiles.length > 0 ? "ok" : files.length > 0 ? "warning" : "error",
      detail: files.length > 0 ? `${files.length} 个文件 · ${remoteFiles.length} 个云端未下载 · ${pendingFiles.length} 个待解析 · ${missingFiles.length} 个丢失` : "可先关联 PDF"
    },
    {
      key: "annotations",
      label: "批注证据",
      value: annotations.length > 0 ? `${annotations.length} 条` : "暂无",
      status: annotations.length > 0 ? "ok" : kind === "reading_report" ? "warning" : "muted",
      detail: annotations.length > 0 ? "可纳入阅读报告证据" : kind === "reading_report" ? "建议精读时补充批注" : "预读阶段可暂时没有批注"
    }
  ] satisfies Array<{ key: string; label: string; value: string; status: ReadinessStatus; detail: string }>;

  if (kind === "pre_read") {
    if (!hasTitle || !hasEvidence) {
      return {
        status: "error" as ReadinessStatus,
        title: "预读材料不足",
        detail: "建议先补全标题、摘要或解析 PDF，否则 AI 只能输出很粗略的预读卡片。",
        items
      };
    }
    return {
      status: hasAbstract && parsedFiles.length > 0 ? ("ok" as ReadinessStatus) : ("warning" as ReadinessStatus),
      title: hasAbstract && parsedFiles.length > 0 ? "预读材料充足" : "预读材料基本可用",
      detail: hasAbstract && parsedFiles.length > 0 ? "摘要和正文摘录都可用于生成预读卡片。" : "可以生成预读卡片，但建议后续补充摘要或 PDF 正文。",
      items
    };
  }

  if (parsedFiles.length === 0) {
    return {
      status: "error" as ReadinessStatus,
      title: "阅读报告证据不足",
      detail: "完整阅读报告更依赖 PDF 正文和批注。当前缺少已解析正文，建议先解析或关联 PDF。",
      items
    };
  }
  return {
    status: annotations.length > 0 ? ("ok" as ReadinessStatus) : ("warning" as ReadinessStatus),
    title: annotations.length > 0 ? "阅读报告材料充足" : "正文可用，批注偏少",
    detail: annotations.length > 0 ? "正文和批注都可作为报告证据。" : "可以生成报告，但缺少你的精读批注，报告会更偏向论文摘要式整理。",
    items
  };
}

export function formatDateTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(date);
}

export function reportPreview(content: string) {
  const compact = content.replace(/\s+/g, " ").trim();
  return compact.length > 96 ? `${compact.slice(0, 96)}...` : compact || "空内容";
}

export function countTextMatches(text: string, query: string) {
  const needle = query.trim();
  if (!needle) {
    return 0;
  }
  const pattern = new RegExp(escapeRegExp(needle), "gi");
  return text.match(pattern)?.length ?? 0;
}

export function getReportQuality(content: string, kind: "pre_read" | "reading_report", paper: Paper): ReportQuality {
  const text = content.trim();
  const headings = Array.from(text.matchAll(/^#{1,6}\s+(.+)$/gm)).map((match) => match[1].trim());
  const required = kind === "pre_read" ? ["摘要", "核心问题", "方法", "结论"] : ["研究问题", "方法", "实验", "结论", "批注"];
  const headingChecks: ReportQualityCheck[] = required.map((heading) => {
    const hit = headings.some((item) => item.includes(heading));
    return {
      key: `heading:${heading}`,
      label: heading,
      status: hit ? "ok" : "warning",
      detail: hit ? "已包含相关标题" : "建议补充为独立小节"
    };
  });
  const lengthCheck: ReportQualityCheck = {
    key: "length",
    label: "内容长度",
    status: text.length >= (kind === "pre_read" ? 500 : 1000) ? "ok" : text.length >= 200 ? "warning" : "error",
    detail: text.length ? `${text.length} 字符` : "还没有报告内容"
  };
  const annotationCount = paper.annotations?.length ?? 0;
  const annotationCheck: ReportQualityCheck = {
    key: "annotations",
    label: "批注证据",
    status: kind === "pre_read" || annotationCount === 0 ? "warning" : /批注|证据|摘录|annotation/i.test(text) ? "ok" : "warning",
    detail: annotationCount > 0 ? `${annotationCount} 条批注，可纳入报告证据` : "当前论文没有批注"
  };
  const checks = [...headingChecks, lengthCheck, annotationCheck];
  const score = Math.round((checks.filter((check) => check.status === "ok").length / checks.length) * 100);
  const status: ReadinessStatus = score >= 75 ? "ok" : score >= 45 ? "warning" : "error";
  return {
    status,
    title: status === "ok" ? "报告结构基本完整" : status === "warning" ? "报告还可以继续补强" : "报告结构不足",
    detail: "结构检查只做本地启发式判断，用于写作前自检，不会改写正文。",
    score,
    headingCount: headings.length,
    requiredHeadingHits: headingChecks.filter((check) => check.status === "ok").length,
    requiredHeadingTotal: headingChecks.length,
    checks
  };
}

export function reportLocalDraftKey(paperId: number, kind: string) {
  return `paper-agent.reportDraft.${paperId}.${kind}`;
}

export function readReportLocalDraft(paperId: number, kind: string): ReportLocalDraft | null {
  try {
    const raw = window.localStorage.getItem(reportLocalDraftKey(paperId, kind));
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!isRecord(parsed) || typeof parsed.content !== "string" || typeof parsed.savedAt !== "string") {
      return null;
    }
    return { content: parsed.content, savedAt: parsed.savedAt };
  } catch {
    return null;
  }
}

export function writeReportLocalDraft(paperId: number, kind: string, draft: ReportLocalDraft) {
  try {
    window.localStorage.setItem(reportLocalDraftKey(paperId, kind), JSON.stringify(draft));
  } catch {
    // Local draft backup is best-effort.
  }
}

export function clearReportLocalDraft(paperId: number, kind: string) {
  try {
    window.localStorage.removeItem(reportLocalDraftKey(paperId, kind));
  } catch {
    // Local draft backup is best-effort.
  }
}

export function safeExportName(value: string) {
  return (value || "paper").replace(/[\\/:*?"<>|]+/g, "-").replace(/\s+/g, "-").slice(0, 80) || "paper";
}

export function settingsSnapshot(settings: Settings, zoteroPath: string, mendeleyPath: string, reportTemplates: ReportTemplateSettings | null) {
  return JSON.stringify({
    settings: {
      provider: settings.provider ?? "",
      llmPreset: settings.llmPreset ?? "",
      baseUrl: settings.baseUrl ?? "",
      apiKey: settings.apiKey ?? "",
      apiMode: settings.apiMode ?? "",
      apiPath: settings.apiPath ?? "",
      authHeaderName: settings.authHeaderName ?? "",
      authHeaderPrefix: settings.authHeaderPrefix ?? "",
      extraHeaders: settings.extraHeaders ?? "",
      extraBody: settings.extraBody ?? "",
      model: settings.model ?? "",
      ollamaUrl: settings.ollamaUrl ?? "",
      ollamaModel: settings.ollamaModel ?? "",
      defaultLanguage: settings.defaultLanguage ?? "",
      zoteroPath,
      mendeleyPath,
      mendeleyClientId: settings.mendeleyClientId ?? "",
      mendeleyClientSecret: settings.mendeleyClientSecret ?? "",
      mendeleyRedirectUri: settings.mendeleyRedirectUri ?? "",
      uiFontFamily: settings.uiFontFamily ?? "system",
      uiFontScale: settings.uiFontScale ?? "normal",
      uiDensity: settings.uiDensity ?? "cozy",
      uiTheme: settings.uiTheme ?? "jade",
      embeddingProvider: settings.embeddingProvider ?? "openai_compatible",
      embeddingBaseUrl: settings.embeddingBaseUrl ?? "",
      embeddingApiKey: settings.embeddingApiKey ?? "",
      embeddingModel: settings.embeddingModel ?? "",
      embeddingDimension: settings.embeddingDimension ?? 1536,
      embeddingPath: settings.embeddingPath ?? "",
      embeddingBatchSize: settings.embeddingBatchSize ?? 32,
      embeddingQueryInstruction: settings.embeddingQueryInstruction ?? "",
      embeddingAutoIndex: settings.embeddingAutoIndex ?? "local_only",
      rerankerEnabled: Boolean(settings.rerankerEnabled),
      rerankerBaseUrl: settings.rerankerBaseUrl ?? "",
      rerankerApiKey: settings.rerankerApiKey ?? "",
      rerankerModel: settings.rerankerModel ?? "",
      rerankerPath: settings.rerankerPath ?? "/rerank",
      rerankerTopN: settings.rerankerTopN ?? 8,
      workspaceMode: settings.workspaceMode ?? "knowledge"
    },
    reportTemplates: reportTemplates
      ? {
          preReadSystem: reportTemplates.preReadSystem ?? "",
          preReadTemplate: reportTemplates.preReadTemplate ?? "",
          readingReportSystem: reportTemplates.readingReportSystem ?? "",
          readingReportTemplate: reportTemplates.readingReportTemplate ?? ""
        }
      : null
  });
}
