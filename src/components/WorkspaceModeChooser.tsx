import { BookOpen, Database, Loader2 } from "lucide-react";
import type { WorkspaceMode } from "../types";

export function WorkspaceModeChooser({
  saving,
  onSelect
}: {
  saving: boolean;
  onSelect: (mode: WorkspaceMode) => void;
}) {
  return (
    <div className="workspace-mode-layer" role="dialog" aria-modal="true" aria-label="选择工作模式">
      <section className="workspace-mode-card">
        <div className="workspace-mode-heading">
          <span>首次设置</span>
          <h1>选择你的工作模式</h1>
          <p>两种模式共用同一套论文和阅读数据，之后可以随时在设置中切换。</p>
        </div>
        <div className="workspace-mode-options">
          <button type="button" className="workspace-mode-option recommended" disabled={saving} onClick={() => onSelect("reading")}>
            <BookOpen size={22} />
            <strong>基础阅读</strong>
            <span>论文发现、文献管理、PDF 阅读、批注翻译、单篇问答和阅读报告。</span>
            <small>推荐首次使用</small>
          </button>
          <button type="button" className="workspace-mode-option" disabled={saving} onClick={() => onSelect("knowledge")}>
            <Database size={22} />
            <strong>知识库研究</strong>
            <span>额外启用知识块、Embedding、跨文献检索、全库问答和研究主题。</span>
            <small>适合需要 RAG 研究工作流的用户</small>
          </button>
        </div>
        {saving && <div className="workspace-mode-saving"><Loader2 className="spin" size={16} />正在保存模式</div>}
      </section>
    </div>
  );
}
