import { CheckCircle2, FileCode2, Loader2, ShieldAlert, XCircle, Zap } from "lucide-react";
import type { AgentActionProposal } from "../../types";

type AgentActionCardProps = {
  action: AgentActionProposal;
  busy: boolean;
  onConfirm: (proposalId: string) => void;
  onReject: (proposalId: string) => void;
};

function actionTypeLabel(actionType: string): string {
  switch (actionType) {
    case "save_annotation":
      return "保存批注";
    case "edit_report_draft":
      return "写入报告草稿";
    case "update_paper_meta":
      return "更新标签/状态";
    case "import_discovery_candidate":
      return "导入外部论文";
    case "save_topic_synthesis":
      return "沉淀研究综述";
    case "add_papers_to_topic":
      return "归入研究主题";
    case "skill_script":
      return "自定义 Skill 脚本";
    default:
      return actionType;
  }
}

export function AgentActionCard({ action, busy, onConfirm, onReject }: AgentActionCardProps) {
  const isPending = action.status === "pending";
  const isApplied = action.status === "applied";
  const isRejected = action.status === "rejected";
  const isFailed = action.status === "failed";
  const isScript = action.actionType === "skill_script";
  const isAuto = action.executionMode === "auto";

  const resultSummary =
    typeof action.result?.summary === "string" ? action.result.summary : "";
  const previewContent =
    typeof action.payload?.content === "string"
      ? action.payload.content
      : typeof action.payload?.text === "string"
        ? action.payload.text
        : "";
  const scriptOutput =
    isScript && isApplied && action.result?.output
      ? JSON.stringify(action.result.output, null, 2).slice(0, 800)
      : "";

  return (
    <div
      className={`agent-action-card status-${action.status}${isScript ? " is-script" : ""}`}
      data-testid={`agent-action-card-${action.id}`}
    >
      <div className="agent-action-header">
        <span className="agent-action-tag">
          {isScript ? <FileCode2 size={13} /> : isAuto ? <Zap size={13} /> : <ShieldAlert size={13} />}
          {actionTypeLabel(action.actionType)}
        </span>
        <span className={`agent-action-status status-${action.status}`}>
          {isPending && "待确认"}
          {isApplied && (isAuto ? "已自动执行" : "已确认执行")}
          {isRejected && "已忽略"}
          {isFailed && "执行失败"}
        </span>
      </div>

      <strong className="agent-action-title">{action.title}</strong>
      {action.summary && <p className="agent-action-summary">{action.summary}</p>}

      {previewContent && (
        <pre className="agent-action-preview">{previewContent.slice(0, 420)}{previewContent.length > 420 ? "\n..." : ""}</pre>
      )}

      {isScript && isPending && (
        <pre className="agent-action-preview">
          {`脚本: ${String(action.payload?.entry || "")}\n参数: ${JSON.stringify(action.payload?.arguments ?? {}, null, 2).slice(0, 320)}`}
        </pre>
      )}

      {resultSummary && isApplied && (
        <div className="agent-action-result">
          <CheckCircle2 size={13} />
          <span>{resultSummary}</span>
        </div>
      )}

      {scriptOutput && (
        <details className="agent-action-output">
          <summary>查看脚本返回结果</summary>
          <pre>{scriptOutput}</pre>
        </details>
      )}

      {isFailed && action.error && (
        <div className="agent-action-error">
          <XCircle size={13} />
          <span>{action.error}</span>
        </div>
      )}

      {isPending && (
        <div className="agent-action-buttons">
          <button
            type="button"
            className="primary-action"
            disabled={busy}
            onClick={() => onConfirm(action.id)}
          >
            {busy ? <Loader2 size={13} className="spin" /> : <CheckCircle2 size={13} />}
            确认执行
          </button>
          <button type="button" disabled={busy} onClick={() => onReject(action.id)}>
            忽略
          </button>
        </div>
      )}
    </div>
  );
}
