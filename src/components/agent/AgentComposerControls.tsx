import { Brain, Check, ChevronDown, ChevronRight, Cpu } from "lucide-react";
import { useCallback, useRef, useState } from "react";
import type { SelectableModelsCatalog } from "../../types";
import { useDismissable } from "./useDismissable";

/* -------------------------------------------------------------------------- */
/* Model picker: Auto first, routing tiers second, explicit models on demand. */
/* -------------------------------------------------------------------------- */

const TIER_OPTIONS = [
  { value: "auto", label: "Auto", hint: "按问题复杂度自动选择" },
  { value: "tier:fast", label: "极速", slot: "fast" },
  { value: "tier:balanced", label: "主力", slot: "balanced" },
  { value: "tier:reasoning", label: "强推理", slot: "reasoning" }
] as const;

type SlotKey = "fast" | "balanced" | "reasoning";

function slotModel(catalog: SelectableModelsCatalog | null, slot: SlotKey): string {
  const slots = catalog?.routing?.slots as Partial<Record<SlotKey, { model?: string } | null>> | undefined;
  return slots?.[slot]?.model ?? "";
}

export function describeModelSelection(selection: string, catalog: SelectableModelsCatalog | null): string {
  const tier = TIER_OPTIONS.find((option) => option.value === selection);
  if (tier) return tier.label;
  if (selection.startsWith("provider:")) {
    const [, providerId, ...rest] = selection.split(":");
    const modelId = rest.join(":");
    const group = catalog?.providers.find((item) => item.providerId === providerId);
    const model = group?.models.find((item) => item.id === modelId);
    return model?.label || modelId || "指定模型";
  }
  return "Auto";
}

export function AgentModelPicker({
  value,
  catalog,
  disabled,
  onChange
}: {
  value: string;
  catalog: SelectableModelsCatalog | null;
  disabled?: boolean;
  onChange: (next: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const isExplicit = value.startsWith("provider:");
  const [showModels, setShowModels] = useState(isExplicit);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setOpen(false), []);
  useDismissable(open, close, rootRef, triggerRef);

  const providers = (catalog?.providers ?? []).filter((group) => group.models.length > 0);
  const modelCount = providers.reduce((acc, group) => acc + group.models.length, 0);
  const label = describeModelSelection(value, catalog);

  const choose = (next: string) => {
    setOpen(false);
    if (next !== value) onChange(next);
    triggerRef.current?.focus();
  };

  return (
    <div className="agd-picker" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className={`agd-pill-btn${open ? " is-open" : ""}`}
        aria-label="选择模型"
        aria-haspopup="menu"
        aria-expanded={open}
        title={`模型：${label}`}
        disabled={disabled}
        onClick={() => {
          setShowModels(value.startsWith("provider:"));
          setOpen((prev) => !prev);
        }}
      >
        <Cpu size={13} />
        <span className="agd-pill-label">{label}</span>
        <ChevronDown size={12} className="agd-pill-caret" />
      </button>
      {open && (
        <div className="agd-menu agd-menu--up" role="menu" aria-label="模型与档位">
          <div className="agd-menu-section-label">智能路由</div>
          {TIER_OPTIONS.map((option) => {
            const sub = "slot" in option ? slotModel(catalog, option.slot) : option.hint;
            const checked = value === option.value;
            return (
              <button
                key={option.value}
                type="button"
                role="menuitemradio"
                aria-checked={checked}
                className={`agd-menu-item${checked ? " is-checked" : ""}`}
                onClick={() => choose(option.value)}
              >
                <span className="agd-menu-item-text">
                  <span className="agd-menu-item-title">{option.label}</span>
                  {sub && <span className="agd-menu-item-sub">{sub}</span>}
                </span>
                {checked && <Check size={14} className="agd-menu-check" />}
              </button>
            );
          })}
          {modelCount > 0 && (
            <>
              <div className="agd-menu-divider" role="separator" />
              <button
                type="button"
                className="agd-menu-disclosure"
                aria-expanded={showModels}
                onClick={() => setShowModels((prev) => !prev)}
              >
                {showModels ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                <span>指定模型</span>
                <span className="agd-count">{modelCount}</span>
              </button>
              {showModels && (
                <div className="agd-menu-scroll">
                  {providers.map((group) => (
                    <div key={group.providerId} className="agd-menu-group" role="group" aria-label={group.providerName}>
                      <div className="agd-menu-group-label">
                        <span>{group.providerName}</span>
                        {group.lastLatencyMs ? <span className="agd-num">{group.lastLatencyMs}ms</span> : null}
                      </div>
                      {group.models.map((model) => {
                        const optionValue = `provider:${group.providerId}:${model.id}`;
                        const checked = value === optionValue;
                        return (
                          <button
                            key={optionValue}
                            type="button"
                            role="menuitemradio"
                            aria-checked={checked}
                            className={`agd-menu-item is-compact${checked ? " is-checked" : ""}`}
                            onClick={() => choose(optionValue)}
                          >
                            <span className="agd-menu-item-text">
                              <span className="agd-menu-item-title">{model.label || model.id}</span>
                            </span>
                            {checked && <Check size={14} className="agd-menu-check" />}
                          </button>
                        );
                      })}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function AgentThinkingToggle({
  enabled,
  disabled,
  onToggle
}: {
  enabled: boolean;
  disabled?: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      className={`agd-think-btn${enabled ? " is-active" : ""}`}
      aria-pressed={enabled}
      aria-label="深度思考"
      title={
        enabled
          ? "深度思考已开启：模型会先推理再作答（点击关闭）"
          : "深度思考已关闭：直接快速作答（点击开启）"
      }
      disabled={disabled}
      onClick={onToggle}
    >
      <Brain size={13} />
      <span>深度思考</span>
    </button>
  );
}
