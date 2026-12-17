import {
  Bookmark,
  BookmarkCheck,
  Download,
  ExternalLink,
  FileText,
  Quote,
  Sparkles,
  X
} from "lucide-react";
import { useEffect, useState } from "react";
import { discoverySourceLabel } from "../../lib/utils";
import type { PaperTableColumn, PaperTableRow } from "../../types";

type PaperDetailSlideOverProps = {
  row: PaperTableRow | null;
  columns?: PaperTableColumn[];
  busy: boolean;
  onClose: () => void;
  onImportRow: (row: PaperTableRow, downloadPdf: boolean) => Promise<void>;
  onOpenLocalPaper: (paperId: number, title?: string) => Promise<void>;
  onOpenCite: (row: PaperTableRow) => void;
};

export function PaperDetailSlideOver({
  row,
  columns = [],
  busy,
  onClose,
  onImportRow,
  onOpenLocalPaper,
  onOpenCite
}: PaperDetailSlideOverProps) {
  const [authorsExpanded, setAuthorsExpanded] = useState(false);

  useEffect(() => {
    setAuthorsExpanded(false);
  }, [row?.rowId]);

  useEffect(() => {
    if (!row) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [row, onClose]);

  if (!row) {
    return null;
  }

  const authorNames = (row.authors ?? []).map((a) => a.name).filter(Boolean);
  const visibleAuthors = authorsExpanded ? authorNames : authorNames.slice(0, 3);
  const hiddenAuthorCount = Math.max(0, authorNames.length - 3);
  const doiUrl = row.doi ? `https://doi.org/${row.doi}` : null;
  const sourceLink = row.url || doiUrl;
  const relScore = row.relevance?.score ?? 0;
  const scoreClass = relScore >= 80 ? "high" : relScore >= 55 ? "mid" : "low";

  return (
    <div
      className="pt-drawer-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <aside
        className="pt-detail-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="论文详情"
        data-testid="papertable-detail-drawer"
      >
        <header className="pt-detail-header">
          <span className="pt-detail-doctype">{row.docType || "Article"}</span>
          <button
            type="button"
            className="pt-icon-btn"
            onClick={onClose}
            aria-label="关闭论文详情"
            title="关闭 (Esc)"
          >
            <X size={16} />
          </button>
        </header>

        <div className="pt-detail-tabs">
          <span className="pt-detail-tab active">Details</span>
        </div>

        <div className="pt-detail-body">
          <h2 className="pt-detail-title">{row.title}</h2>

          <div className="pt-detail-meta">
            <span>{row.year ?? "未知年份"}</span>
            <span>·</span>
            <span>{discoverySourceLabel(row.source)}</span>
            {row.venue && row.source !== "arxiv" && (
              <>
                <span>·</span>
                <span>{row.venue}</span>
              </>
            )}
            {row.arxivId && (
              <>
                <span>·</span>
                <span>arXiv:{row.arxivId}</span>
              </>
            )}
          </div>

          <div className="pt-detail-authors">
            {authorNames.length === 0 ? (
              <span className="pt-muted-text">作者信息暂缺</span>
            ) : (
              <>
                <span>{visibleAuthors.join(", ")}</span>
                {hiddenAuthorCount > 0 && !authorsExpanded && (
                  <button
                    type="button"
                    className="pt-text-inline-btn"
                    onClick={() => setAuthorsExpanded(true)}
                  >
                    ... +{hiddenAuthorCount} more
                  </button>
                )}
              </>
            )}
          </div>

          <div className="pt-detail-badges">
            {row.isOpenAccess && <span className="pt-badge pt-badge-oa">Open Access</span>}
            {typeof row.citationCount === "number" && (
              <span className="pt-badge">{row.citationCount} 引用</span>
            )}
            {row.localPaperId && (
              <span className="pt-badge pt-badge-library">已在本地库中</span>
            )}
          </div>

          <div className="pt-detail-actions">
            {row.localPaperId ? (
              <button
                type="button"
                className="pt-cta-btn"
                disabled={busy}
                onClick={() => void onOpenLocalPaper(row.localPaperId as number, row.localPaperTitle || row.title)}
              >
                <BookmarkCheck size={14} />
                <span>打开精读</span>
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="pt-outline-btn"
                  disabled={busy}
                  onClick={() => void onImportRow(row, false)}
                >
                  <Bookmark size={14} />
                  <span>Save to Library</span>
                </button>
                {(row.pdfUrl || row.arxivId) && (
                  <button
                    type="button"
                    className="pt-cta-btn"
                    disabled={busy}
                    onClick={() => void onImportRow(row, true)}
                  >
                    <Download size={14} />
                    <span>入库并下载 PDF</span>
                  </button>
                )}
              </>
            )}

            {(row.pdfUrl || row.arxivId) && (
              <a
                className="pt-outline-btn"
                href={row.pdfUrl || `https://arxiv.org/pdf/${row.arxivId}`}
                target="_blank"
                rel="noreferrer"
              >
                <FileText size={14} />
                <span>PDF</span>
              </a>
            )}

            <button type="button" className="pt-outline-btn" onClick={() => onOpenCite(row)}>
              <Quote size={14} />
              <span>Cite</span>
            </button>

            {sourceLink && (
              <a className="pt-outline-btn" href={sourceLink} target="_blank" rel="noreferrer">
                <ExternalLink size={14} />
                <span>{row.doi ? "DOI" : "来源"}</span>
              </a>
            )}
          </div>

          <section className="pt-detail-section">
            <h3>Abstract</h3>
            <p className="pt-detail-abstract">
              {row.abstract?.trim() || "该数据源未提供该论文的摘要文本。"}
            </p>
          </section>

          {row.relevance && (
            <section className="pt-detail-relevance-card">
              <div className="pt-detail-relevance-head">
                <span className="pt-detail-relevance-label">
                  <Sparkles size={13} />
                  AI 相关性评估
                </span>
                <span className={`pt-score-pill score-${scoreClass}`}>
                  {row.relevance.score}/100 · {row.relevance.tag}
                </span>
              </div>
              <p>{row.relevance.reasoning}</p>
            </section>
          )}

          {(() => {
            const customCols = columns.filter((col) => col.kind === "custom");
            const entries = customCols
              .map((col) => ({ col, cell: row.customCells?.[col.key] }))
              .filter(({ cell }) => cell && cell.value?.trim());
            if (entries.length === 0) return null;
            return (
              <section className="pt-detail-section pt-detail-extracted">
                <h3>AI 结构化抽取字段</h3>
                <dl className="pt-detail-extracted-list">
                  {entries.map(({ col, cell }) => (
                    <div key={col.key} className="pt-detail-extracted-item">
                      <dt>{col.label}</dt>
                      <dd>{cell?.value}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            );
          })()}
        </div>
      </aside>
    </div>
  );
}
