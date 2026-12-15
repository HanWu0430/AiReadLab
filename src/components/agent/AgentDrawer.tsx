import {
  AlertTriangle,
  Cpu,
  History,
  Loader2,
  PanelLeftClose,
  PanelRightClose,
  Pin,
  PinOff,
  Plus,
  Send,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  X
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { agentApi } from "../../lib/agent-api";
import type {
  AgentActionProposal,
  AgentApprovalMode,
  AgentCitation,
  AgentEphemeralContext,
  AgentMessage,
  AgentScopeType,
  AgentSession,
  AgentSettings,
  AgentSkill,
  SelectableModelsCatalog
} from "../../types";
import { AgentMessageList } from "./AgentMessageList";
import { SkillManagerDialog } from "./SkillManagerDialog";
import type {
  ActiveWorkspaceScope,
  AgentAskRequest,
  LiveLibraryContext,
  LiveReaderContext
} from "./WorkspaceAgentContext";

type AgentDrawerProps = {
  open: boolean;
  docked: boolean;
  dockSide?: "left" | "right";
  width: number;
  knowledgeModeEnabled: boolean;
  activeScope: ActiveWorkspaceScope;
  liveReaderContext: LiveReaderContext | null;
  liveLibraryContext?: LiveLibraryContext | null;
  askRequest: AgentAskRequest | null;
  onClose: () => void;
  onToggleDocked: () => void;
  onResizeWidth: (width: number) => void;
  onStreamingChange: (streaming: boolean) => void;
  onPendingActionsChange: (count: number) => void;
  onCitationClick: (citation: AgentCitation) => void;
  onActionApplied: (action: AgentActionProposal) => void;
  onOpenPapertable?: (sessionId: string, tableId: string) => void;
  setMessage: (msg: string) => void;
};

const SCOPE_LABELS: Record<AgentScopeType, string> = {
  paper: "单篇论文",
  topic: "研究主题",
  library: "文献库",
  global: "全局助手"
};

function matchesScope(session: AgentSession, scope: ActiveWorkspaceScope): boolean {
  if (session.scopeType !== scope.scopeType) {
    return false;
  }
  if (scope.scopeType === "paper" || scope.scopeType === "topic") {
    return (session.scopeId ?? null) === (scope.scopeId ?? null);
  }
  return true;
}

export function AgentDrawer({
  open,
  docked,
  dockSide = "right",
  width,
  knowledgeModeEnabled,
  activeScope,
  liveReaderContext,
  liveLibraryContext,
  askRequest,
  onClose,
  onToggleDocked,
  onResizeWidth,
  onStreamingChange,
  onPendingActionsChange,
  onCitationClick,
  onActionApplied,
  onOpenPapertable,
  setMessage
}: AgentDrawerProps) {
  const [sessions, setSessions] = useState<AgentSession[]>([]);
  const [sessionFilter, setSessionFilter] = useState<"current" | "all">("current");
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [skills, setSkills] = useState<AgentSkill[]>([]);
  const [agentSettings, setAgentSettings] = useState<AgentSettings | null>(null);
  const [modelsCatalog, setModelsCatalog] = useState<SelectableModelsCatalog | null>(null);
  const [modelSelection, setModelSelection] = useState<string>("auto");
  const [input, setInput] = useState("");
  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(null);
  const [attachPage, setAttachPage] = useState(true);
  const [attachedSelection, setAttachedSelection] = useState<string>("");
  const [streaming, setStreaming] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [loading, setLoading] = useState(false);
  const [drawerError, setDrawerError] = useState("");
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);
  const [skillManagerOpen, setSkillManagerOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const handledAskIdRef = useRef<number | null>(null);
  const draggingRef = useRef(false);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) ?? null,
    [sessions, activeSessionId]
  );

  const effectiveScope: ActiveWorkspaceScope = useMemo(() => {
    if (activeSession) {
      return {
        scopeType: activeSession.scopeType,
        scopeId: activeSession.scopeId ?? null,
        scopeLabel: activeSession.scopeLabel
      };
    }
    return activeScope;
  }, [activeSession, activeScope]);

  const effectiveApprovalMode: AgentApprovalMode = useMemo(() => {
    if (activeSession) {
      return activeSession.effectiveApprovalMode;
    }
    return agentSettings?.approvalMode ?? "confirm";
  }, [activeSession, agentSettings]);

  const scopeMismatch = Boolean(
    activeSession && !matchesScope(activeSession, activeScope) && messages.length > 0
  );

  const visibleSessions = useMemo(() => {
    if (sessionFilter === "all") {
      return sessions;
    }
    return sessions.filter((s) => matchesScope(s, activeScope));
  }, [sessions, sessionFilter, activeScope]);

  const eligibleSkills = useMemo(() => {
    return skills.filter((s) => {
      if (!s.enabled || s.validationErrors.length > 0) return false;
      if (s.requiresKnowledgeMode && !knowledgeModeEnabled) return false;
      if (s.hasCode && s.trustStatus !== "trusted") return false;
      return s.scopes.includes(effectiveScope.scopeType);
    });
  }, [skills, knowledgeModeEnabled, effectiveScope.scopeType]);

  const quickSkills = useMemo(
    () => eligibleSkills.filter((s) => s.quickAction).slice(0, 4),
    [eligibleSkills]
  );

  const slashSuggestions = useMemo(() => {
    const trimmed = input.trimStart();
    if (!trimmed.startsWith("/") || trimmed.includes(" ")) {
      return [];
    }
    const prefix = trimmed.toLowerCase();
    return eligibleSkills.filter(
      (s) =>
        (s.slash && s.slash.toLowerCase().startsWith(prefix)) ||
        `/${s.id.toLowerCase()}`.startsWith(prefix) ||
        s.name.toLowerCase().includes(prefix.slice(1))
    );
  }, [input, eligibleSkills]);

  useEffect(() => {
    onStreamingChange(streaming);
  }, [streaming, onStreamingChange]);

  useEffect(() => {
    const count = sessions.reduce((acc, s) => acc + (s.pendingActionCount || 0), 0);
    onPendingActionsChange(count);
  }, [sessions, onPendingActionsChange]);

  // Sync live PDF selection text into attachable pill when reader selection changes
  useEffect(() => {
    if (liveReaderContext?.selectedText?.trim()) {
      setAttachedSelection(liveReaderContext.selectedText.trim());
    }
  }, [liveReaderContext?.selectedText]);

  async function refreshAllData(preferredSessionId?: string | null) {
    setLoading(true);
    setDrawerError("");
    try {
      const [sessRes, skillRes, settingsRes, catalogRes] = await Promise.all([
        agentApi.listSessions({ limit: 80 }),
        agentApi.listSkills({ includeDisabled: true }),
        agentApi.getSettings(),
        agentApi.listSelectableModels().catch(() => null)
      ]);
      setSessions(sessRes.items);
      setSkills(skillRes.items);
      setAgentSettings(settingsRes);
      if (catalogRes) {
        setModelsCatalog(catalogRes);
      }

      const targetId =
        preferredSessionId !== undefined
          ? preferredSessionId
          : activeSessionId && sessRes.items.some((s) => s.id === activeSessionId)
            ? activeSessionId
            : sessRes.items.find((s) => matchesScope(s, activeScope))?.id ?? null;

      if (targetId) {
        await selectSession(targetId);
      } else {
        setActiveSessionId(null);
        setMessages([]);
      }
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    } finally {
      setLoading(false);
    }
  }

  async function refreshSkillsOnly() {
    try {
      const res = await agentApi.listSkills({ includeDisabled: true });
      setSkills(res.items);
    } catch {
      // Ignore silent refresh errors
    }
  }

  async function selectSession(sessionId: string) {
    setActiveSessionId(sessionId);
    setDrawerError("");
    try {
      const res = await agentApi.getSessionMessages(sessionId);
      setMessages(res.messages);
      setModelSelection(res.session.modelOverride || "auto");
      setSessions((prev) => prev.map((s) => (s.id === res.session.id ? res.session : s)));
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    }
  }

  async function createNewSessionForScope(scope: ActiveWorkspaceScope = activeScope): Promise<AgentSession | null> {
    setDrawerError("");
    try {
      const created = await agentApi.createSession({
        scopeType: scope.scopeType,
        scopeId: scope.scopeId ?? null,
        modelOverride: modelSelection
      });
      if (!created?.id) {
        return null;
      }
      setSessions((prev) => [created, ...prev]);
      setActiveSessionId(created.id);
      setMessages([]);
      setSelectedSkillId(null);
      setSessionsOpen(false);
      return created;
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
      return null;
    }
  }

  async function handleDeleteSession(sessionId: string) {
    try {
      await agentApi.deleteSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (activeSessionId === sessionId) {
        setActiveSessionId(null);
        setMessages([]);
      }
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    }
  }

  async function handleApprovalModeChange(mode: AgentApprovalMode) {
    setDrawerError("");
    try {
      if (activeSession) {
        const updated = await agentApi.updateSession(activeSession.id, { approvalMode: mode });
        setSessions((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      }
      const updatedSettings = await agentApi.saveSettings({ approvalMode: mode });
      setAgentSettings(updatedSettings);
      const label =
        mode === "confirm"
          ? "每次确认（默认）"
          : mode === "auto_write"
            ? "自动执行内置写入"
            : "完全自动（含已信任 Skill 脚本）";
      setMessage(`Agent 执行模式已切换为：${label}`);
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    }
  }

  async function handleModelSelectionChange(nextSelection: string) {
    setModelSelection(nextSelection);
    if (activeSession) {
      try {
        const updated = await agentApi.updateSession(activeSession.id, { modelOverride: nextSelection });
        setSessions((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      } catch (error) {
        setDrawerError(error instanceof Error ? error.message : String(error));
      }
    }
  }

  // Lazy load when drawer opens
  useEffect(() => {
    if (open) {
      void refreshAllData();
    }
  }, [open, knowledgeModeEnabled]);

  // If drawer is open with an empty/unset session and user switches workspace scope, follow automatically
  useEffect(() => {
    if (!open || streaming) return;
    if (!activeSession || messages.length === 0) {
      const matched = sessions.find((s) => matchesScope(s, activeScope));
      if (matched && matched.id !== activeSessionId) {
        void selectSession(matched.id);
      } else if (!matched && activeSession && !matchesScope(activeSession, activeScope)) {
        setActiveSessionId(null);
        setMessages([]);
      }
    }
  }, [activeScope.scopeType, activeScope.scopeId, open]);

  // Handle "问助手" trigger from PDF selection bar
  useEffect(() => {
    if (!askRequest || askRequest.id === handledAskIdRef.current) {
      return;
    }
    handledAskIdRef.current = askRequest.id;
    if (askRequest.selectedText) {
      setAttachedSelection(askRequest.selectedText);
    }
    if (askRequest.prompt) {
      setInput(askRequest.prompt);
    }
    if (askRequest.skillId) {
      setSelectedSkillId(askRequest.skillId);
    }
    if (askRequest.paperId) {
      const targetScope: ActiveWorkspaceScope = {
        scopeType: "paper",
        scopeId: askRequest.paperId,
        scopeLabel: askRequest.paperTitle || `论文 #${askRequest.paperId}`
      };
      const matched = sessions.find((s) => matchesScope(s, targetScope));
      if (matched) {
        void selectSession(matched.id);
      } else {
        setActiveSessionId(null);
        setMessages([]);
      }
    }
    window.setTimeout(() => inputRef.current?.focus(), 60);
  }, [askRequest, sessions]);

  // Auto scroll to bottom while streaming or when messages update
  useEffect(() => {
    if (open) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages.length, streaming, open]);

  async function handleSend(overrideInput?: string, overrideSkillId?: string | null) {
    const text = (overrideInput ?? input).trim();
    if (!text || streaming) {
      return;
    }
    setDrawerError("");

    let sessionId = activeSessionId;
    if (!sessionId) {
      const created = await createNewSessionForScope(activeScope);
      if (!created) {
        return;
      }
      sessionId = created.id;
    }

    const useSkillId = overrideSkillId !== undefined ? overrideSkillId : selectedSkillId;
    const epCtx: AgentEphemeralContext = {};
    if (liveReaderContext) {
      epCtx.paperId = liveReaderContext.paperId;
      epCtx.fileId = liveReaderContext.fileId ?? undefined;
      if (attachPage && liveReaderContext.pageNumber) {
        epCtx.pageNumber = liveReaderContext.pageNumber;
      }
      if (liveReaderContext.activeReportKind) {
        epCtx.activeReportKind = liveReaderContext.activeReportKind;
      }
    }
    if (attachedSelection.trim()) {
      epCtx.selectedText = attachedSelection.trim();
    }
    if (activeScope.scopeType === "topic" && activeScope.scopeId) {
      epCtx.topicId = activeScope.scopeId;
    }
    if (liveLibraryContext) {
      if (liveLibraryContext.collectionFilter?.trim()) {
        epCtx.collectionFilter = liveLibraryContext.collectionFilter.trim();
      }
      if (liveLibraryContext.tagFilter?.trim()) {
        epCtx.tagFilter = liveLibraryContext.tagFilter.trim();
      }
      if (liveLibraryContext.query?.trim()) {
        epCtx.libraryQuery = liveLibraryContext.query.trim();
      }
    }

    const tempTurnId = `local-${Date.now()}`;
    const nowIso = new Date().toISOString();
    const userMsg: AgentMessage = {
      id: `user-${tempTurnId}`,
      sessionId,
      turnId: tempTurnId,
      role: "user",
      content: text,
      activeSkillId: useSkillId,
      context: epCtx,
      citations: [],
      status: "completed",
      toolCalls: [],
      actions: [],
      createdAt: nowIso
    };
    const asstMsgId = `asst-${tempTurnId}`;
    const assistantPlaceholder: AgentMessage = {
      id: asstMsgId,
      sessionId,
      turnId: tempTurnId,
      role: "assistant",
      content: "",
      activeSkillId: useSkillId,
      citations: [],
      status: "streaming",
      toolCalls: [],
      actions: [],
      createdAt: nowIso
    };

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    setInput("");
    setAttachedSelection("");
    setSelectedSkillId(null);
    setStreaming(true);
    setStatusText("正在连接模型...");

    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (updater: (msg: AgentMessage) => AgentMessage) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === asstMsgId || m.turnId === tempTurnId && m.role === "assistant" ? updater(m) : m))
      );
    };

    try {
      await agentApi.streamTurn(
        sessionId,
        {
          input: text,
          skillId: useSkillId,
          modelSelection,
          ephemeralContext: epCtx
        },
        (evt) => {
          if (evt.event === "turn_start") {
            updateAssistant((m) => ({ ...m, turnId: evt.data.turnId }));
          } else if (evt.event === "model_selected") {
            updateAssistant((m) => ({
              ...m,
              provider: evt.data.providerName,
              model: evt.data.model
            }));
            setStatusText(
              evt.data.isFallback
                ? `已回退至备用模型：${evt.data.providerName} / ${evt.data.model}`
                : `${evt.data.providerName} / ${evt.data.model} · ${evt.data.reason}`
            );
          } else if (evt.event === "status") {
            setStatusText(evt.data.text);
          } else if (evt.event === "skill_activated") {
            updateAssistant((m) => ({
              ...m,
              activeSkillId: evt.data.skillId,
              activeSkillName: evt.data.name
            }));
          } else if (evt.event === "tool_call_start") {
            setStatusText(`正在执行：${evt.data.label || evt.data.toolName}...`);
            updateAssistant((m) => ({
              ...m,
              toolCalls: [
                ...m.toolCalls,
                {
                  callId: evt.data.callId,
                  toolName: evt.data.toolName,
                  label: evt.data.label,
                  arguments: evt.data.arguments,
                  status: "running"
                }
              ]
            }));
          } else if (evt.event === "tool_call_end") {
            updateAssistant((m) => ({
              ...m,
              toolCalls: m.toolCalls.map((tc) =>
                tc.callId === evt.data.callId
                  ? {
                      ...tc,
                      status: evt.data.status,
                      resultSummary: evt.data.summary,
                      durationMs: evt.data.durationMs
                    }
                  : tc
              )
            }));
          } else if (evt.event === "citation") {
            updateAssistant((m) => ({
              ...m,
              citations: [...m.citations, evt.data]
            }));
          } else if (evt.event === "action_proposal") {
            updateAssistant((m) => ({
              ...m,
              actions: [...m.actions, evt.data]
            }));
          } else if (evt.event === "action_executed") {
            updateAssistant((m) => ({
              ...m,
              actions: [...m.actions, evt.data]
            }));
            onActionApplied(evt.data);
          } else if (evt.event === "papertable_created") {
            const pt = evt.data;
            updateAssistant((m) => ({
              ...m,
              papertables: [
                ...(m.papertables ?? []).filter((item) => item.id !== pt.id),
                {
                  id: pt.id,
                  sessionId: pt.sessionId,
                  messageId: pt.messageId,
                  turnId: pt.turnId,
                  name: pt.name,
                  title: pt.title,
                  rowCount: pt.rowCount,
                  queryMeta: pt.queryMeta,
                  createdAt: pt.createdAt,
                  updatedAt: pt.updatedAt
                }
              ]
            }));
          } else if (evt.event === "papertable_updated") {
            const pt = evt.data;
            updateAssistant((m) => {
              const existing = m.papertables ?? [];
              const hasIt = existing.some((item) => item.id === pt.id);
              if (!hasIt) return m;
              return {
                ...m,
                papertables: existing.map((item) =>
                  item.id === pt.id ? { ...item, rowCount: pt.rowCount, updatedAt: pt.updatedAt } : item
                )
              };
            });
          } else if (evt.event === "suggestions") {
            updateAssistant((m) => ({
              ...m,
              suggestions: evt.data.items
            }));
          } else if (evt.event === "delta") {
            updateAssistant((m) => ({
              ...m,
              content: m.content + evt.data.text
            }));
          } else if (evt.event === "turn_done") {
            updateAssistant((m) => ({
              ...m,
              status: evt.data.status || "completed",
              provider: evt.data.provider,
              model: evt.data.model
            }));
          } else if (evt.event === "error") {
            updateAssistant((m) => ({
              ...m,
              status: "error",
              error: evt.data.message
            }));
          }
        },
        controller.signal
      );
      // Reload canonical session list & messages from SQLite so IDs & auto-titles stay synced
      const [sessRes, msgRes] = await Promise.all([
        agentApi.listSessions({ limit: 80 }),
        agentApi.getSessionMessages(sessionId)
      ]);
      setSessions(sessRes.items);
      setMessages(msgRes.messages);
    } catch (error) {
      const errMsg = error instanceof Error ? error.message : String(error);
      updateAssistant((m) => ({ ...m, status: "error", error: errMsg }));
    } finally {
      abortRef.current = null;
      setStreaming(false);
      setStatusText("");
    }
  }

  function handleStop() {
    abortRef.current?.abort();
  }

  async function handleConfirmAction(proposalId: string) {
    setActionBusyId(proposalId);
    setDrawerError("");
    try {
      const updated = await agentApi.confirmAction(proposalId);
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          actions: m.actions.map((a) => (a.id === proposalId ? updated : a))
        }))
      );
      onActionApplied(updated);
      const sessRes = await agentApi.listSessions({ limit: 80 });
      setSessions(sessRes.items);
      if (updated.status === "applied") {
        setMessage(String(updated.result?.summary || `已执行：${updated.title}`));
      } else if (updated.error) {
        setDrawerError(updated.error);
      }
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    } finally {
      setActionBusyId(null);
    }
  }

  async function handleRejectAction(proposalId: string) {
    setActionBusyId(proposalId);
    setDrawerError("");
    try {
      const updated = await agentApi.rejectAction(proposalId);
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          actions: m.actions.map((a) => (a.id === proposalId ? updated : a))
        }))
      );
      const sessRes = await agentApi.listSessions({ limit: 80 });
      setSessions(sessRes.items);
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    } finally {
      setActionBusyId(null);
    }
  }

  function startResize(event: React.MouseEvent) {
    event.preventDefault();
    draggingRef.current = true;
    const isLeftDocked = docked && dockSide === "left";
    const onMove = (moveEvent: MouseEvent) => {
      if (!draggingRef.current) return;
      const rawWidth = isLeftDocked ? moveEvent.clientX : window.innerWidth - moveEvent.clientX;
      const minW = isLeftDocked ? 300 : 380;
      const maxW = isLeftDocked ? 540 : 720;
      const nextWidth = Math.max(minW, Math.min(maxW, rawWidth));
      onResizeWidth(nextWidth);
    };
    const onUp = () => {
      draggingRef.current = false;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  if (!open) {
    return null;
  }

  const isLeftDocked = docked && dockSide === "left";

  return (
    <>
      <aside
        className={`agent-drawer${docked ? " docked" : " overlay"}${isLeftDocked ? " dock-left" : ""}`}
        style={{ width: `${isLeftDocked ? Math.max(300, Math.min(540, width)) : width}px` }}
        aria-label="AI 研究助手抽屉"
        data-testid="agent-drawer"
      >
        <div
          className="agent-drawer-resize-handle"
          onMouseDown={startResize}
          title="拖拽调整助手宽度"
        />

        <header className="agent-drawer-header">
          <div className="agent-drawer-title-group">
            <Sparkles size={16} />
            <div>
              <strong>艾瑞德 AI 助手</strong>
              <small title={effectiveScope.scopeLabel}>
                {SCOPE_LABELS[effectiveScope.scopeType]} · {effectiveScope.scopeLabel}
              </small>
            </div>
          </div>

          <div className="agent-drawer-header-actions">
            <label className="agent-approval-select" title="选择写操作与自定义脚本的执行审批模式">
              <Shield size={13} />
              <select
                aria-label="执行审批模式"
                value={effectiveApprovalMode}
                onChange={(e) => void handleApprovalModeChange(e.target.value as AgentApprovalMode)}
              >
                <option value="confirm">确认执行</option>
                <option value="auto_write">自动写入</option>
                <option value="full_auto">完全自动</option>
              </select>
            </label>
            <button
              type="button"
              className="icon-button"
              onClick={() => setSkillManagerOpen(true)}
              title="管理自定义 Skill 与代码包"
              aria-label="Skill 管理"
            >
              <SlidersHorizontal size={15} />
            </button>
            <button
              type="button"
              className={`icon-button${sessionsOpen ? " active" : ""}`}
              onClick={() => setSessionsOpen((v) => !v)}
              title="切换会话列表"
              aria-label="会话列表"
            >
              <History size={15} />
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={() => void createNewSessionForScope(activeScope)}
              title="在当前作用域新建隔离会话"
              aria-label="新建会话"
            >
              <Plus size={15} />
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={onToggleDocked}
              title={docked ? "切换为悬浮覆盖模式" : "贴边停靠（与工作区并排不遮挡）"}
              aria-label={docked ? "悬浮模式" : "停靠模式"}
            >
              {docked ? <PinOff size={15} /> : <Pin size={15} />}
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={onClose}
              title="收起助手 (Ctrl/Cmd + J)"
              aria-label="关闭助手"
            >
              {isLeftDocked ? <PanelLeftClose size={15} /> : <PanelRightClose size={15} />}
            </button>
          </div>
        </header>

        {scopeMismatch && (
          <div className="agent-scope-banner" data-testid="agent-scope-banner">
            <span>
              当前正在浏览 <strong>{SCOPE_LABELS[activeScope.scopeType]}：{activeScope.scopeLabel.slice(0, 26)}</strong>
            </span>
            <div className="agent-scope-banner-actions">
              <button
                type="button"
                onClick={() => {
                  const matched = sessions.find((s) => matchesScope(s, activeScope));
                  if (matched) {
                    void selectSession(matched.id);
                  } else {
                    void createNewSessionForScope(activeScope);
                  }
                }}
              >
                切换会话
              </button>
              <button type="button" onClick={() => void createNewSessionForScope(activeScope)}>
                新建对话
              </button>
            </div>
          </div>
        )}

        {sessionsOpen && (
          <div className="agent-sessions-panel" data-testid="agent-sessions-panel">
            <div className="agent-sessions-filter">
              <button
                type="button"
                className={sessionFilter === "current" ? "active" : ""}
                onClick={() => setSessionFilter("current")}
              >
                当前上下文 ({sessions.filter((s) => matchesScope(s, activeScope)).length})
              </button>
              <button
                type="button"
                className={sessionFilter === "all" ? "active" : ""}
                onClick={() => setSessionFilter("all")}
              >
                全部会话 ({sessions.length})
              </button>
            </div>
            <div className="agent-sessions-list">
              {visibleSessions.length === 0 ? (
                <p className="agent-sessions-empty">该作用域下暂无历史会话，点击上方 + 或直接提问创建。</p>
              ) : (
                visibleSessions.map((sess) => (
                  <div
                    key={sess.id}
                    className={`agent-session-row${sess.id === activeSessionId ? " active" : ""}`}
                  >
                    <button
                      type="button"
                      className="agent-session-select"
                      onClick={() => {
                        void selectSession(sess.id);
                        setSessionsOpen(false);
                      }}
                    >
                      <strong>{sess.title}</strong>
                      <small>
                        {SCOPE_LABELS[sess.scopeType]} · {sess.messageCount} 条消息
                        {sess.pendingActionCount > 0 ? ` · ${sess.pendingActionCount} 待确认` : ""}
                      </small>
                    </button>
                    <button
                      type="button"
                      className="icon-button danger-icon"
                      title="删除该会话"
                      aria-label={`删除会话 ${sess.title}`}
                      onClick={() => void handleDeleteSession(sess.id)}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {drawerError && (
          <div className="agent-error-box agent-drawer-error">
            <AlertTriangle size={14} />
            <span>{drawerError}</span>
          </div>
        )}

        <div className="agent-drawer-body">
          {loading && messages.length === 0 ? (
            <div className="agent-empty-state">
              <Loader2 size={20} className="spin" />
              <span>正在加载对话会话...</span>
            </div>
          ) : messages.length === 0 ? (
            <div className="agent-empty-state">
              <Sparkles size={24} />
              <h3>围绕「{effectiveScope.scopeLabel}」开始对话</h3>
              <p>
                助手会按需调用论文大纲、逐页正文、批注、知识库检索与 Skill 工具作答，所有会话按作用域独立隔离。
              </p>
              {quickSkills.length > 0 && (
                <div className="agent-empty-skills">
                  {quickSkills.map((skill) => (
                    <button
                      key={skill.id}
                      type="button"
                      className="agent-quick-skill-card"
                      onClick={() =>
                        void handleSend(`请执行「${skill.name}」`, skill.id)
                      }
                    >
                      <strong>
                        {skill.name}
                        {skill.slash && <code>{skill.slash}</code>}
                      </strong>
                      <span>{skill.description}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <AgentMessageList
              messages={messages}
              statusText={statusText}
              actionBusyId={actionBusyId}
              onCitationClick={onCitationClick}
              onConfirmAction={(id) => void handleConfirmAction(id)}
              onRejectAction={(id) => void handleRejectAction(id)}
              onOpenPapertable={(pt) => onOpenPapertable?.(pt.sessionId, pt.id)}
              onSelectSuggestion={(prompt) => void handleSend(prompt)}
            />
          )}
          <div ref={messagesEndRef} />
        </div>

        <footer className="agent-composer">
          {(liveReaderContext || attachedSelection || selectedSkillId) && (
            <div className="agent-context-chips">
              {selectedSkillId && (
                <span className="agent-chip skill-chip">
                  <Sparkles size={11} />
                  Skill：{skills.find((s) => s.id === selectedSkillId)?.name || selectedSkillId}
                  <button type="button" onClick={() => setSelectedSkillId(null)} aria-label="取消 Skill">
                    <X size={11} />
                  </button>
                </span>
              )}
              {liveReaderContext && attachPage && liveReaderContext.pageNumber && (
                <span className="agent-chip">
                  第 {liveReaderContext.pageNumber} 页
                  <button type="button" onClick={() => setAttachPage(false)} aria-label="取消附加页码">
                    <X size={11} />
                  </button>
                </span>
              )}
              {attachedSelection && (
                <span className="agent-chip selection-chip" title={attachedSelection}>
                  已附划词（{attachedSelection.length} 字）
                  <button type="button" onClick={() => setAttachedSelection("")} aria-label="移除划词上下文">
                    <X size={11} />
                  </button>
                </span>
              )}
            </div>
          )}

          {slashSuggestions.length > 0 && (
            <div className="agent-slash-menu" role="listbox" aria-label="可用 Skill 命令">
              {slashSuggestions.map((skill) => (
                <button
                  key={skill.id}
                  type="button"
                  className="agent-slash-item"
                  onClick={() => {
                    setSelectedSkillId(skill.id);
                    setInput("");
                    inputRef.current?.focus();
                  }}
                >
                  <strong>
                    {skill.slash || `/${skill.id}`} · {skill.name}
                  </strong>
                  <small>{skill.description}</small>
                </button>
              ))}
            </div>
          )}

          {quickSkills.length > 0 && messages.length > 0 && (
            <div className="agent-quick-skill-row">
              {quickSkills.map((skill) => (
                <button
                  key={skill.id}
                  type="button"
                  className={`agent-quick-pill${selectedSkillId === skill.id ? " active" : ""}`}
                  onClick={() =>
                    setSelectedSkillId((prev) => (prev === skill.id ? null : skill.id))
                  }
                  title={skill.description}
                >
                  {skill.slash || skill.name}
                </button>
              ))}
            </div>
          )}

          <div className="agent-composer-card">
            <div className="agent-composer-box">
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void handleSend();
                  }
                }}
                placeholder="输入问题，或输入 / 选择 Skill（Enter 发送，Shift+Enter 换行）"
                rows={2}
                disabled={streaming}
              />
            </div>
            <div className="agent-composer-bottom">
              <label className="agent-model-picker" title="按当前问题随时切换模型或档位（Auto 会自动按问题复杂度选模）">
                <Cpu size={13} />
                <select
                  aria-label="选择模型"
                  value={modelSelection}
                  onChange={(e) => void handleModelSelectionChange(e.target.value)}
                  disabled={streaming}
                >
                  <optgroup label="智能路由与档位">
                    <option value="auto">Auto（按问题自动选模）</option>
                    <option value="tier:fast">
                      极速档 (fast){modelsCatalog?.routing?.slots?.fast?.model ? ` · ${modelsCatalog.routing.slots.fast.model}` : ""}
                    </option>
                    <option value="tier:balanced">
                      主力档 (balanced){modelsCatalog?.routing?.slots?.balanced?.model ? ` · ${modelsCatalog.routing.slots.balanced.model}` : ""}
                    </option>
                    <option value="tier:reasoning">
                      强推理档 (reasoning){modelsCatalog?.routing?.slots?.reasoning?.model ? ` · ${modelsCatalog.routing.slots.reasoning.model}` : ""}
                    </option>
                  </optgroup>
                  {(modelsCatalog?.providers || []).map((group) => (
                    <optgroup
                      key={group.providerId}
                      label={`${group.providerName}${group.lastLatencyMs ? ` (${group.lastLatencyMs}ms)` : ""}`}
                    >
                      {group.models.map((m) => (
                        <option key={`${group.providerId}:${m.id}`} value={`provider:${group.providerId}:${m.id}`}>
                          {m.label || m.id}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </label>
              {streaming ? (
                <button
                  type="button"
                  className="agent-send-btn stop"
                  onClick={handleStop}
                  title="停止生成"
                  aria-label="停止生成"
                >
                  <Square size={13} />
                </button>
              ) : (
                <button
                  type="button"
                  className="agent-send-btn primary-action"
                  onClick={() => void handleSend()}
                  disabled={!input.trim()}
                  title="发送 (Enter)"
                  aria-label="发送消息"
                >
                  <Send size={13} />
                </button>
              )}
            </div>
          </div>
        </footer>
      </aside>

      {skillManagerOpen && (
        <SkillManagerDialog
          onClose={() => setSkillManagerOpen(false)}
          onSkillsChanged={() => void refreshSkillsOnly()}
          setMessage={setMessage}
        />
      )}
    </>
  );
}
