import {
  AlertCircle,
  BookOpen,
  Brain,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Loader2,
  Search,
  Sparkles,
  Table2,
  Wrench,
  XCircle
} from "lucide-react";
import { useState } from "react";
import type { AgentCitation, AgentMessage, PaperTableSummary } from "../../types";
import { MarkdownContent } from "../MarkdownContent";
import { AgentActionCard } from "./AgentActionCard";

type AgentMessageListProps = {
  messages: AgentMessage[];
  statusText: string;
  activeStreaming?: boolean;
  actionBusyId: string | null;
  onCitationClick: (citation: AgentCitation) => void;
  onConfirmAction: (proposalId: string) => void;
  onRejectAction: (proposalId: string) => void;
  onOpenPapertable?: (table: PaperTableSummary) => void;
  onSelectSuggestion?: (prompt: string) => void;
};

function ThinkingBlock({
  reasoning,
  isThinking
}: {
  reasoning?: string;
  isThinking: boolean;
}) {
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const trimmed = (reasoning || "").trim();
  if (!trimmed && !isThinking) {
    return null;
  }
  const expanded = manualExpanded ?? isThinking;

  return (
    <div className={`agent-thinking-block${isThinking ? " is-thinking" : ""}`}>
      <button
        type="button"
        className="agent-thinking-toggle"
        aria-expanded={expanded}
        onClick={() => setManualExpanded((prev) => !(prev ?? isThinking))}
      >
        {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        {isThinking ? <Loader2 size={12} className="spin" /> : <Brain size={12} />}
        <span className="agent-thinking-label">
          {isThinking ? "正在深度思考..." : "深度思考过程"}
        </span>
        {!isThinking && trimmed && (
          <span className="agent-thinking-meta">{trimmed.length} 字</span>
        )}
      </button>
      {expanded && trimmed && (
        <div className="agent-thinking-body" aria-label="模型思考过程">
          {trimmed}
        </div>
      )}
    </div>
  );
}

function ToolTimeline({ message, activeStreaming = true }: { message: AgentMessage; activeStreaming?: boolean }) {
  const isMessageActive = activeStreaming && message.status === "streaming";
  const hasRunning = isMessageActive && message.toolCalls.some((t) => t.status === "running");
  const [manualExpanded, setManualExpanded] = useState<boolean | null>(null);
  const expanded = manualExpanded ?? hasRunning;

  if (message.toolCalls.length === 0) {
    return null;
  }

  return (
    <div className={`agent-tool-timeline${hasRunning ? " is-running" : ""}`}>
      <button
        type="button"
        className="agent-tool-timeline-toggle"
        onClick={() => setManualExpanded((prev) => !(prev ?? hasRunning))}
      >
        {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        {hasRunning ? <Loader2 size={12} className="spin" /> : <Wrench size={12} />}
        <span className="agent-tool-timeline-label">
          {hasRunning
            ? `正在调用工具（${message.toolCalls.length} 步）...`
            : `已执行 ${message.toolCalls.length} 个工具步骤`}
        </span>
      </button>
      {expanded && (
        <ul className="agent-tool-call-list">
          {message.toolCalls.map((tc) => {
            const effectiveStatus = tc.status === "running" && !isMessageActive ? "cancelled" : tc.status;
            const summaryText = tc.resultSummary || (effectiveStatus === "cancelled" ? "已手动停止" : undefined);
            return (
              <li key={tc.callId} className={`agent-tool-call-item status-${effectiveStatus}`}>
                <span className="agent-tool-call-icon">
                  {effectiveStatus === "running" ? (
                    <Loader2 size={12} className="spin" />
                  ) : effectiveStatus === "error" || effectiveStatus === "cancelled" ? (
                    <XCircle size={12} />
                  ) : (
                    <CheckCircle2 size={12} />
                  )}
                </span>
                <span className="agent-tool-call-body">
                  <strong>{tc.label || tc.toolName}</strong>
                  {summaryText && <small>{summaryText}</small>}
                </span>
                {typeof tc.durationMs === "number" && (
                  <span className="agent-tool-call-ms">{tc.durationMs}ms</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function CopyMessageButton({ content }: { content: string }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Ignore clipboard failures in restricted environments
    }
  }

  return (
    <button
      type="button"
      className="agent-copy-btn"
      onClick={() => void handleCopy()}
      title="复制 Markdown 回复"
    >
      {copied ? <Check size={12} /> : <Copy size={12} />}
      <span>{copied ? "已复制" : "复制"}</span>
    </button>
  );
}

export function AgentMessageList({
  messages,
  statusText,
  activeStreaming = true,
  actionBusyId,
  onCitationClick,
  onConfirmAction,
  onRejectAction,
  onOpenPapertable,
  onSelectSuggestion
}: AgentMessageListProps) {
  return (
    <div className="agent-message-list" role="log" aria-live="polite">
      {messages.map((msg) => {
        const isUser = msg.role === "user";
        const isStreaming = activeStreaming && msg.status === "streaming";
        const isCancelled = msg.status === "cancelled" || (!activeStreaming && !isUser && msg.status === "streaming");
        const hasRunningTool = isStreaming && msg.toolCalls.some((t) => t.status === "running");
        const isThinkingPhase = Boolean(
          !isUser &&
          isStreaming &&
          !msg.content &&
          !hasRunningTool &&
          (msg.reasoning || "").trim().length > 0
        );
        return (
          <article
            key={String(msg.id)}
            className={`agent-message ${isUser ? "role-user" : "role-assistant"} status-${isCancelled ? "cancelled" : msg.status}`}
          >
            {!isUser && (msg.activeSkillId || msg.model) && (
              <div className="agent-message-meta">
                {msg.activeSkillId && (
                  <span className="agent-skill-badge">
                    <Sparkles size={11} />
                    {msg.activeSkillName || msg.activeSkillId}
                  </span>
                )}
                {msg.model && <span className="agent-model-badge">{msg.model}</span>}
              </div>
            )}

            {isUser && (msg.context?.pageNumber || msg.context?.selectedText) && (
              <div className="agent-user-context-pills">
                {msg.context.pageNumber && <span>第 {msg.context.pageNumber} 页</span>}
                {msg.context.selectedText && (
                  <span title={msg.context.selectedText}>
                    引用划词（{msg.context.selectedText.length} 字）
                  </span>
                )}
              </div>
            )}

            {!isUser && <ThinkingBlock reasoning={msg.reasoning} isThinking={isThinkingPhase} />}
            {!isUser && <ToolTimeline message={msg} activeStreaming={activeStreaming} />}

            {isStreaming && !msg.content && !isThinkingPhase && (
              <div className="agent-streaming-status">
                <Loader2 size={14} className="spin" />
                <span>{statusText || "正在思考并调用工具..."}</span>
              </div>
            )}

            {msg.content && (
              <div className="agent-message-content">
                {isUser ? (
                  <p className="agent-user-text">{msg.content}</p>
                ) : (
                  <div className="markdown-preview compact">
                    <MarkdownContent
                      content={msg.content}
                      renderCitation={(indices, key) => {
                        const matches = indices.flatMap((index) => {
                          const position = index - 1;
                          const citation = msg.citations.find((item, citationIndex) => (item.index ?? citationIndex + 1) === index);
                          return citation ? [{ citation, index, position }] : [];
                        });
                        if (matches.length === 0) return null;
                        return (
                          <span key={key} className="agent-inline-citations">
                            {matches.map(({ citation, index, position }, matchIndex) => (
                              <span key={`${citation.chunkId ?? citation.paperId ?? "source"}-${position}`}>
                                {matchIndex > 0 && <span aria-hidden="true">, </span>}
                                <button
                                  type="button"
                                  className="agent-inline-citation"
                                  aria-label={`跳转到引用 [${index}]${citation.paperTitle ? ` ${citation.paperTitle}` : ""}${citation.pageNumber ? ` 第 ${citation.pageNumber} 页` : ""}`}
                                  title={citation.snippet || citation.paperTitle || citation.title || "打开引用来源"}
                                  onClick={() => onCitationClick(citation)}
                                >
                                  [{index}]
                                </button>
                              </span>
                            ))}
                          </span>
                        );
                      }}
                    />
                  </div>
                )}
              </div>
            )}

            {isCancelled && (
              <div className="agent-status-note">已手动停止本次生成。</div>
            )}

            {msg.error && (
              <div className="agent-error-box">
                <AlertCircle size={14} />
                <span>{msg.error}</span>
              </div>
            )}

            {!isUser && msg.actions.length > 0 && (
              <div className="agent-actions-stack">
                {msg.actions.map((action) => (
                  <AgentActionCard
                    key={action.id}
                    action={action}
                    busy={actionBusyId === action.id}
                    onConfirm={onConfirmAction}
                    onReject={onRejectAction}
                  />
                ))}
              </div>
            )}

            {!isUser && (msg.papertables?.length ?? 0) > 0 && (
              <div className="agent-papertable-cards">
                {msg.papertables?.map((pt) => (
                  <button
                    key={pt.id}
                    type="button"
                    className="agent-papertable-card"
                    onClick={() => onOpenPapertable?.(pt)}
                    title={`打开文献表 ${pt.name}`}
                  >
                    <span className="agent-papertable-card-icon">
                      <Table2 size={16} />
                    </span>
                    <span className="agent-papertable-card-body">
                      <strong>{pt.name}</strong>
                      <small>Papertable · {pt.rowCount} 篇文献</small>
                    </span>
                    <ChevronRight size={15} className="agent-papertable-card-arrow" />
                  </button>
                ))}
              </div>
            )}

            {!isUser && !isStreaming && (msg.suggestions?.length ?? 0) > 0 && onSelectSuggestion && (
              <div className="agent-suggestions-list">
                {msg.suggestions?.map((suggestion) => (
                  <button
                    key={suggestion}
                    type="button"
                    className="agent-suggestion-chip"
                    onClick={() => onSelectSuggestion(suggestion)}
                  >
                    <Search size={12} />
                    <span>{suggestion}</span>
                    <ChevronRight size={13} />
                  </button>
                ))}
              </div>
            )}

            {!isUser && msg.citations.length > 0 && (
              <div className="agent-citations-bar">
                <span className="agent-citations-label">
                  <BookOpen size={12} />
                  引用证据
                </span>
                <div className="agent-citations-pills">
                  {msg.citations.map((cit, idx) => (
                    <details key={`${cit.paperId ?? "p"}-${cit.pageNumber ?? "pg"}-${cit.chunkId ?? idx}`} className="agent-citation-item">
                      <summary className="agent-citation-pill">
                        <strong>[{cit.index ?? idx + 1}]</strong>
                        <span>
                          {cit.paperTitle ? `${cit.paperTitle.slice(0, 22)}${cit.paperTitle.length > 22 ? "…" : ""}` : cit.title || "来源"}
                          {cit.pageNumber ? ` · P${cit.pageNumber}` : ""}
                        </span>
                        <ChevronDown size={12} className="agent-citation-chevron" aria-hidden="true" />
                      </summary>
                      {cit.snippet && (
                        <div className="agent-citation-preview">
                          <p>{cit.snippet}</p>
                          <button type="button" onClick={() => onCitationClick(cit)}>
                            <BookOpen size={12} /> 跳转到原文
                          </button>
                        </div>
                      )}
                      {!cit.snippet && (
                        <button type="button" className="agent-citation-open" onClick={() => onCitationClick(cit)}>
                          <BookOpen size={12} /> 打开来源
                        </button>
                      )}
                    </details>
                  ))}
                </div>
              </div>
            )}

            {!isUser && !isStreaming && msg.content && (
              <div className="agent-message-footer-actions">
                <CopyMessageButton content={msg.content} />
              </div>
            )}
          </article>
        );
      })}
    </div>
  );
}
