import { useEffect, useRef, useState } from "react";

// Tauri 的 WKWebView / WebView2 不实现 window.confirm / window.prompt，直接在桌面端静默失败，
// 因此所有确认与单行输入动作统一走这里的应用内对话框。

export type ConfirmOptions = {
  title: string;
  detail?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
};

export type PromptOptions = {
  title: string;
  detail?: string;
  defaultValue?: string;
  placeholder?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  allowEmpty?: boolean;
};

export function useConfirm() {
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const [handler, setHandler] = useState<(() => void | Promise<void>) | null>(null);

  const ask = (next: ConfirmOptions, onConfirm: () => void | Promise<void>) => {
    setOptions(next);
    setHandler(() => onConfirm);
  };

  const close = () => {
    setOptions(null);
    setHandler(null);
  };

  const dialog = options ? (
    <div className="confirm-layer" role="alertdialog" aria-modal="true" aria-label={options.title}>
      <button type="button" className="confirm-backdrop" aria-label="关闭" onClick={close} />
      <section className="confirm-card">
        <h2>{options.title}</h2>
        {options.detail ? <p>{options.detail}</p> : null}
        <footer className="confirm-actions">
          <button type="button" onClick={close}>
            {options.cancelLabel ?? "取消"}
          </button>
          <button
            type="button"
            className={options.danger ? "primary-action danger-action" : "primary-action"}
            onClick={() => {
              const confirmHandler = handler;
              close();
              void confirmHandler?.();
            }}
          >
            {options.confirmLabel ?? "确认"}
          </button>
        </footer>
      </section>
    </div>
  ) : null;

  return { ask, close, dialog };
}

export function usePrompt() {
  const [options, setOptions] = useState<PromptOptions | null>(null);
  const [value, setValue] = useState("");
  const [handler, setHandler] = useState<((nextValue: string) => void | Promise<void>) | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!options) {
      return;
    }
    inputRef.current?.focus();
    inputRef.current?.select();
  }, [options]);

  const ask = (next: PromptOptions, onConfirm: (nextValue: string) => void | Promise<void>) => {
    setOptions(next);
    setValue(next.defaultValue ?? "");
    setHandler(() => onConfirm);
  };

  const close = () => {
    setOptions(null);
    setValue("");
    setHandler(null);
  };

  const canSubmit = Boolean(options?.allowEmpty || value.trim().length > 0);

  const submit = () => {
    if (!options || !canSubmit) {
      return;
    }
    const nextValue = options.allowEmpty ? value.trim() : value.trim();
    const confirmHandler = handler;
    close();
    void confirmHandler?.(nextValue);
  };

  const dialog = options ? (
    <div
      className="confirm-layer"
      role="dialog"
      aria-modal="true"
      aria-label={options.title}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          close();
        }
      }}
    >
      <button type="button" className="confirm-backdrop" aria-label="关闭" onClick={close} />
      <section className="confirm-card">
        <h2>{options.title}</h2>
        {options.detail ? <p>{options.detail}</p> : null}
        <input
          ref={inputRef}
          className="confirm-input"
          type="text"
          aria-label={options.title}
          value={value}
          placeholder={options.placeholder}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              submit();
            }
          }}
        />
        <footer className="confirm-actions">
          <button type="button" onClick={close}>
            {options.cancelLabel ?? "取消"}
          </button>
          <button type="button" className="primary-action" disabled={!canSubmit} onClick={submit}>
            {options.confirmLabel ?? "确认"}
          </button>
        </footer>
      </section>
    </div>
  ) : null;

  return { ask, close, dialog };
}
