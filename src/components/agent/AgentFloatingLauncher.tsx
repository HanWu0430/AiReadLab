import { Loader2, Sparkles } from "lucide-react";

type AgentFloatingLauncherProps = {
  open: boolean;
  streaming: boolean;
  pendingActionCount: number;
  onToggle: () => void;
};

export function AgentFloatingLauncher({
  open,
  streaming,
  pendingActionCount,
  onToggle
}: AgentFloatingLauncherProps) {
  if (open) {
    return null;
  }
  return (
    <button
      type="button"
      className={`agent-fab${streaming ? " streaming" : ""}`}
      onClick={onToggle}
      title="打开 AI 研究助手 (Ctrl/Cmd + J)"
      aria-label="打开 AI 研究助手"
      data-testid="agent-floating-launcher"
    >
      <span className="agent-fab-icon">
        {streaming ? <Loader2 size={17} className="spin" /> : <Sparkles size={17} />}
      </span>
      <span className="agent-fab-label">AI 助手</span>
      <kbd className="agent-fab-kbd">⌘J</kbd>
      {pendingActionCount > 0 && (
        <span className="agent-fab-badge" title={`${pendingActionCount} 条待确认操作`}>
          {pendingActionCount}
        </span>
      )}
    </button>
  );
}
