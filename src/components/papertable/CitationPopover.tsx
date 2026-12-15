import { Check, Copy, Quote, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { formatPaperTableRowCitation, type CitationFormat } from "../../lib/papertable-citations";
import type { PaperTableRow } from "../../types";

type CitationPopoverProps = {
  row: PaperTableRow | null;
  onClose: () => void;
};

const FORMAT_OPTIONS: Array<{ id: CitationFormat; label: string }> = [
  { id: "bibtex", label: "BibTeX" },
  { id: "gbt7714", label: "GB/T 7714" },
  { id: "apa", label: "APA" },
  { id: "mla", label: "MLA" }
];

export function CitationPopover({ row, onClose }: CitationPopoverProps) {
  const [format, setFormat] = useState<CitationFormat>("bibtex");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setCopied(false);
  }, [row?.rowId, format]);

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

  const citationText = useMemo(() => {
    if (!row) return "";
    return formatPaperTableRowCitation(row, format);
  }, [row, format]);

  if (!row) {
    return null;
  }

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(citationText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard failures in restricted test environments
    }
  }

  return (
    <div
      className="pt-modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="pt-cite-dialog" role="dialog" aria-modal="true" aria-label="生成规范引文">
        <header className="pt-cite-header">
          <div className="pt-cite-title">
            <Quote size={15} />
            <div>
              <strong>规范引文格式</strong>
              <small title={row.title}>{row.title}</small>
            </div>
          </div>
          <button type="button" className="pt-icon-btn" onClick={onClose} aria-label="关闭引文弹窗">
            <X size={15} />
          </button>
        </header>

        <div className="pt-cite-tabs" role="tablist" aria-label="引文格式">
          {FORMAT_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              role="tab"
              aria-selected={format === opt.id}
              className={format === opt.id ? "active" : ""}
              onClick={() => setFormat(opt.id)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <pre className={`pt-cite-code${format === "bibtex" ? " is-mono" : ""}`}>{citationText}</pre>

        <footer className="pt-cite-footer">
          <button type="button" className="pt-outline-btn" onClick={onClose}>
            关闭
          </button>
          <button type="button" className="pt-cta-btn" onClick={() => void handleCopy()}>
            {copied ? <Check size={14} /> : <Copy size={14} />}
            <span>{copied ? "已复制引文" : "复制引文"}</span>
          </button>
        </footer>
      </div>
    </div>
  );
}
