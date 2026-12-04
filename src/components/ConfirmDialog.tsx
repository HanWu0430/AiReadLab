import { useState } from "react";

// Tauri 的 WKWebView / WebView2 不实现 window.confirm，直接在桌面端静默失败，
// 因此所有确认动作统一走这个应用内确认对话框。

export type ConfirmOptions = {
  title: string;
  detail?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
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
