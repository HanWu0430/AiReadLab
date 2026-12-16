import { useEffect, useId, useMemo, useState, type ReactNode } from "react";
import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  CloudDownload,
  Database,
  Download,
  FileCheck2,
  FilePlus2,
  FileText,
  FileWarning,
  Folder,
  FolderOpen,
  Highlighter,
  Layers,
  Link2,
  List,
  PanelLeft,
  PanelRight,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Table2,
  Tag,
  Trash2,
  X
} from "lucide-react";
import { api } from "../api";
import { READ_STATUS_OPTIONS } from "../constants";
import type {
  BatchMetadataEnrichmentResult,
  LibraryHealth,
  Paper,
  PaperFacets,
  PaperUpdate
} from "../types";
import {
  authorsSummary,
  batchMetadataStatusClass,
  batchMetadataStatusLabel,
  fileFilterLabel,
  isEditableKeyboardTarget,
  metadataFieldLabel,
  metadataMatchedByLabel,
  metadataSourceLabel,
  namesFromText,
  readStatusLabel,
  sourceLabel
} from "../lib/utils";
import {
  filterFacetOptions,
  mergedStatusFacets,
  paperFileBadgeInfo,
  sortLibraryPapers,
  toggleStringItem,
  type LibraryFileFilter,
  type LibrarySortKey,
  type LibraryViewMode
} from "../lib/libraryWorkspace";

export type LibraryFilterPatch = {
  source?: string;
  readStatus?: string;
  tag?: string;
  collection?: string;
  year?: string;
  hasFile?: LibraryFileFilter;
};

type Props = {
  papers: Paper[];
  facets: PaperFacets | null;
  libraryHealth: LibraryHealth | null;
  busy: boolean;
  query: string;
  sourceFilter: string;
  statusFilter: string;
  tagFilter: string;
  collectionFilter: string;
  yearFilter: string;
  fileFilter: LibraryFileFilter;
  activePaperId: number | null;
  addLiteratureMenuOpen: boolean;
  batchMetadataResult: BatchMetadataEnrichmentResult | null;
  onQueryChange: (value: string) => void;
  onSubmitQuery: (nextQuery?: string) => void;
  onFilterChange: (patch: LibraryFilterPatch) => void;
  onClearFilters: () => void;
  onToggleAddLiteratureMenu: (open?: boolean) => void;
  onUploadPdfClick: () => void;
  onOpenLinkImport: () => void;
  onUploadMetadataClick: () => void;
  onSyncZotero: () => void;
  onImportMendeleyLocal: () => void;
  onSyncMendeleyCloud: () => void;
  onOpenPaper: (paper: Paper) => void;
  onDeletePaper: (paper: Paper) => void;
  onDownloadRemotePdf: (paper: Paper) => void;
  onUpdatePaper: (paperId: number, payload: PaperUpdate) => Promise<void>;
  onBatchUpdatePapers: (payload: {
    paperIds: number[];
    readStatus?: string;
    addTags?: string[];
    addCollections?: string[];
  }) => Promise<void>;
  onEnrichSinglePaper: (paperId: number) => Promise<void>;
  onEnrichBatch: (paperIds?: number[]) => void;
  onDismissBatchMetadataResult: () => void;
  setMessage: (msg: string) => void;
};

type CategorySectionProps = {
  title: string;
  count?: number;
  expanded: boolean;
  onToggle: () => void;
  tourId?: string;
  children: ReactNode;
};

