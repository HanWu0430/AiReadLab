import { useState } from "react";
import { Link2, Loader2 } from "lucide-react";

export function LinkImportDialog({ busy, onClose, onSubmit }: { busy: boolean; onClose: () => void; onSubmit: (value: string) => void }) {
  const [value, setValue] = useState("");
  const trimmed = value.trim();

  function submit() {
    if (!trimmed) {
      return;
    }
    onSubmit(trimmed);
  }

  return (
    <div className="modal-backdrop">
      <div className="link-import-modal">
        <header>
          <h2>通过链接导入</h2>
          <button onClick={onClose} disabled={busy}>关闭</button>
        </header>
        <label>
          DOI、arXiv ID 或论文链接
          <textarea
            autoFocus
            value={value}
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => {
              if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
                submit();
              }
            }}
            placeholder="10.48550/arXiv.2103.14030&#10;https://arxiv.org/abs/2103.14030&#10;https://doi.org/10.xxxx/example"
          />
        </label>
        <div className="link-import-examples">
          <span>支持 DOI</span>
          <span>支持 arXiv</span>
          <span>自动去重</span>
        </div>
        <footer>
          <button onClick={onClose} disabled={busy}>取消</button>
          <button className="primary-action" onClick={submit} disabled={busy || !trimmed}>
            {busy ? <Loader2 className="spin" size={15} /> : <Link2 size={15} />}
            导入并打开
          </button>
        </footer>
      </div>
    </div>
  );
}
