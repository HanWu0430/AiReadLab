import type { KnowledgeQuestionAnswer, PaperQuestionAnswer } from "./types";

// PDF 阅读器
export type PdfViewMode = "auto" | "fit-page" | "fit-width" | "custom";
export type PdfPageLayout = "single" | "continuous";
export type PdfSpreadMode = "none" | "odd" | "even";
export type PdfReaderTheme = "light" | "warm" | "dark";
export type PdfInteractionTool = "pointer" | "pan" | "snapshot";

export type PdfSearchMatch = {
  pageNumber: number;
  index: number;
  snippet: string;
  hitIndex?: number;
};

export type PdfBookmark = {
  id: string;
  page: number;
  label: string;
  createdAt: string;
};

export type PdfReaderState = {
  fileId?: number | null;
  page?: number;
  filePages?: Record<string, number>;
  scale?: number;
  viewMode?: PdfViewMode;
  pageLayout?: PdfPageLayout;
  spreadMode?: PdfSpreadMode;
  readerTheme?: PdfReaderTheme;
  rotation?: number;
  bookmarks?: Record<string, PdfBookmark[]>;
};

export type PdfOutlineItem = {
  id: string;
  title: string;
  pageNumber: number | null;
  depth: number;
};

export type RawPdfOutlineNode = {
  title?: string;
  dest?: string | unknown[] | null;
  items?: RawPdfOutlineNode[];
};

export type LocalHighlightRect = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export type LocalAnnotationPosition = {
  schema: "pdf-text-selection-v1";
  pageNumber: number;
  pageWidth: number;
  pageHeight: number;
  rects: LocalHighlightRect[];
  fileHash?: string | null;
};

export type DOMRectLike = {
  left: number;
  top: number;
  width: number;
  height: number;
};

// 批注编辑
export type AnnotationDraft = {
  text: string;
  translation: string;
  note: string;
  pageNumber: string;
  color: string;
};

export type MetadataDraft = {
  title: string;
  authorsText: string;
  year: string;
  doi: string;
  arxivId: string;
  venue: string;
  abstract: string;
  readStatus: string;
  tagsText: string;
  collectionsText: string;
};

// 工作区与导航
export type WorkspaceTab =
  | { kind: "library"; id: "library"; title: string }
  | { kind: "discovery"; id: "discovery"; title: string }
  | { kind: "paper"; id: string; paperId: number; title: string };

export type WorkspaceSessionState = {
  activeTabId?: string;
  tabs?: Array<{ paperId: number; title: string }>;
};

export type ReaderNavigationRequest = {
  id: number;
  paperId: number;
  type: "metadata" | "text" | "section" | "annotation" | "report";
  query?: string;
  fileId?: number | null;
  pageNumber?: number | null;
  sectionId?: number;
  annotationId?: number;
  reportKind?: string;
  title?: string;
};

// 问答历史与进度
export type QaHistoryEntry = {
  id: string;
  paperId: number;
  createdAt: string;
  question: string;
  useSemanticEvidence: boolean;
  answer: PaperQuestionAnswer;
};

export type KnowledgeQaHistoryEntry = {
  id: string;
  createdAt: string;
  question: string;
  sourceType: string;
  answer: KnowledgeQuestionAnswer;
};

export type KnowledgeQaProgress = {
  question: string;
  sourceType: string;
  stage: number;
  startedAt: number;
  completed?: boolean;
  error?: boolean;
  evidenceCount?: number;
  warning?: string | null;
};

// 新手引导
export type OnboardingMode = "intro" | "brief" | "detailed" | null;
export type OnboardingRunMode = "brief" | "detailed";
export type OnboardingTabRequirement = "library" | "discovery" | "paper";
export type OnboardingPlacement = "top" | "right" | "bottom" | "left" | "center";

export type OnboardingStep = {
  id: string;
  title: string;
  body: string;
  targetId?: string;
  placement?: OnboardingPlacement;
  requiresTab?: OnboardingTabRequirement;
  requiresSettings?: boolean;
  requiresAgent?: boolean;
  preview?: "import" | "selection" | "compare" | "ask" | "report";
};

export type OnboardingStatus = {
  state: "completed" | "skipped";
  mode?: OnboardingRunMode;
  completedAt?: string;
  skippedAt?: string;
  version: 1;
};

export type OnboardingReaderPending = {
  mode: OnboardingRunMode;
  stepId: string;
  createdAt: string;
};

// 设置
export type SettingsSectionId = "basic" | "ai" | "templates";

// 知识库引导
export type KnowledgeGuidanceAction = "rebuildChunks" | "rebuildEmbeddings" | "refresh" | "search" | "ask";

// 报告就绪度与质量
export type ReadinessStatus = "ok" | "warning" | "error" | "muted";

export type ReportLocalDraft = {
  content: string;
  savedAt: string;
};

export type ReportQualityCheck = {
  key: string;
  label: string;
  status: ReadinessStatus;
  detail: string;
};

export type ReportQuality = {
  status: ReadinessStatus;
  title: string;
  detail: string;
  score: number;
  headingCount: number;
  requiredHeadingHits: number;
  requiredHeadingTotal: number;
  checks: ReportQualityCheck[];
};

// Markdown 渲染
export type MarkdownTableAlignment = "left" | "center" | "right" | null;

export type MarkdownBlock =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph"; text: string }
  | { type: "list" | "ordered-list" | "quote"; items: string[] }
  | { type: "code"; text: string }
  | { type: "math"; text: string }
  | { type: "table"; headers: string[]; alignments: MarkdownTableAlignment[]; rows: string[][] }
  | { type: "hr" };