function CategorySection({ title, count, expanded, onToggle, tourId, children }: CategorySectionProps) {
  return (
    <section className="lz-tree-section" data-tour-id={tourId}>
      <button
        type="button"
        className="lz-tree-section-head"
        aria-expanded={expanded}
        onClick={onToggle}
      >
        <span className="lz-tree-section-chevron">
          {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        </span>
        <span className="lz-tree-section-title">{title}</span>
        {typeof count === "number" && (
          <span className="lz-tree-section-count tabular-nums">{count}</span>
        )}
      </button>
      {expanded && <div className="lz-tree-section-body">{children}</div>}
    </section>
  );
}

type InspectorDraft = {
  title: string;
  authorsText: string;
  year: string;
  venue: string;
  doi: string;
  arxivId: string;
  readStatus: string;
  collectionsText: string;
  tagsText: string;
  abstract: string;
};

function draftFromPaper(paper: Paper): InspectorDraft {
  return {
    title: paper.title ?? "",
    authorsText: (paper.authors ?? []).map((author) => author.name).filter(Boolean).join("\n"),
    year: paper.year ?? "",
    venue: paper.venue ?? "",
    doi: paper.doi ?? "",
    arxivId: paper.arxiv_id ?? "",
    readStatus: paper.read_status ?? "unread",
    collectionsText: (paper.collections ?? []).join("\n"),
    tagsText: (paper.tags ?? []).join("\n"),
    abstract: paper.abstract ?? ""
  };
}

function readStoredViewMode(): LibraryViewMode {
  try {
    return localStorage.getItem("paper-agent.libraryViewMode") === "list" ? "list" : "table";
  } catch {
    return "table";
  }
}

export function LibraryWorkspace({
  papers,
  facets,
  libraryHealth,
  busy,
  query,
  sourceFilter,
  statusFilter,
  tagFilter,
  collectionFilter,
  yearFilter,
  fileFilter,
  activePaperId,
  addLiteratureMenuOpen,
  batchMetadataResult,
  onQueryChange,
  onSubmitQuery,
  onFilterChange,
  onClearFilters,
  onToggleAddLiteratureMenu,
  onUploadPdfClick,
  onOpenLinkImport,
  onUploadMetadataClick,
  onSyncZotero,
  onImportMendeleyLocal,
  onSyncMendeleyCloud,
  onOpenPaper,
  onDeletePaper,
  onDownloadRemotePdf,
  onUpdatePaper,
  onBatchUpdatePapers,
  onEnrichSinglePaper,
  onEnrichBatch,
  onDismissBatchMetadataResult,
  setMessage
}: Props) {
  const collectionListId = useId();
  const tagListId = useId();

  const [treeOpen, setTreeOpen] = useState(true);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [inspectorTab, setInspectorTab] = useState<"info" | "edit">("info");
  const [viewMode, setViewMode] = useState<LibraryViewMode>(readStoredViewMode);
  const [sortBy, setSortBy] = useState<LibrarySortKey>("updated-desc");

  const [expandedSections, setExpandedSections] = useState({
    collections: true,
    status: true,
    health: true,
    sources: false,
    years: false,
    tags: true
  });
  const [tagSearch, setTagSearch] = useState("");

  const [previewPaperId, setPreviewPaperId] = useState<number | null>(null);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [batchCollectionInput, setBatchCollectionInput] = useState("");
  const [batchTagInput, setBatchTagInput] = useState("");
  const [inspectorCollectionInput, setInspectorCollectionInput] = useState("");
  const [inspectorTagInput, setInspectorTagInput] = useState("");
  const [savingMeta, setSavingMeta] = useState(false);

  const sortedPapers = useMemo(() => sortLibraryPapers(papers, sortBy), [papers, sortBy]);
  const visiblePaperIds = useMemo(() => new Set(sortedPapers.map((paper) => paper.id)), [sortedPapers]);

  const previewPaper = useMemo(() => {
    if (sortedPapers.length === 0) {
      return null;
    }
    if (previewPaperId && visiblePaperIds.has(previewPaperId)) {
      return sortedPapers.find((paper) => paper.id === previewPaperId) ?? sortedPapers[0];
    }
    if (activePaperId && visiblePaperIds.has(activePaperId)) {
      return sortedPapers.find((paper) => paper.id === activePaperId) ?? sortedPapers[0];
    }
    return sortedPapers[0];
  }, [sortedPapers, visiblePaperIds, previewPaperId, activePaperId]);
  const effectivePreviewId = previewPaper?.id ?? null;

  // Drop checked IDs that are no longer in the visible list
  useEffect(() => {
    setSelectedIds((prev) => {
      const next = prev.filter((id) => visiblePaperIds.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [visiblePaperIds]);

  useEffect(() => {
    try {
      localStorage.setItem("paper-agent.libraryViewMode", viewMode);
    } catch {
      // Ignore storage errors in sandboxed frames
    }
  }, [viewMode]);

  const [metaDraft, setMetaDraft] = useState<InspectorDraft | null>(null);
  useEffect(() => {
    setMetaDraft(previewPaper ? draftFromPaper(previewPaper) : null);
    setInspectorCollectionInput("");
    setInspectorTagInput("");
  }, [previewPaper?.id, previewPaper?.title, previewPaper?.year, previewPaper?.venue, previewPaper?.doi, previewPaper?.arxiv_id, previewPaper?.read_status, previewPaper?.abstract, previewPaper?.collections?.join("\n"), previewPaper?.tags?.join("\n")]);

  const statusFacets = useMemo(() => mergedStatusFacets(facets), [facets]);
  const visibleTags = useMemo(() => filterFacetOptions(facets?.tags, tagSearch), [facets?.tags, tagSearch]);
  const collections = facets?.collections ?? [];
  const sources = facets?.sources ?? [];
  const years = facets?.years ?? [];
  const libraryCounts = libraryHealth?.counts;

  const activeFilterChips = useMemo(() => {
    const chips: Array<{ key: string; label: string; clear: () => void }> = [];
    if (query.trim()) {
      chips.push({
        key: "query",
        label: `搜索：${query.trim()}`,
        clear: () => {
          onQueryChange("");
          onSubmitQuery("");
        }
      });
    }
    if (collectionFilter) {
      chips.push({
        key: "collection",
        label: `集合：${collectionFilter}`,
        clear: () => onFilterChange({ collection: "" })
      });
    }
    if (statusFilter) {
      chips.push({
        key: "status",
        label: `状态：${readStatusLabel(statusFilter)}`,
        clear: () => onFilterChange({ readStatus: "" })
      });
    }
    if (fileFilter !== "all") {
      chips.push({
        key: "file",
        label: `附件：${fileFilterLabel(fileFilter)}`,
        clear: () => onFilterChange({ hasFile: "all" })
      });
    }
    if (sourceFilter) {
      chips.push({
        key: "source",
        label: `来源：${sourceLabel(sourceFilter)}`,
        clear: () => onFilterChange({ source: "" })
      });
    }
    if (yearFilter) {
      chips.push({
        key: "year",
        label: `年份：${yearFilter}`,
        clear: () => onFilterChange({ year: "" })
      });
    }
    if (tagFilter) {
      chips.push({
        key: "tag",
        label: `标签：${tagFilter}`,
        clear: () => onFilterChange({ tag: "" })
      });
    }
    return chips;
  }, [query, collectionFilter, statusFilter, fileFilter, sourceFilter, yearFilter, tagFilter, onQueryChange, onSubmitQuery, onFilterChange]);

  const hasAnyFilter = activeFilterChips.length > 0;
  const allVisibleSelected = sortedPapers.length > 0 && selectedIds.length === sortedPapers.length;

  function toggleSection(key: keyof typeof expandedSections) {
    setExpandedSections((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function toggleSelectPaper(paperId: number) {
    setSelectedIds((prev) => (prev.includes(paperId) ? prev.filter((id) => id !== paperId) : [...prev, paperId]));
  }

  function toggleSelectAllVisible() {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(sortedPapers.map((paper) => paper.id));
    }
  }

  function handleRowKeyDown(event: React.KeyboardEvent<HTMLElement>, index: number, paper: Paper) {
    if (isEditableKeyboardTarget(event.target)) {
      return;
    }
    if (event.key === "ArrowDown" && index < sortedPapers.length - 1) {
      event.preventDefault();
      setPreviewPaperId(sortedPapers[index + 1].id);
      return;
    }
    if (event.key === "ArrowUp" && index > 0) {
      event.preventDefault();
      setPreviewPaperId(sortedPapers[index - 1].id);
      return;
    }
    if (event.key === "Enter") {
      const target = event.target as HTMLElement;
      if (target.closest("button, a, input, select")) {
        return;
      }
      event.preventDefault();
      onOpenPaper(paper);
    }
  }

  async function applyBatchTaxonomy(kind: "collections" | "tags") {
    const raw = kind === "collections" ? batchCollectionInput : batchTagInput;
    const clean = raw.trim();
    if (!clean || selectedIds.length === 0) {
      return;
    }
    if (kind === "collections") {
      await onBatchUpdatePapers({ paperIds: selectedIds, addCollections: [clean] });
      setBatchCollectionInput("");
    } else {
      await onBatchUpdatePapers({ paperIds: selectedIds, addTags: [clean] });
      setBatchTagInput("");
    }
  }

  async function assignPreviewTaxonomy(kind: "collections" | "tags") {
    if (!previewPaper) {
      return;
    }
    const raw = kind === "collections" ? inspectorCollectionInput : inspectorTagInput;
    const clean = raw.trim();
    if (!clean) {
      return;
    }
    const current = kind === "collections" ? previewPaper.collections : previewPaper.tags;
    const next = current.some((item) => item.toLocaleLowerCase() === clean.toLocaleLowerCase())
      ? current
      : [...current, clean];
    await onUpdatePaper(previewPaper.id, kind === "collections" ? { collections: next } : { tags: next });
    if (kind === "collections") {
      setInspectorCollectionInput("");
    } else {
      setInspectorTagInput("");
    }
  }

  async function saveInspectorMetadata(event: React.FormEvent) {
    event.preventDefault();
    if (!previewPaper || !metaDraft) {
      return;
    }
    setSavingMeta(true);
    try {
      const authorRoles = new Map((previewPaper.authors ?? []).map((author) => [author.name, author.role]));
      const nextAuthors = namesFromText(metaDraft.authorsText).map((name) => ({
        name,
        ...(authorRoles.get(name) ? { role: authorRoles.get(name) } : {})
      }));
      await onUpdatePaper(previewPaper.id, {
        title: metaDraft.title.trim() || previewPaper.title,
        authors: nextAuthors,
        year: metaDraft.year.trim(),
        venue: metaDraft.venue.trim(),
        doi: metaDraft.doi.trim(),
        arxivId: metaDraft.arxivId.trim(),
        readStatus: metaDraft.readStatus,
        collections: namesFromText(metaDraft.collectionsText),
        tags: namesFromText(metaDraft.tagsText),
        abstract: metaDraft.abstract.trim()
      });
      setMessage("文献信息与分类已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setSavingMeta(false);
    }
  }

  const previewFileBadge = previewPaper ? paperFileBadgeInfo(previewPaper) : null;
  const activeScopeTitle = collectionFilter
    ? collectionFilter
    : statusFilter
      ? readStatusLabel(statusFilter)
      : fileFilter !== "all"
        ? fileFilterLabel(fileFilter)
        : tagFilter
          ? `#${tagFilter}`
          : "全部文献";

  return (
    <section className="lz-shell" aria-label="文献库工作台">
      <datalist id={collectionListId}>
        {collections.map((item) => (
          <option key={item.value} value={item.value} />
        ))}
      </datalist>
      <datalist id={tagListId}>
        {(facets?.tags ?? []).map((item) => (
          <option key={item.value} value={item.value} />
        ))}
      </datalist>

      {/* Top Zotero-Style Unified Toolbar */}
      <header className="lz-toolbar">
        <div className="lz-toolbar-left" data-tour-id="library-hero">
          <button
            type="button"
            className={`lz-ghost-icon-btn ${treeOpen ? "active" : ""}`}
            aria-label="切换分类栏"
            aria-expanded={treeOpen}
            title={treeOpen ? "收起左侧分类目录" : "展开左侧分类目录"}
            onClick={() => setTreeOpen((value) => !value)}
          >
            <PanelLeft size={15} />
          </button>
          <div className="lz-title-block">
            <h1>文献库</h1>
            {hasAnyFilter && <span className="lz-scope-sep" aria-hidden="true">/</span>}
            {hasAnyFilter && <span className="lz-scope-crumb" title={activeScopeTitle}>{activeScopeTitle}</span>}
            <span className="library-count-badge tabular-nums" title="当前列表文献数">
              {sortedPapers.length}
            </span>
          </div>
        </div>

        <div className="lz-toolbar-center">
          <label className="lz-search-box">
            <Search size={14} aria-hidden="true" />
            <input
              value={query}
              onChange={(event) => onQueryChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  onSubmitQuery();
                }
              }}
              placeholder="搜索标题、作者、摘要"
            />
            {query && (
              <button
                type="button"
                className="lz-search-clear"
                aria-label="清空搜索"
                onClick={() => {
                  onQueryChange("");
                  onSubmitQuery("");
                }}
              >
                <X size={12} />
              </button>
            )}
          </label>
        </div>

        <div className="lz-toolbar-right">
          <div className="lz-segmented-track" role="group" aria-label="视图切换">
            <button
              type="button"
              className={viewMode === "table" ? "active" : ""}
              aria-pressed={viewMode === "table"}
              title="表格条目视图"
              onClick={() => setViewMode("table")}
            >
              <Table2 size={13} />
              <span>表格</span>
            </button>
            <button
              type="button"
              className={viewMode === "list" ? "active" : ""}
              aria-pressed={viewMode === "list"}
              title="卡片列表视图"
              onClick={() => setViewMode("list")}
            >
              <List size={13} />
              <span>列表</span>
            </button>
          </div>

          <select
            className="lz-sort-select"
            aria-label="排序方式"
            title="排序方式"
            value={sortBy}
            onChange={(event) => setSortBy(event.target.value as LibrarySortKey)}
          >
            <option value="updated-desc">最近更新</option>
            <option value="year-desc">年份新→旧</option>
            <option value="year-asc">年份旧→新</option>
            <option value="title-asc">标题 A-Z</option>
            <option value="annotations-desc">批注最多</option>
          </select>

          <div className="add-literature-dropdown-container" data-tour-id="library-add">
            <button
              className={`add-literature-btn ${addLiteratureMenuOpen ? "active" : ""}`}
              onClick={() => onToggleAddLiteratureMenu(!addLiteratureMenuOpen)}
              type="button"
            >
              <Plus size={14} />
              <span>添加文献</span>
              <ChevronDown size={13} />
            </button>
            {addLiteratureMenuOpen && (
              <div className="add-literature-menu">
                <button onClick={() => { onToggleAddLiteratureMenu(false); onUploadPdfClick(); }} type="button">
                  <FilePlus2 size={15} />
                  导入 PDF 文件
                </button>
                <button onClick={() => { onToggleAddLiteratureMenu(false); onOpenLinkImport(); }} type="button">
                  <Link2 size={15} />
                  导入链接/DOI/arXiv
                </button>
                <button onClick={() => { onToggleAddLiteratureMenu(false); onUploadMetadataClick(); }} type="button">
                  <Database size={15} />
                  导入 BibTeX/RIS 元数据
                </button>
                <div className="dropdown-divider" />
                <button onClick={() => { onToggleAddLiteratureMenu(false); onSyncZotero(); }} disabled={busy} type="button">
                  <RefreshCw size={15} />
                  同步 Zotero 库
                </button>
                <button onClick={() => { onToggleAddLiteratureMenu(false); onImportMendeleyLocal(); }} disabled={busy} type="button">
                  <Database size={15} />
                  导入 Mendeley 本地
                </button>
                <button onClick={() => { onToggleAddLiteratureMenu(false); onSyncMendeleyCloud(); }} disabled={busy} type="button">
                  <RefreshCw size={15} />
                  同步 Mendeley 云端
                </button>
              </div>
            )}
          </div>

          <button
            type="button"
            className={`lz-ghost-icon-btn ${inspectorOpen ? "active" : ""}`}
            aria-label="切换详情面板"
            aria-expanded={inspectorOpen}
            title={inspectorOpen ? "收起右侧详情面板" : "展开右侧详情面板"}
            onClick={() => setInspectorOpen((value) => !value)}
          >
            <PanelRight size={15} />
          </button>
        </div>
      </header>

      {/* Main Zotero 3-Pane Workspace */}
      <div className="lz-workspace">
        {/* Pane 1: Left Categorization Tree */}
        {treeOpen && (
          <aside className="lz-tree-pane" aria-label="文献分类目录" data-tour-id="library-filters">
            <div className="lz-tree-scroll">
              <div className="lz-tree-root-group">
                <button
                  type="button"
                  className={`lz-tree-item ${!hasAnyFilter ? "active" : ""}`}
                  onClick={onClearFilters}
                >
                  <BookOpen size={14} className="lz-tree-item-icon" />
                  <span className="lz-tree-item-label">我的文库（全部）</span>
                  <span className="lz-tree-item-count tabular-nums">{libraryCounts?.totalPapers ?? papers.length}</span>
                </button>
              </div>

              <CategorySection
                title="集合文件夹"
                count={collections.length}
                expanded={expandedSections.collections}
                onToggle={() => toggleSection("collections")}
              >
                {collections.length === 0 ? (
                  <p className="lz-tree-empty">暂无集合，可在右侧栏或批量归类中新增。</p>
                ) : (
                  collections.map((item) => {
                    const active = collectionFilter === item.value;
                    return (
                      <button
                        key={item.value}
                        type="button"
                        className={`lz-tree-item ${active ? "active" : ""}`}
                        aria-pressed={active}
                        onClick={() => onFilterChange({ collection: active ? "" : item.value })}
                      >
                        {active ? (
                          <FolderOpen size={14} className="lz-tree-item-icon" />
                        ) : (
                          <Folder size={14} className="lz-tree-item-icon" />
                        )}
                        <span className="lz-tree-item-label" title={item.value}>{item.value}</span>
                        <span className="lz-tree-item-count tabular-nums">{item.count}</span>
                      </button>
                    );
                  })
                )}
              </CategorySection>

              <CategorySection
                title="阅读进度"
                expanded={expandedSections.status}
                onToggle={() => toggleSection("status")}
              >
                {statusFacets.map((item) => {
                  const active = statusFilter === item.value;
                  return (
                    <button
                      key={item.value}
                      type="button"
                      className={`lz-tree-item ${active ? "active" : ""}`}
                      aria-pressed={active}
                      onClick={() => onFilterChange({ readStatus: active ? "" : item.value })}
                    >
                      <span className={`lz-status-dot status-${item.value}`} aria-hidden="true" />
                      <span className="lz-tree-item-label">{item.label}</span>
                      <span className="lz-tree-item-count tabular-nums">{item.count}</span>
                    </button>
                  );
                })}
              </CategorySection>

              <CategorySection
                title="附件状态"
                tourId="library-health"
                expanded={expandedSections.health}
                onToggle={() => toggleSection("health")}
              >
                <button
                  type="button"
                  className={`lz-tree-item ${fileFilter === "available" ? "active" : ""}`}
                  aria-pressed={fileFilter === "available"}
                  onClick={() => onFilterChange({ hasFile: fileFilter === "available" ? "all" : "available" })}
                >
                  <FileCheck2 size={14} className="lz-tree-item-icon" />
                  <span className="lz-tree-item-label">可阅读 PDF</span>
                  <span className="lz-tree-item-count tabular-nums">{libraryCounts?.papersWithAvailableFiles ?? 0}</span>
                </button>
                <button
                  type="button"
                  className={`lz-tree-item ${fileFilter === "remote" ? "active" : ""}`}
                  aria-pressed={fileFilter === "remote"}
                  onClick={() => onFilterChange({ hasFile: fileFilter === "remote" ? "all" : "remote" })}
                >
                  <CloudDownload size={14} className="lz-tree-item-icon" />
                  <span className="lz-tree-item-label">云端未下载</span>
                  <span className="lz-tree-item-count tabular-nums">{libraryCounts?.papersWithRemoteFiles ?? 0}</span>
                </button>
                <button
                  type="button"
                  className={`lz-tree-item ${fileFilter === "without" ? "active" : ""}`}
                  aria-pressed={fileFilter === "without"}
                  onClick={() => onFilterChange({ hasFile: fileFilter === "without" ? "all" : "without" })}
                >
                  <FileText size={14} className="lz-tree-item-icon" />
                  <span className="lz-tree-item-label">无 PDF 附件</span>
                  <span className="lz-tree-item-count tabular-nums">{libraryCounts?.papersWithoutFiles ?? 0}</span>
                </button>
                <button
                  type="button"
                  className={`lz-tree-item ${fileFilter === "missing" ? "active" : ""}${(libraryCounts?.papersWithMissingFiles ?? 0) > 0 ? " has-alert" : ""}`}
                  aria-pressed={fileFilter === "missing"}
                  onClick={() => onFilterChange({ hasFile: fileFilter === "missing" ? "all" : "missing" })}
                >
                  <FileWarning size={14} className="lz-tree-item-icon" />
                  <span className="lz-tree-item-label">文件丢失</span>
                  <span className="lz-tree-item-count tabular-nums">{libraryCounts?.papersWithMissingFiles ?? 0}</span>
                </button>
              </CategorySection>

              <CategorySection
                title="文献来源"
                count={sources.length}
                expanded={expandedSections.sources || Boolean(sourceFilter)}
                onToggle={() => toggleSection("sources")}
              >
                {sources.length === 0 ? (
                  <p className="lz-tree-empty">暂无来源分组</p>
                ) : (
                  sources.map((item) => {
                    const active = sourceFilter === item.value;
                    return (
                      <button
                        key={item.value}
                        type="button"
                        className={`lz-tree-item ${active ? "active" : ""}`}
                        aria-pressed={active}
                        onClick={() => onFilterChange({ source: active ? "" : item.value })}
                      >
                        <Layers size={14} className="lz-tree-item-icon" />
                        <span className="lz-tree-item-label">{sourceLabel(item.value)}</span>
                        <span className="lz-tree-item-count tabular-nums">{item.count}</span>
                      </button>
                    );
                  })
                )}
              </CategorySection>

              <CategorySection
                title="发表年份"
                count={years.length}
                expanded={expandedSections.years || Boolean(yearFilter)}
                onToggle={() => toggleSection("years")}
              >
                {years.length === 0 ? (
                  <p className="lz-tree-empty">暂无年份信息</p>
                ) : (
                  years.map((item) => {
                    const active = yearFilter === item.value;
                    return (
                      <button
                        key={item.value}
                        type="button"
                        className={`lz-tree-item ${active ? "active" : ""}`}
                        aria-pressed={active}
                        onClick={() => onFilterChange({ year: active ? "" : item.value })}
                      >
                        <span className="lz-tree-item-label tabular-nums">{item.value}</span>
                        <span className="lz-tree-item-count tabular-nums">{item.count}</span>
                      </button>
                    );
                  })
                )}
              </CategorySection>
            </div>

            {/* Bottom Zotero Tag Selector */}
            <div className="lz-tag-selector">
              <button
                type="button"
                className="lz-tree-section-head"
                aria-expanded={expandedSections.tags}
                onClick={() => toggleSection("tags")}
              >
                <span className="lz-tree-section-chevron">
                  {expandedSections.tags ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                </span>
                <Tag size={12} className="lz-tree-item-icon" />
                <span className="lz-tree-section-title">标签选择器</span>
                <span className="lz-tree-section-count tabular-nums">{facets?.tags.length ?? 0}</span>
              </button>
              {expandedSections.tags && (
                <div className="lz-tag-selector-body">
                  {(facets?.tags.length ?? 0) > 6 && (
                    <input
                      type="search"
                      className="lz-tag-filter-input"
                      value={tagSearch}
                      onChange={(event) => setTagSearch(event.target.value)}
                      placeholder="筛选标签..."
                      aria-label="筛选标签"
                    />
                  )}
                  {visibleTags.length === 0 ? (
                    <p className="lz-tree-empty">暂无匹配标签</p>
                  ) : (
                    <div className="lz-tag-cloud">
                      {visibleTags.map((tag) => {
                        const active = tagFilter === tag.value;
                        return (
                          <button
                            key={tag.value}
                            type="button"
                            className={`lz-tag-chip ${active ? "active" : ""}`}
                            aria-pressed={active}
                            onClick={() => onFilterChange({ tag: active ? "" : tag.value })}
                          >
                            <span>{tag.value}</span>
                            <small className="tabular-nums">{tag.count}</small>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          </aside>
        )}

        {/* Pane 2: Center Item List / Table */}
        <div className="lz-center-pane">
          {/* Context Filter & Export Strip */}
          <div className="lz-context-strip">
            <div className="lz-context-filters">
              {hasAnyFilter ? (
                <>
                  {activeFilterChips.map((chip) => (
                    <span key={chip.key} className="lz-active-chip">
                      <span>{chip.label}</span>
                      <button type="button" aria-label={`移除${chip.label}`} onClick={chip.clear}>
                        <X size={11} />
                      </button>
                    </span>
                  ))}
                  <button type="button" className="lz-clear-link" onClick={onClearFilters}>
                    清空筛选
                  </button>
                </>
              ) : (
                <span className="lz-context-summary tabular-nums">
                  共 {sortedPapers.length} 篇文献 · 单击查看详情，双击直接打开阅读
                </span>
              )}
            </div>

            <div className="lz-context-actions">
              <button
                type="button"
                className="lz-mini-ai-btn"
                onClick={() => onEnrichBatch()}
                disabled={busy || sortedPapers.length === 0}
                title="补全当前列表前 20 篇的空缺元数据"
              >
                <Sparkles size={12} />
                <span>批量补全</span>
              </button>
              <span className="lz-strip-divider" aria-hidden="true" />
              <a className="lz-export-link" href={api.bibtexUrl()} target="_blank" rel="noreferrer">
                <Download size={12} />
                <span>BibTeX</span>
              </a>
              <a className="lz-export-link" href={api.risUrl()} target="_blank" rel="noreferrer">
                RIS
              </a>
              <a className="lz-export-link" href={api.cslJsonUrl()} target="_blank" rel="noreferrer">
                CSL JSON
              </a>
            </div>
          </div>

          {/* Contextual Batch Operations Bar */}
          {selectedIds.length > 0 && (
            <div className="lz-batch-bar" role="region" aria-label="批量文献操作">
              <div className="lz-batch-left">
                <span className="lz-batch-badge tabular-nums">已选 {selectedIds.length} 篇</span>
                <button type="button" className="lz-clear-link" onClick={() => setSelectedIds([])}>
                  取消选择
                </button>
              </div>
              <div className="lz-batch-controls">
                <div className="lz-batch-group">
                  <input
                    type="text"
                    list={collectionListId}
                    value={batchCollectionInput}
                    onChange={(event) => setBatchCollectionInput(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        void applyBatchTaxonomy("collections");
                      }
                    }}
                    placeholder="添加到集合..."
                    aria-label="批量添加到集合"
                  />
                  <button
                    type="button"
                    className="lz-outline-sm-btn"
                    disabled={busy || !batchCollectionInput.trim()}
                    onClick={() => void applyBatchTaxonomy("collections")}
                  >
                    加入集合
                  </button>
                </div>

                <div className="lz-batch-group">
                  <input
                    type="text"
                    list={tagListId}
                    value={batchTagInput}
                    onChange={(event) => setBatchTagInput(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        void applyBatchTaxonomy("tags");
                      }
                    }}
                    placeholder="添加标签..."
                    aria-label="批量添加标签"
                  />
                  <button
                    type="button"
                    className="lz-outline-sm-btn"
                    disabled={busy || !batchTagInput.trim()}
                    onClick={() => void applyBatchTaxonomy("tags")}
                  >
                    打标签
                  </button>
                </div>

                <select
                  className="lz-batch-status-select"
                  aria-label="批量设置阅读状态"
                  value=""
                  disabled={busy}
                  onChange={(event) => {
                    const readStatus = event.target.value;
                    if (!readStatus) return;
                    void onBatchUpdatePapers({ paperIds: selectedIds, readStatus });
                  }}
                >
                  <option value="">批量改状态...</option>
                  {READ_STATUS_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      设为{option.label}
                    </option>
                  ))}
                </select>

                <button
                  type="button"
                  className="lz-outline-sm-btn"
                  disabled={busy}
                  onClick={() => onEnrichBatch(selectedIds)}
                >
                  补全选中
                </button>
              </div>
            </div>
          )}

          {/* Batch Metadata Enrichment Feedback Banner */}
          {batchMetadataResult && (
            <section className="lz-batch-result-card">
              <div className="lz-batch-result-head">
                <strong>批量补全结果</strong>
                <button type="button" className="lz-clear-link" onClick={onDismissBatchMetadataResult}>
                  <X size={13} />
                  <span>关闭</span>
                </button>
              </div>
              <div className="batch-result-metrics">
                <span><strong className="tabular-nums">{batchMetadataResult.total}</strong>总计</span>
                <span className="ok"><strong className="tabular-nums">{batchMetadataResult.updated}</strong>已更新</span>
                <span><strong className="tabular-nums">{batchMetadataResult.skipped}</strong>已跳过</span>
                <span className={batchMetadataResult.failed > 0 ? "danger" : ""}>
                  <strong className="tabular-nums">{batchMetadataResult.failed}</strong>失败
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

          {/* Main Results Sheet */}
          <section className="lz-results-sheet" data-tour-id="library-results" aria-label="文献列表">
            {sortedPapers.length === 0 ? (
              <div className="lz-empty-state">
                <FileText size={24} className="lz-empty-icon" />
                <h3>没有匹配的文献</h3>
                <p>调整左侧分类条件或搜索关键词，或点击右上角「添加文献」导入新论文。</p>
                {hasAnyFilter && (
                  <button type="button" className="lz-outline-sm-btn" onClick={onClearFilters}>
                    清空当前筛选
                  </button>
                )}
              </div>
            ) : viewMode === "table" ? (
              <div className="lz-table-wrap">
                <table className="lz-table">
                  <thead>
                    <tr>
                      <th className="lz-col-check">
                        <input
                          type="checkbox"
                          checked={allVisibleSelected}
                          onChange={toggleSelectAllVisible}
                          aria-label="全选当前列表"
                        />
                      </th>
                      <th className="lz-col-title">标题</th>
                      <th className="lz-col-authors">作者</th>
                      <th className="lz-col-year">年份</th>
                      <th className="lz-col-category">集合 / 来源</th>
                      <th className="lz-col-status">状态</th>
                      <th className="lz-col-files">附件与批注</th>
                      <th className="lz-col-actions">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedPapers.map((paper, index) => {
                      const info = paperFileBadgeInfo(paper);
                      const isPreviewed = effectivePreviewId === paper.id;
                      const isChecked = selectedIds.includes(paper.id);
                      const taxonomyLabel = paper.collections.slice(0, 2).join(" · ") || sourceLabel(paper.source);
                      return (
                        <tr
                          key={paper.id}
                          tabIndex={0}
                          aria-selected={isPreviewed}
                          className={`lz-table-row ${isPreviewed ? "selected" : ""} ${info.fileCount === 0 ? "no-file" : ""}`}
                          onClick={() => setPreviewPaperId(paper.id)}
                          onDoubleClick={() => onOpenPaper(paper)}
                          onKeyDown={(event) => handleRowKeyDown(event, index, paper)}
                        >
                          <td className="lz-col-check" onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() => toggleSelectPaper(paper.id)}
                              aria-label={`选择 ${paper.title || "未命名论文"}`}
                            />
                          </td>
                          <td className="lz-col-title">
                            <div className="lz-row-title-cell">
                              <FileText size={14} className={`lz-row-file-icon tone-${info.tone}`} aria-hidden="true" />
                              <div className="lz-row-title-stack">
                                <span className="lz-row-title">{paper.title || "未命名论文"}</span>
                                {(paper.venue || paper.tags.length > 0) && (
                                  <span className="lz-row-subtitle">
                                    {paper.venue ? paper.venue : ""}
                                    {paper.venue && paper.tags.length > 0 ? " · " : ""}
                                    {paper.tags.slice(0, 3).map((tag) => `#${tag}`).join(" ")}
                                  </span>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="lz-col-authors" title={authorsSummary(paper.authors)}>
                            {authorsSummary(paper.authors)}
                          </td>
                          <td className="lz-col-year tabular-nums">{paper.year || "—"}</td>
                          <td className="lz-col-category">
                            <span className="lz-category-pill" title={taxonomyLabel}>
                              {taxonomyLabel}
                            </span>
                          </td>
                          <td className="lz-col-status">
                            <span className={`lz-status-pill status-${paper.read_status}`}>
                              {readStatusLabel(paper.read_status)}
                            </span>
                          </td>
                          <td className="lz-col-files tabular-nums">
                            <div className="lz-file-metrics">
                              <span className={`lz-metric-chip tone-${info.tone}`}>{info.fileLabel}</span>
                              {info.annotationCount > 0 && (
                                <span className="lz-metric-note" title={`${info.annotationCount} 条批注`}>
                                  <Highlighter size={11} />
                                  {info.annotationCount}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="lz-col-actions" onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
                            <div className="lz-row-actions">
                              <button
                                type="button"
                                className="lz-row-open-btn"
                                title={`打开阅读：${paper.title || "未命名论文"}`}
                                aria-label={`打开阅读 ${paper.title || "未命名论文"}`}
                                onClick={() => onOpenPaper(paper)}
                              >
                                阅读
                              </button>
                              {info.showRemoteDownload && (
                                <button
                                  type="button"
                                  className="lz-row-icon-btn"
                                  disabled={busy}
                                  title="下载 Mendeley 云端 PDF"
                                  aria-label={`下载 PDF ${paper.title || "未命名论文"}`}
                                  onClick={() => onDownloadRemotePdf(paper)}
                                >
                                  <CloudDownload size={13} />
                                </button>
                              )}
                              <button
                                type="button"
                                className="lz-row-icon-btn danger"
                                title="删除文献"
                                aria-label={`删除 ${paper.title || "未命名论文"}`}
                                onClick={() => onDeletePaper(paper)}
                              >
                                <Trash2 size={13} />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="lz-list-wrap">
                {sortedPapers.map((paper, index) => {
                  const info = paperFileBadgeInfo(paper);
                  const isPreviewed = effectivePreviewId === paper.id;
                  const isChecked = selectedIds.includes(paper.id);
                  return (
                    <article
                      key={paper.id}
                      tabIndex={0}
                      aria-selected={isPreviewed}
                      className={`lz-list-row ${isPreviewed ? "selected" : ""} ${info.fileCount === 0 ? "no-file" : ""}`}
                      onClick={() => setPreviewPaperId(paper.id)}
                      onDoubleClick={() => onOpenPaper(paper)}
                      onKeyDown={(event) => handleRowKeyDown(event, index, paper)}
                    >
                      <div className="lz-list-check" onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={() => toggleSelectPaper(paper.id)}
                          aria-label={`选择 ${paper.title || "未命名论文"}`}
                        />
                      </div>
                      <div className="lz-list-main">
                        <div className="lz-list-title-row">
                          <span className="lz-list-title">{paper.title || "未命名论文"}</span>
                          <span className={`lz-status-pill status-${paper.read_status}`}>
                            {readStatusLabel(paper.read_status)}
                          </span>
                        </div>
                        <div className="lz-list-meta tabular-nums">
                          <span>{authorsSummary(paper.authors)}</span>
                          <span>·</span>
                          <span>{paper.year || "未知年份"}</span>
                          {paper.venue && (
                            <>
                              <span>·</span>
                              <span>{paper.venue}</span>
                            </>
                          )}
                        </div>
                        <div className="lz-list-footer">
                          <span className="lz-category-pill">{sourceLabel(paper.source)}</span>
                          {paper.collections.slice(0, 2).map((collection) => (
                            <span key={collection} className="lz-collection-pill">
                              <Folder size={10} />
                              {collection}
                            </span>
                          ))}
                          {paper.tags.slice(0, 3).map((tag) => (
                            <span key={tag} className="lz-tag-inline-pill">#{tag}</span>
                          ))}
                          <span className={`lz-metric-chip tone-${info.tone} tabular-nums`}>{info.fileLabel}</span>
                          <span className="lz-metric-note tabular-nums">
                            <Highlighter size={11} />
                            {info.annotationCount} 批注
                          </span>
                        </div>
                      </div>
                      <div className="lz-row-actions" onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}>
                        <button
                          type="button"
                          className="lz-row-open-btn"
                          aria-label={`打开阅读 ${paper.title || "未命名论文"}`}
                          onClick={() => onOpenPaper(paper)}
                        >
                          阅读
                        </button>
                        {info.showRemoteDownload && (
                          <button
                            type="button"
                            className="lz-row-icon-btn"
                            disabled={busy}
                            title="下载云端 PDF"
                            onClick={() => onDownloadRemotePdf(paper)}
                          >
                            <CloudDownload size={13} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="lz-row-icon-btn danger"
                          title="删除文献"
                          onClick={() => onDeletePaper(paper)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>

        {/* Pane 3: Right Zotero Detail / Preview Inspector */}
        {inspectorOpen && (
          <aside className="lz-inspector-pane" aria-label="文献速览与分类面板">
            <div className="lz-inspector-header">
              <div className="lz-segmented-track lz-inspector-tabs" role="tablist" aria-label="右侧面板视图">
                <button
                  type="button"
                  role="tab"
                  aria-selected={inspectorTab === "info"}
                  className={inspectorTab === "info" ? "active" : ""}
                  onClick={() => setInspectorTab("info")}
                >
                  详情与摘要
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={inspectorTab === "edit"}
                  className={inspectorTab === "edit" ? "active" : ""}
                  onClick={() => setInspectorTab("edit")}
                >
                  分类与编辑
                </button>
              </div>
              <button
                type="button"
                className="lz-ghost-icon-btn"
                title="收起详情面板"
                aria-label="收起详情面板"
                onClick={() => setInspectorOpen(false)}
              >
                <X size={14} />
              </button>
            </div>

            {!previewPaper || !previewFileBadge ? (
              <div className="lz-empty-state lz-inspector-empty">
                <BookOpen size={22} className="lz-empty-icon" />
                <h3>选择一篇文献</h3>
                <p>单击列表中的文献条目即可在此查看摘要与分类详情；双击条目或点击「打开阅读」进入精读模式。</p>
              </div>
            ) : (
              <div className="lz-inspector-scroll">
                <div className="lz-inspector-summary-head">
                  <h2 className="lz-inspector-paper-title">{previewPaper.title || "未命名论文"}</h2>
                  <p className="lz-inspector-paper-authors tabular-nums">
                    {authorsSummary(previewPaper.authors)} · {previewPaper.year || "未知年份"}
                  </p>
                  <div className="lz-inspector-cta-row">
                    <button
                      type="button"
                      className="lz-cta-primary-btn"
                      data-tour-id="library-open"
                      onClick={() => onOpenPaper(previewPaper)}
                    >
                      <BookOpen size={14} />
                      <span>打开阅读</span>
                    </button>
                    {previewFileBadge.showRemoteDownload && (
                      <button
                        type="button"
                        className="lz-outline-btn"
                        disabled={busy}
                        onClick={() => onDownloadRemotePdf(previewPaper)}
                      >
                        <CloudDownload size={14} />
                        <span>下载 PDF</span>
                      </button>
                    )}
                    <button
                      type="button"
                      className="lz-outline-btn"
                      disabled={busy}
                      title="自动补全该文献缺失字段"
                      onClick={() => void onEnrichSinglePaper(previewPaper.id)}
                    >
                      <Sparkles size={13} />
                      <span>补全</span>
                    </button>
                    <button
                      type="button"
                      className="lz-ghost-icon-btn danger"
                      title="删除文献"
                      aria-label="删除当前预览文献"
                      onClick={() => onDeletePaper(previewPaper)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>

                {inspectorTab === "info" ? (
                  <div className="lz-inspector-info-body">
                    <dl className="lz-meta-dl">
                      <div>
                        <dt>阅读状态</dt>
                        <dd>
                          <select
                            className="lz-inline-status-select"
                            aria-label="修改当前文献阅读状态"
                            value={previewPaper.read_status}
                            disabled={busy}
                            onChange={(event) => {
                              void onUpdatePaper(previewPaper.id, { readStatus: event.target.value });
                            }}
                          >
                            {READ_STATUS_OPTIONS.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                        </dd>
                      </div>
                      <div>
                        <dt>文献来源</dt>
                        <dd>{sourceLabel(previewPaper.source)}</dd>
                      </div>
                      <div>
                        <dt>发表期刊 / 会议</dt>
                        <dd>{previewPaper.venue || "—"}</dd>
                      </div>
                      <div>
                        <dt>DOI</dt>
                        <dd className="lz-meta-mono">{previewPaper.doi || "—"}</dd>
                      </div>
                      <div>
                        <dt>arXiv</dt>
                        <dd className="lz-meta-mono">{previewPaper.arxiv_id || "—"}</dd>
                      </div>
                      <div>
                        <dt>附件与批注</dt>
                        <dd className="tabular-nums">
                          {previewFileBadge.fileLabel} · {previewFileBadge.annotationCount} 条批注
                        </dd>
                      </div>
                    </dl>

                    <div className="lz-inspector-block">
                      <div className="lz-inspector-block-head">
                        <span>所属集合</span>
                        <button type="button" className="lz-clear-link" onClick={() => setInspectorTab("edit")}>
                          管理
                        </button>
                      </div>
                      <div className="lz-pill-wrap">
                        {previewPaper.collections.length === 0 ? (
                          <span className="lz-muted-inline">未加入集合</span>
                        ) : (
                          previewPaper.collections.map((collection) => (
                            <button
                              key={collection}
                              type="button"
                              className={`lz-collection-pill clickable ${collectionFilter === collection ? "active" : ""}`}
                              onClick={() => onFilterChange({ collection: collectionFilter === collection ? "" : collection })}
                            >
                              <Folder size={11} />
                              <span>{collection}</span>
                            </button>
                          ))
                        )}
                      </div>
                      <div className="lz-quick-assign-row">
                        <input
                          type="text"
                          list={collectionListId}
                          value={inspectorCollectionInput}
                          onChange={(event) => setInspectorCollectionInput(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter") {
                              event.preventDefault();
                              void assignPreviewTaxonomy("collections");
                            }
                          }}
                          placeholder="快速加入集合..."
                          aria-label="快速加入集合"
                        />
                        <button
                          type="button"
                          className="lz-outline-sm-btn"
                          disabled={busy || !inspectorCollectionInput.trim()}
                          onClick={() => void assignPreviewTaxonomy("collections")}
                        >
                          加入
                        </button>
                      </div>
                    </div>

                    <div className="lz-inspector-block">
                      <div className="lz-inspector-block-head">
                        <span>标签</span>
                        <button type="button" className="lz-clear-link" onClick={() => setInspectorTab("edit")}>
                          编辑
                        </button>
                      </div>
                      <div className="lz-pill-wrap">
                        {previewPaper.tags.length === 0 ? (
                          <span className="lz-muted-inline">暂无标签</span>
                        ) : (
                          previewPaper.tags.map((tag) => (
                            <button
                              key={tag}
                              type="button"
                              className={`lz-tag-inline-pill clickable ${tagFilter === tag ? "active" : ""}`}
                              onClick={() => onFilterChange({ tag: tagFilter === tag ? "" : tag })}
                            >
                              #{tag}
                            </button>
                          ))
                        )}
                      </div>
                      <div className="lz-quick-assign-row">
                        <input
                          type="text"
                          list={tagListId}
                          value={inspectorTagInput}
                          onChange={(event) => setInspectorTagInput(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter") {
                              event.preventDefault();
                              void assignPreviewTaxonomy("tags");
                            }
                          }}
                          placeholder="快速打标签..."
                          aria-label="快速添加标签"
                        />
                        <button
                          type="button"
                          className="lz-outline-sm-btn"
                          disabled={busy || !inspectorTagInput.trim()}
                          onClick={() => void assignPreviewTaxonomy("tags")}
                        >
                          添加
                        </button>
                      </div>
                    </div>

                    <div className="lz-inspector-block">
                      <div className="lz-inspector-block-head">
                        <span>摘要</span>
                      </div>
                      <p className="lz-abstract-text">
                        {previewPaper.abstract?.trim() || "暂无摘要信息，可点击上方「补全」尝试从外部学术源获取。"}
                      </p>
                    </div>
                  </div>
                ) : (
                  metaDraft && (
                    <form className="lz-inspector-edit-form" onSubmit={(event) => void saveInspectorMetadata(event)}>
                      {collections.length > 0 && (
                        <div className="lz-edit-chip-group">
                          <span className="lz-field-label">快捷勾选集合</span>
                          <div className="lz-pill-wrap">
                            {collections.map((item) => {
                              const currentList = namesFromText(metaDraft.collectionsText);
                              const active = currentList.some((c) => c.toLocaleLowerCase() === item.value.toLocaleLowerCase());
                              return (
                                <button
                                  key={item.value}
                                  type="button"
                                  className={`lz-toggle-chip ${active ? "active" : ""}`}
                                  onClick={() =>
                                    setMetaDraft({
                                      ...metaDraft,
                                      collectionsText: toggleStringItem(currentList, item.value).join("\n")
                                    })
                                  }
                                >
                                  {active && <Check size={11} />}
                                  <span>{item.value}</span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {(facets?.tags.length ?? 0) > 0 && (
                        <div className="lz-edit-chip-group">
                          <span className="lz-field-label">快捷勾选标签</span>
                          <div className="lz-pill-wrap">
                            {(facets?.tags ?? []).slice(0, 16).map((item) => {
                              const currentList = namesFromText(metaDraft.tagsText);
                              const active = currentList.some((t) => t.toLocaleLowerCase() === item.value.toLocaleLowerCase());
                              return (
                                <button
                                  key={item.value}
                                  type="button"
                                  className={`lz-toggle-chip ${active ? "active" : ""}`}
                                  onClick={() =>
                                    setMetaDraft({
                                      ...metaDraft,
                                      tagsText: toggleStringItem(currentList, item.value).join("\n")
                                    })
                                  }
                                >
                                  {active && <Check size={11} />}
                                  <span>#{item.value}</span>
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      <label className="lz-form-field">
                        <span>标题</span>
                        <input
                          value={metaDraft.title}
                          onChange={(event) => setMetaDraft({ ...metaDraft, title: event.target.value })}
                        />
                      </label>

                      <div className="lz-form-grid-2">
                        <label className="lz-form-field">
                          <span>阅读状态</span>
                          <select
                            value={metaDraft.readStatus}
                            onChange={(event) => setMetaDraft({ ...metaDraft, readStatus: event.target.value })}
                          >
                            {READ_STATUS_OPTIONS.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="lz-form-field">
                          <span>年份</span>
                          <input
                            value={metaDraft.year}
                            onChange={(event) => setMetaDraft({ ...metaDraft, year: event.target.value })}
                          />
                        </label>
                      </div>

                      <label className="lz-form-field">
                        <span>期刊 / 会议</span>
                        <input
                          value={metaDraft.venue}
                          onChange={(event) => setMetaDraft({ ...metaDraft, venue: event.target.value })}
                        />
                      </label>

                      <div className="lz-form-grid-2">
                        <label className="lz-form-field">
                          <span>DOI</span>
                          <input
                            value={metaDraft.doi}
                            onChange={(event) => setMetaDraft({ ...metaDraft, doi: event.target.value })}
                          />
                        </label>
                        <label className="lz-form-field">
                          <span>arXiv ID</span>
                          <input
                            value={metaDraft.arxivId}
                            onChange={(event) => setMetaDraft({ ...metaDraft, arxivId: event.target.value })}
                          />
                        </label>
                      </div>

                      <label className="lz-form-field">
                        <span>作者（每行一位）</span>
                        <textarea
                          rows={2}
                          value={metaDraft.authorsText}
                          onChange={(event) => setMetaDraft({ ...metaDraft, authorsText: event.target.value })}
                        />
                      </label>

                      <div className="lz-form-grid-2">
                        <label className="lz-form-field">
                          <span>集合（每行一个）</span>
                          <textarea
                            rows={3}
                            value={metaDraft.collectionsText}
                            onChange={(event) => setMetaDraft({ ...metaDraft, collectionsText: event.target.value })}
                            placeholder="每行一个集合"
                          />
                        </label>
                        <label className="lz-form-field">
                          <span>标签（每行一个）</span>
                          <textarea
                            rows={3}
                            value={metaDraft.tagsText}
                            onChange={(event) => setMetaDraft({ ...metaDraft, tagsText: event.target.value })}
                            placeholder="每行一个标签"
                          />
                        </label>
                      </div>

                      <label className="lz-form-field">
                        <span>摘要</span>
                        <textarea
                          rows={4}
                          value={metaDraft.abstract}
                          onChange={(event) => setMetaDraft({ ...metaDraft, abstract: event.target.value })}
                        />
                      </label>

                      <div className="lz-form-actions">
                        <button type="submit" className="lz-cta-primary-btn" disabled={savingMeta || busy}>
                          {savingMeta ? "保存中..." : "保存修改"}
                        </button>
                      </div>
                    </form>
                  )
                )}
              </div>
            )}
          </aside>
        )}
      </div>
    </section>
  );
}
