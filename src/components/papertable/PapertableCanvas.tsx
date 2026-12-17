import {
  Bookmark,
  BookmarkCheck,
  BookOpen,
  Columns3,
  Download,
  FileText,
  FolderOpen,
  Link2,
  Loader2,
  Maximize2,
  Minimize2,
  Quote,
  Search,
  Table2,
  Trash2,
  X
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { papertableToBibtex, papertableToCsv, papertableToMarkdown } from "../../lib/papertable-citations";
import { dateTimeLabel, discoverySourceLabel, downloadTextFile } from "../../lib/utils";
import type { PaperTable, PaperTableRow } from "../../types";

type PapertableCanvasProps = {
  tables: PaperTable[];
  activeTab: "all_files" | string;
  openTabIds: string[];
  expandedCanvas: boolean;
  busyRowId: string | null;
  batchBusy: boolean;
  extractingColumns?: boolean;
  onSelectTab: (tab: "all_files" | string) => void;
  onOpenTable: (tableId: string) => void;
  onCloseTab: (tableId: string) => void;
  onDeleteTable: (tableId: string) => Promise<void>;
  onRemoveRow: (tableId: string, rowId: string) => Promise<void>;
  onImportRow: (tableId: string, row: PaperTableRow, downloadPdf: boolean) => Promise<void>;
  onImportBatch: (tableId: string, rowIds: string[], downloadPdf: boolean) => Promise<void>;
  onOpenLocalPaper: (paperId: number, title?: string) => Promise<void>;
  onSelectRowDetail: (row: PaperTableRow) => void;
  onOpenCite: (row: PaperTableRow) => void;
  onOpenAddColumns?: () => void;
  onRemoveColumn?: (tableId: string, columnKey: string) => Promise<void>;
  onToggleExpandCanvas: () => void;
  setMessage: (msg: string) => void;
};

export function PapertableCanvas({
  tables,
  activeTab,
  openTabIds,
  expandedCanvas,
  busyRowId,
  batchBusy,
  extractingColumns = false,
  onSelectTab,
  onOpenTable,
  onCloseTab,
  onDeleteTable,
  onRemoveRow,
  onImportRow,
  onImportBatch,
  onOpenLocalPaper,
  onSelectRowDetail,
  onOpenCite,
  onOpenAddColumns,
  onRemoveColumn,
  onToggleExpandCanvas,
  setMessage
}: PapertableCanvasProps) {
  const [filterQuery, setFilterQuery] = useState("");
  const [onlyHighRelevance, setOnlyHighRelevance] = useState(false);
  const [selectedRowIds, setSelectedRowIds] = useState<string[]>([]);
  const [exportOpen, setExportOpen] = useState(false);

  const activeTable = useMemo(
    () => (activeTab === "all_files" ? null : tables.find((t) => t.id === activeTab) ?? null),
    [tables, activeTab]
  );

  const openTabs = useMemo(
    () => openTabIds.map((id) => tables.find((t) => t.id === id)).filter((t): t is PaperTable => Boolean(t)),
    [openTabIds, tables]
  );

  useEffect(() => {
    setSelectedRowIds([]);
    setFilterQuery("");
    setExportOpen(false);
  }, [activeTable?.id]);

  useEffect(() => {
    if (!exportOpen) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target as HTMLElement;
      if (!target.closest(".pt-export-dropdown")) {
        setExportOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [exportOpen]);

  const visibleRows = useMemo(() => {
    if (!activeTable) return [];
    const kw = filterQuery.trim().toLowerCase();
    return activeTable.rows.filter((row) => {
      if (onlyHighRelevance && (row.relevance?.score ?? 0) < 80) {
        return false;
      }
      if (!kw) return true;
      const haystack = [
        row.title,
        row.abstract || "",
        row.venue || "",
        row.doi || "",
        row.arxivId || "",
        row.relevance?.reasoning || "",
        ...(row.authors ?? []).map((a) => a.name)
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(kw);
    });
  }, [activeTable, filterQuery, onlyHighRelevance]);

  const allVisibleSelected =
    visibleRows.length > 0 && visibleRows.every((row) => selectedRowIds.includes(row.rowId));

  function toggleRowSelection(rowId: string, checked: boolean) {
    setSelectedRowIds((prev) =>
      checked ? Array.from(new Set([...prev, rowId])) : prev.filter((id) => id !== rowId)
    );
  }

  function toggleSelectAllVisible(checked: boolean) {
    if (!checked) {
      setSelectedRowIds([]);
      return;
    }
    setSelectedRowIds(visibleRows.map((row) => row.rowId));
  }

  function handleExport(format: "bibtex" | "csv" | "markdown") {
    if (!activeTable || activeTable.rows.length === 0) return;
    const baseName = activeTable.name.replace(/\.papertable$/i, "");
    if (format === "bibtex") {
      downloadTextFile(`${baseName}.bib`, papertableToBibtex(activeTable.rows), "application/x-bibtex;charset=utf-8");
      setMessage(`已导出 BibTeX：${baseName}.bib`);
    } else if (format === "csv") {
      downloadTextFile(`${baseName}.csv`, papertableToCsv(activeTable), "text/csv;charset=utf-8");
      setMessage(`已导出 CSV：${baseName}.csv`);
    } else {
      downloadTextFile(`${baseName}.md`, papertableToMarkdown(activeTable), "text/markdown;charset=utf-8");
      setMessage(`已导出 Markdown：${baseName}.md`);
    }
    setExportOpen(false);
  }

  const selectedWithPdfCount = useMemo(() => {
    if (!activeTable) return 0;
    const set = new Set(selectedRowIds);
    return activeTable.rows.filter((r) => set.has(r.rowId) && Boolean(r.pdfUrl || r.arxivId)).length;
  }, [activeTable, selectedRowIds]);

  return (
    <section className="pt-canvas" data-tour-id="discovery-table" aria-label="AI 文献表画布" data-testid="papertable-canvas">
      <header className="pt-canvas-header">
        <div className="pt-file-tabs" role="tablist" aria-label="文献表文件标签">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "all_files"}
            className={`pt-file-tab${activeTab === "all_files" ? " active" : ""}`}
            onClick={() => onSelectTab("all_files")}
          >
            <FolderOpen size={13} />
            <span>All Files</span>
            {tables.length > 0 && <small>{tables.length}</small>}
          </button>

          {openTabs.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <div
                key={tab.id}
                className={`pt-file-tab-wrap${isActive ? " active" : ""}`}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  className="pt-file-tab-btn"
                  title={tab.name}
                  onClick={() => onSelectTab(tab.id)}
                >
                  <Table2 size={13} className="pt-table-icon" />
                  <span>{tab.name}</span>
                </button>
                <button
                  type="button"
                  className="pt-file-tab-close"
                  aria-label={`关闭 ${tab.name}`}
                  onClick={() => onCloseTab(tab.id)}
                >
                  <X size={12} />
                </button>
              </div>
            );
          })}
        </div>

        <div className="pt-canvas-header-actions">
          {activeTable && onOpenAddColumns && (
            <button
              type="button"
              className="pt-outline-btn compact"
              onClick={onOpenAddColumns}
              disabled={extractingColumns}
              title="新增 AI 结构化抽取分析列"
            >
              {extractingColumns ? <Loader2 size={13} className="spin" /> : <Columns3 size={13} />}
              <span>{extractingColumns ? "抽取中..." : "+ Add columns"}</span>
            </button>
          )}

          {activeTable && (
            <div className="pt-export-dropdown">
              <button
                type="button"
                className="pt-outline-btn compact"
                onClick={() => setExportOpen((prev) => !prev)}
                title="导出当前文献表"
              >
                <Download size={13} />
                <span>导出</span>
              </button>
              {exportOpen && (
                <div className="pt-export-menu" role="menu">
                  <button type="button" role="menuitem" onClick={() => handleExport("bibtex")}>
                    导出 BibTeX (.bib)
                  </button>
                  <button type="button" role="menuitem" onClick={() => handleExport("csv")}>
                    导出表格 CSV (.csv)
                  </button>
                  <button type="button" role="menuitem" onClick={() => handleExport("markdown")}>
                    导出阅读清单 (.md)
                  </button>
                </div>
              )}
            </div>
          )}

          <button
            type="button"
            className="pt-icon-btn"
            onClick={onToggleExpandCanvas}
            title={expandedCanvas ? "恢复双栏视图" : "展开全屏表格"}
            aria-label={expandedCanvas ? "恢复双栏视图" : "展开全屏表格"}
          >
            {expandedCanvas ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
        </div>
      </header>

      {activeTab === "all_files" || !activeTable ? (
        <div className="pt-all-files-body">
          {tables.length === 0 ? (
            <div className="pt-empty-canvas">
              <Table2 size={28} />
              <h3>等待 AI 生成结构化文献表</h3>
              <p>
                在左侧对话框输入研究主题、年份范围和目标篇数（例如“帮我找 2026 年组合图像检索相关的 20 篇论文”），
                AI 会自动扩展英文学术检索词、跨源去重召回、逐篇评分并在此生成可交互的 <code>.papertable</code>。
              </p>
            </div>
          ) : (
            <div className="pt-all-files-grid">
              {tables.map((table) => (
                <article key={table.id} className="pt-file-card">
                  <div className="pt-file-card-head">
                    <div className="pt-file-card-icon">
                      <Table2 size={16} />
                    </div>
                    <div className="pt-file-card-meta">
                      <strong>{table.name}</strong>
                      <small>
                        {table.rowCount} 篇文献
                        {table.queryMeta?.yearFrom ? ` · ${table.queryMeta.yearFrom}${table.queryMeta.yearTo && table.queryMeta.yearTo !== table.queryMeta.yearFrom ? `-${table.queryMeta.yearTo}` : ""}` : ""}
                        {table.updatedAt ? ` · ${dateTimeLabel(table.updatedAt)}` : ""}
                      </small>
                    </div>
                  </div>
                  {table.title && <p className="pt-file-card-title">{table.title}</p>}
                  <div className="pt-file-card-actions">
                    <button
                      type="button"
                      className="pt-outline-btn compact"
                      onClick={() => onOpenTable(table.id)}
                    >
                      打开文献表
                    </button>
                    <button
                      type="button"
                      className="pt-icon-btn danger"
                      title="删除文献表"
                      aria-label={`删除 ${table.name}`}
                      onClick={() => void onDeleteTable(table.id)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="pt-table-toolbar">
            <label className="pt-table-search">
              <Search size={13} />
              <input
                value={filterQuery}
                onChange={(e) => setFilterQuery(e.target.value)}
                placeholder="表内筛选标题、作者、摘要或相关性理由..."
              />
              {filterQuery && (
                <button
                  type="button"
                  className="pt-search-clear"
                  onClick={() => setFilterQuery("")}
                  aria-label="清空筛选"
                >
                  <X size={12} />
                </button>
              )}
            </label>

            <div className="pt-filter-pills">
              <button
                type="button"
                className={!onlyHighRelevance ? "active" : ""}
                onClick={() => setOnlyHighRelevance(false)}
              >
                全部 ({activeTable.rows.length})
              </button>
              <button
                type="button"
                className={onlyHighRelevance ? "active" : ""}
                onClick={() => setOnlyHighRelevance(true)}
              >
                高度相关 ({activeTable.rows.filter((r) => (r.relevance?.score ?? 0) >= 80).length})
              </button>
            </div>
          </div>

          {selectedRowIds.length > 0 && (
            <div className="pt-batch-bar">
              <span>已选 {selectedRowIds.length} 篇</span>
              <div className="pt-batch-actions">
                <button
                  type="button"
                  className="pt-outline-btn compact"
                  disabled={batchBusy}
                  onClick={() => void onImportBatch(activeTable.id, selectedRowIds, false)}
                >
                  <Bookmark size={13} />
                  批量入库
                </button>
                <button
                  type="button"
                  className="pt-cta-btn compact"
                  disabled={batchBusy || selectedWithPdfCount === 0}
                  onClick={() => void onImportBatch(activeTable.id, selectedRowIds, true)}
                >
                  <Download size={13} />
                  批量入库 + PDF
                </button>
                <button
                  type="button"
                  className="pt-text-inline-btn"
                  onClick={() => setSelectedRowIds([])}
                >
                  清空选择
                </button>
              </div>
            </div>
          )}

          <div className="pt-table-scroll">
            {visibleRows.length === 0 ? (
              <div className="pt-empty-canvas">
                <Search size={24} />
                <h3>当前筛选条件下没有匹配的文献</h3>
                <p>清空筛选关键词或取消“高度相关”过滤后可查看全部结果。</p>
              </div>
            ) : (
              (() => {
                const customColumns = (activeTable.columns ?? []).filter((col) => col.kind === "custom");
                const tableStyle =
                  customColumns.length > 0
                    ? { minWidth: `${960 + customColumns.length * 230}px` }
                    : undefined;
                return (
                  <table className="pt-table" style={tableStyle}>
                    <thead>
                      <tr>
                        <th className="pt-col-check">
                          <input
                            type="checkbox"
                            aria-label="全选当前表格文献"
                            checked={allVisibleSelected}
                            onChange={(e) => toggleSelectAllVisible(e.target.checked)}
                          />
                        </th>
                        <th className="pt-col-papers">Papers ({visibleRows.length})</th>
                        <th className="pt-col-relevance">Relevance</th>
                        <th className="pt-col-abstract">Abstract</th>
                        {customColumns.map((col) => (
                          <th key={col.key} className="pt-col-custom" title={col.description || col.label}>
                            <div className="pt-custom-col-head">
                              <span>{col.label}</span>
                              {onRemoveColumn && (
                                <button
                                  type="button"
                                  className="pt-custom-col-remove"
                                  aria-label={`移除列 ${col.label}`}
                                  title={`移除列 ${col.label}`}
                                  onClick={() => void onRemoveColumn(activeTable.id, col.key)}
                                >
                                  <X size={12} />
                                </button>
                              )}
                            </div>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {visibleRows.map((row, index) => {
                        const authorNames = (row.authors ?? []).map((a) => a.name).filter(Boolean);
                        const authorPreview =
                          authorNames.length === 0
                            ? "作者信息暂缺"
                            : authorNames.length <= 2
                              ? authorNames.join(", ")
                              : `${authorNames.slice(0, 2).join(", ")} ... +${authorNames.length - 2} more`;
                        const relScore = row.relevance?.score ?? 0;
                        const scoreClass = relScore >= 80 ? "high" : relScore >= 55 ? "mid" : "low";
                        const isRowBusy = busyRowId === row.rowId;
                        const doiUrl = row.doi ? `https://doi.org/${row.doi}` : null;

                        return (
                          <tr key={row.rowId} className={row.localPaperId ? "in-library" : ""}>
                            <td className="pt-col-check">
                              <input
                                type="checkbox"
                                aria-label={`选择 ${row.title}`}
                                checked={selectedRowIds.includes(row.rowId)}
                                onChange={(e) => toggleRowSelection(row.rowId, e.target.checked)}
                              />
                            </td>
                            <td className="pt-col-papers">
                              <div className="pt-paper-cell">
                                <div className="pt-paper-title-line">
                                  <span className="pt-row-num">{index + 1}.</span>
                                  <button
                                    type="button"
                                    className="pt-paper-title-link"
                                    onClick={() => onSelectRowDetail(row)}
                                  >
                                    {row.title}
                                  </button>
                                </div>

                                <div className="pt-paper-meta-line">
                                  <strong>{row.year ?? "n.d."}</strong>
                                  <span>·</span>
                                  <span>{discoverySourceLabel(row.source)}</span>
                                  {row.venue && row.source !== "arxiv" && (
                                    <>
                                      <span>·</span>
                                      <span>{row.venue}</span>
                                    </>
                                  )}
                                </div>

                                <div className="pt-paper-authors">{authorPreview}</div>

                                <div className="pt-paper-tags">
                                  <span className="pt-doc-meta">
                                    {[row.isOpenAccess ? "Open Access" : "", row.docType]
                                      .filter(Boolean)
                                      .join(" · ")}
                                  </span>
                                  {row.localPaperId && (
                                    <button
                                      type="button"
                                      className="pt-in-lib-pill"
                                      onClick={() =>
                                        void onOpenLocalPaper(
                                          row.localPaperId as number,
                                          row.localPaperTitle || row.title
                                        )
                                      }
                                    >
                                      <BookOpen size={11} />
                                      已在库中 · 打开精读
                                    </button>
                                  )}
                                </div>

                                <div className="pt-row-actions">
                                  <button
                                    type="button"
                                    className="pt-inline-action"
                                    onClick={() => onOpenCite(row)}
                                  >
                                    <Quote size={12} />
                                    <span>Cite</span>
                                  </button>

                                  {row.pdfUrl && (
                                    <a
                                      className="pt-inline-action"
                                      href={row.pdfUrl}
                                      target="_blank"
                                      rel="noreferrer"
                                    >
                                      <FileText size={12} />
                                      <span>PDF</span>
                                    </a>
                                  )}

                                  {doiUrl && (
                                    <a
                                      className="pt-inline-action"
                                      href={doiUrl}
                                      target="_blank"
                                      rel="noreferrer"
                                    >
                                      <Link2 size={12} />
                                      <span>DOI</span>
                                    </a>
                                  )}

                                  <span className="pt-row-actions-spacer" />

                                  <button
                                    type="button"
                                    className={`pt-inline-icon-btn${row.localPaperId ? " saved" : ""}`}
                                    disabled={isRowBusy}
                                    title={
                                      row.localPaperId
                                        ? "已在本地库中（点击打开精读）"
                                        : row.pdfUrl || row.arxivId
                                          ? "保存到本地文献库并下载 PDF"
                                          : "保存到本地文献库"
                                    }
                                    aria-label={
                                      row.localPaperId
                                        ? `打开库中文献 ${row.title}`
                                        : `保存 ${row.title} 到文献库`
                                    }
                                    onClick={() => {
                                      if (row.localPaperId) {
                                        void onOpenLocalPaper(
                                          row.localPaperId,
                                          row.localPaperTitle || row.title
                                        );
                                      } else {
                                        void onImportRow(activeTable.id, row, Boolean(row.pdfUrl || row.arxivId));
                                      }
                                    }}
                                  >
                                    {row.localPaperId ? <BookmarkCheck size={14} /> : <Bookmark size={14} />}
                                  </button>

                                  <button
                                    type="button"
                                    className="pt-inline-icon-btn danger"
                                    disabled={isRowBusy}
                                    title="从当前表格移除"
                                    aria-label={`移除 ${row.title}`}
                                    onClick={() => void onRemoveRow(activeTable.id, row.rowId)}
                                  >
                                    <Trash2 size={14} />
                                  </button>
                                </div>
                              </div>
                            </td>

                            <td className="pt-col-relevance">
                              <ul className="pt-rel-list">
                                <li>
                                  <span>Relevance Score: </span>
                                  <strong className={`pt-score-inline score-${scoreClass}`}>
                                    {relScore}/100
                                  </strong>
                                </li>
                                <li>
                                  <span>Relevance Tag: </span>
                                  <strong>{row.relevance?.tag || "Moderately Relevant"}</strong>
                                </li>
                                <li>
                                  <span>Reasoning: </span>
                                  <span>{row.relevance?.reasoning || "—"}</span>
                                </li>
                              </ul>
                            </td>

                            <td className="pt-col-abstract">
                              <div className="pt-abstract-cell">
                                <p>{row.abstract || "暂无摘要"}</p>
                                {row.abstract && row.abstract.length > 210 && (
                                  <button
                                    type="button"
                                    className="pt-text-inline-btn"
                                    onClick={() => onSelectRowDetail(row)}
                                  >
                                    查看全文
                                  </button>
                                )}
                              </div>
                            </td>

                            {customColumns.map((col) => {
                              const cell = row.customCells?.[col.key];
                              const val = cell?.value?.trim() || "";
                              const isUrl = /^https?:\/\/\S+$/i.test(val);
                              return (
                                <td key={col.key} className="pt-col-custom">
                                  {cell?.status === "pending" ? (
                                    <span className="pt-cell-pending">
                                      <Loader2 size={12} className="spin" />
                                      <span>提取中...</span>
                                    </span>
                                  ) : isUrl ? (
                                    <a
                                      className="pt-cell-link"
                                      href={val}
                                      target="_blank"
                                      rel="noreferrer"
                                    >
                                      {val}
                                    </a>
                                  ) : (
                                    <p className="pt-custom-cell-text">{val || "—"}</p>
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                );
              })()
            )}
          </div>
        </>
      )}
    </section>
  );
}
