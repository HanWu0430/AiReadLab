import { Check, Columns3, Loader2, Plus, Sparkles, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { PaperTableColumn, PaperTableColumnPreset } from "../../types";

const DEFAULT_PRESETS: PaperTableColumnPreset[] = [
  {
    key: "method",
    label: "研究方法 (Method)",
    description: "提取论文提出的核心模型、算法架构、关键模块或管线名称与机制。"
  },
  {
    key: "datasets",
    label: "使用数据集 (Datasets)",
    description: "提取实验中使用的公开/自建数据集或 Benchmark 名称。"
  },
  {
    key: "metrics",
    label: "评价指标 (Metrics)",
    description: "提取核心定量评测指标及主要实验数值结论。"
  },
  {
    key: "contribution",
    label: "核心贡献 (Contribution)",
    description: "概括论文主要解决的问题痛点与关键创新点。"
  },
  {
    key: "limitations",
    label: "局限性 (Limitations)",
    description: "提取文中提到的假设条件、计算复杂度或适用边界不足。"
  },
  {
    key: "code",
    label: "代码开源 (Code)",
    description: "提取摘要或 arXiv 备注中的 GitHub/HuggingFace 开源仓库地址或开源状态。"
  }
];

export type AddColumnDraft = {
  key?: string;
  label: string;
  description?: string;
};

type AddColumnsDialogProps = {
  open: boolean;
  existingColumns: PaperTableColumn[];
  extracting: boolean;
  onClose: () => void;
  onSubmit: (columns: AddColumnDraft[]) => Promise<void>;
};

export function AddColumnsDialog({
  open,
  existingColumns,
  extracting,
  onClose,
  onSubmit
}: AddColumnsDialogProps) {
  const [selectedPresets, setSelectedPresets] = useState<string[]>(["method", "datasets"]);
  const [customColumns, setCustomColumns] = useState<AddColumnDraft[]>([]);
  const [customLabel, setCustomLabel] = useState("");
  const [customDesc, setCustomDesc] = useState("");

  const existingKeySet = new Set(existingColumns.map((c) => c.key));

  useEffect(() => {
    if (!open) return;
    const defaults = ["method", "datasets"].filter((k) => !existingKeySet.has(k));
    setSelectedPresets(defaults);
    setCustomColumns([]);
    setCustomLabel("");
    setCustomDesc("");
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  function togglePreset(key: string) {
    if (existingKeySet.has(key)) return;
    setSelectedPresets((prev) =>
      prev.includes(key) ? prev.filter((item) => item !== key) : [...prev, key]
    );
  }

  function addCustomItem() {
    const label = customLabel.trim();
    if (!label) return;
    if (customColumns.some((c) => c.label.toLowerCase() === label.toLowerCase())) return;
    setCustomColumns((prev) => [
      ...prev,
      { label, description: customDesc.trim() || undefined }
    ]);
    setCustomLabel("");
    setCustomDesc("");
  }

  const totalToExtract: AddColumnDraft[] = [
    ...selectedPresets
      .map((key) => DEFAULT_PRESETS.find((p) => p.key === key))
      .filter((p): p is PaperTableColumnPreset => Boolean(p))
      .map((p) => ({ key: p.key, label: p.label, description: p.description })),
    ...customColumns
  ];

  async function handleConfirm() {
    if (totalToExtract.length === 0 || extracting) return;
    await onSubmit(totalToExtract);
  }

  return (
    <div
      className="pt-modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="pt-add-cols-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="添加分析列"
        data-testid="add-columns-dialog"
      >
        <header className="pt-cite-header">
          <div className="pt-cite-title">
            <Columns3 size={16} />
            <div>
              <strong>+ Add columns（AI 结构化抽取）</strong>
              <small>基于每篇论文的标题、摘要与已解析正文，流式提取新维度列</small>
            </div>
          </div>
          <button
            type="button"
            className="pt-icon-btn"
            onClick={onClose}
            aria-label="关闭添加列弹窗"
          >
            <X size={15} />
          </button>
        </header>

        <section className="pt-add-cols-section">
          <span className="pt-add-cols-label">常用学术分析列</span>
          <div className="pt-preset-grid">
            {DEFAULT_PRESETS.map((preset) => {
              const alreadyExists = existingKeySet.has(preset.key);
              const selected = selectedPresets.includes(preset.key);
              return (
                <button
                  key={preset.key}
                  type="button"
                  disabled={alreadyExists || extracting}
                  className={`pt-preset-card${selected ? " selected" : ""}${alreadyExists ? " existing" : ""}`}
                  onClick={() => togglePreset(preset.key)}
                >
                  <div className="pt-preset-card-top">
                    <strong>{preset.label}</strong>
                    {alreadyExists ? (
                      <small className="pt-preset-tag">已添加</small>
                    ) : (
                      <span className="pt-preset-check">
                        {selected && <Check size={12} />}
                      </span>
                    )}
                  </div>
                  <p>{preset.description}</p>
                </button>
              );
            })}
          </div>
        </section>

        <section className="pt-add-cols-section">
          <span className="pt-add-cols-label">自定义分析列</span>
          <div className="pt-custom-col-form">
            <input
              value={customLabel}
              onChange={(e) => setCustomLabel(e.target.value)}
              placeholder="列名（如：Backbone 模型 / 消融结论）"
              disabled={extracting}
            />
            <input
              value={customDesc}
              onChange={(e) => setCustomDesc(e.target.value)}
              placeholder="抽取要求说明（选填）"
              disabled={extracting}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addCustomItem();
                }
              }}
            />
            <button
              type="button"
              className="pt-outline-btn compact"
              onClick={addCustomItem}
              disabled={!customLabel.trim() || extracting}
            >
              <Plus size={13} />
              <span>添加</span>
            </button>
          </div>

          {customColumns.length > 0 && (
            <div className="pt-custom-chips">
              {customColumns.map((col) => (
                <span key={col.label} className="pt-custom-chip">
                  <span>{col.label}</span>
                  <button
                    type="button"
                    aria-label={`取消 ${col.label}`}
                    onClick={() =>
                      setCustomColumns((prev) => prev.filter((item) => item.label !== col.label))
                    }
                  >
                    <X size={11} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </section>

        <footer className="pt-cite-footer">
          <button type="button" className="pt-outline-btn" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="pt-cta-btn"
            disabled={totalToExtract.length === 0 || extracting}
            onClick={() => void handleConfirm()}
          >
            {extracting ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />}
            <span>
              {extracting
                ? "正在抽取..."
                : `开始抽取 (${totalToExtract.length} 列)`}
            </span>
          </button>
        </footer>
      </div>
    </div>
  );
}
