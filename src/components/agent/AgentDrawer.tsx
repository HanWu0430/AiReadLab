import {
  AlertTriangle,
  Check,
  MoreHorizontal,
  Pencil,
  Search,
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
import { AgentEmptyState, buildStarterTasks } from "./AgentEmptyState";
import { AgentModelPicker, AgentThinkingToggle } from "./AgentComposerControls";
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

function markMessageCancelled(msg: AgentMessage): AgentMessage {
  return {
    ...msg,
    status: "cancelled",
    error: null,
    toolCalls: msg.toolCalls.map((tc) =>
      tc.status === "running"
        ? { ...tc, status: "cancelled", resultSummary: tc.resultSummary || "已手动停止" }
        : tc
    )
  };
}

function healStaleStreamingMessages(items: AgentMessage[]): AgentMessage[] {
  return items.map((m) =>
    m.role === "assistant" && m.status === "streaming" ? markMessageCancelled(m) : m
  );
}

export function AgentDrawer({
  open,
  docked,
  dockSide = "right",
  width,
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
  const [sessionQuery, setSessionQuery] = useState("");
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [sessionLoading, setSessionLoading] = useState(false);
  const [excludedFilters, setExcludedFilters] = useState<string[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [skills, setSkills] = useState<AgentSkill[]>([]);
  const [agentSettings, setAgentSettings] = useState<AgentSettings | null>(null);
  const [modelsCatalog, setModelsCatalog] = useState<SelectableModelsCatalog | null>(null);
  const [modelSelection, setModelSelection] = useState<string>("auto");
  const [thinkingEnabled, setThinkingEnabled] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("aireadlab.agent.thinkingEnabled") === "true";
    } catch {
      return false;
    }
  });
  const [input, setInput] = useState("");
  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(null);
  const [attachPage, setAttachPage] = useState(true);
  const [attachedSelection, setAttachedSelection] = useState<string>("");
  const [streaming, setStreaming] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [loading, setLoading] = useState(true);
  const [drawerError, setDrawerError] = useState("");
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);
  const [skillManagerOpen, setSkillManagerOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const activeTurnSessionIdRef = useRef<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const handledAskIdRef = useRef<number | null>(null);
  const draggingRef = useRef(false);
  const sendLockRef = useRef(false);
  const sessionRequestRef = useRef(0);
  const settingsRef = useRef<HTMLDivElement>(null);
  const settingsButtonRef = useRef<HTMLButtonElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const followBottomRef = useRef(true);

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
    activeSession && !matchesScope(activeSession, activeScope)
  );

  const busy = streaming || loading || sessionLoading;
  const readerContext = activeScope.scopeType === "paper" && liveReaderContext?.paperId === activeScope.scopeId
    ? liveReaderContext : null;
  const libraryFilters = activeScope.scopeType === "library" ? [
    { key: "collectionFilter", label: "集合", value: liveLibraryContext?.collectionFilter?.trim() },
    { key: "tagFilter", label: "标签", value: liveLibraryContext?.tagFilter?.trim() },
    { key: "libraryQuery", label: "搜索", value: liveLibraryContext?.query?.trim() }
  ].filter((item) => item.value) : [];
  const includedFilters = libraryFilters.filter((item) => !excludedFilters.includes(`${item.key}:${item.value}`));

  const visibleSessions = useMemo(() => {
    const query = sessionQuery.trim().toLocaleLowerCase();
    return sessions.filter((session) =>
      (sessionFilter === "all" || matchesScope(session, activeScope)) &&
      (!query || `${session.title} ${session.scopeLabel}`.toLocaleLowerCase().includes(query))
    );
  }, [sessions, sessionFilter, activeScope, sessionQuery]);

  const eligibleSkills = useMemo(() => {
    return skills.filter((s) => {
      if (!s.enabled || s.validationErrors.length > 0) return false;
      if (s.hasCode && s.trustStatus !== "trusted") return false;
      return s.scopes.includes(effectiveScope.scopeType);
    });
  }, [skills, effectiveScope.scopeType]);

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

  // Attach selections only from the paper currently visible in the workspace.
  useEffect(() => {
    setAttachedSelection(readerContext?.selectedText?.trim() || "");
    setAttachPage(true);
  }, [readerContext?.paperId, readerContext?.fileId, readerContext?.selectedText]);

  useEffect(() => {
    setExcludedFilters([]);
    setSelectedSkillId(null);
  }, [activeScope.scopeType, activeScope.scopeId]);

  useEffect(() => {
    if (!settingsOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!settingsRef.current?.contains(event.target as Node)) setSettingsOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSettingsOpen(false);
        settingsButtonRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [settingsOpen]);

  async function refreshAllData(preferredSessionId?: string | null) {
    if (sendLockRef.current) return;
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
    if (sendLockRef.current) return;
    const requestId = ++sessionRequestRef.current;
    setSessionLoading(true);
    setDrawerError("");
    try {
      const res = await agentApi.getSessionMessages(sessionId);
      if (requestId !== sessionRequestRef.current) return;
      setActiveSessionId(sessionId);
      setMessages(healStaleStreamingMessages(res.messages));
      setModelSelection(res.session.modelOverride || "auto");
      setSelectedSkillId(null);
      followBottomRef.current = true;
      setSessions((prev) => prev.map((s) => (s.id === res.session.id ? res.session : s)));
    } catch (error) {
      if (requestId === sessionRequestRef.current) {
        setDrawerError(error instanceof Error ? error.message : String(error));
      }
    } finally {
      if (requestId === sessionRequestRef.current) setSessionLoading(false);
    }
  }

  async function handleRenameSession(sessionId: string) {
    if (!renameTitle.trim()) return;
    setSessionLoading(true);
    try {
      const updated = await agentApi.updateSession(sessionId, { title: renameTitle.trim() });
      setSessions((prev) => prev.map((session) => session.id === updated.id ? updated : session));
      setRenamingId(null);
    } catch (error) {
      setDrawerError(error instanceof Error ? error.message : String(error));
    } finally {
      setSessionLoading(false);
    }
  }

  async function createNewSessionForScope(scope: ActiveWorkspaceScope = activeScope): Promise<AgentSession | null> {
    setDrawerError("");
    setSessionLoading(true);
    ++sessionRequestRef.current;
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
    } finally {
      setSessionLoading(false);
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

  function handleToggleThinking() {
    setThinkingEnabled((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("aireadlab.agent.thinkingEnabled", String(next));
      } catch {
        // Ignore storage failures in restricted contexts
      }
      return next;
    });
  }

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  // Lazy load when drawer opens
  useEffect(() => {
    if (open) {
      void refreshAllData();
    }
  }, [open]);

  // If drawer is open with an empty/unset session and user switches workspace scope, follow automatically
  useEffect(() => {
    if (!open || streaming || loading || sessionLoading) return;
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
    if (loading || streaming || !askRequest || askRequest.id === handledAskIdRef.current) {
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
  }, [askRequest, sessions, loading, streaming]);

  // Preserve the reading position when the user scrolls up during a reply.
  useEffect(() => {
    if (open && followBottomRef.current) {
      messagesEndRef.current?.scrollIntoView({ behavior: "auto", block: "end" });
    }
  }, [messages, streaming, open]);

  async function handleSend(overrideInput?: string, overrideSkillId?: string | null) {
    const text = (overrideInput ?? input).trim();
    if (!text || busy || sendLockRef.current || scopeMismatch) {
      return;
    }
    setDrawerError("");

    sendLockRef.current = true;
    setStreaming(true);
    setStatusText("正在连接模型...");
    let sessionId = activeSessionId;
    if (!sessionId) {
      const created = await createNewSessionForScope(activeScope);
      if (!created) {
        sendLockRef.current = false;
        setStreaming(false);
        setStatusText("");
        return;
      }
      sessionId = created.id;
    }

    const useSkillId = overrideSkillId !== undefined ? overrideSkillId : selectedSkillId;
    const epCtx: AgentEphemeralContext = {};
    if (readerContext) {
      epCtx.paperId = readerContext.paperId;
      epCtx.fileId = readerContext.fileId ?? undefined;
      if (attachPage && readerContext.pageNumber) {
        epCtx.pageNumber = readerContext.pageNumber;
      }
      if (readerContext.activeReportKind) {
        epCtx.activeReportKind = readerContext.activeReportKind;
      }
    }
    if (readerContext && attachedSelection.trim()) {
      epCtx.selectedText = attachedSelection.trim();
    }
    if (activeScope.scopeType === "topic" && activeScope.scopeId) {
      epCtx.topicId = activeScope.scopeId;
    }
    for (const filter of includedFilters) {
      if (filter.key === "collectionFilter") epCtx.collectionFilter = filter.value;
      if (filter.key === "tagFilter") epCtx.tagFilter = filter.value;
      if (filter.key === "libraryQuery") epCtx.libraryQuery = filter.value;
    }
    followBottomRef.current = true;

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
    activeTurnSessionIdRef.current = sessionId;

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
          thinkingMode: thinkingEnabled ? "on" : "off",
          ephemeralContext: epCtx
        },
        (evt) => {
          if (controller.signal.aborted) {
            return;
          }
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
          } else if (evt.event === "reasoning_delta") {
            updateAssistant((m) => ({
              ...m,
              reasoning: (m.reasoning || "") + evt.data.text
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
      if (controller.signal.aborted) {
        throw new DOMException("Aborted", "AbortError");
      }
      // Reload canonical session list & messages from SQLite so IDs & auto-titles stay synced
      const [sessRes, msgRes] = await Promise.all([
        agentApi.listSessions({ limit: 80 }),
        agentApi.getSessionMessages(sessionId)
      ]);
      setSessions(sessRes.items);
      setMessages((prev) => {
        const synced = healStaleStreamingMessages(msgRes.messages);
        const syncedIds = new Set(synced.map((m) => m.id));
        const lastPrev = prev[prev.length - 1];
        if (lastPrev && lastPrev.role === "assistant" && lastPrev.status === "error" && lastPrev.error) {
          if (!syncedIds.has(lastPrev.id)) {
            const prevUser = prev[prev.length - 2];
            const extra =
              prevUser && prevUser.role === "user" && !syncedIds.has(prevUser.id)
                ? [prevUser, lastPrev]
                : [lastPrev];
            return [...synced, ...extra];
          }
          return synced.map((m) =>
            m.id === lastPrev.id && (m.status !== "error" || !m.error)
              ? { ...m, status: "error", error: m.error || lastPrev.error }
              : m
          );
        }
        return synced;
      });
    } catch (error) {
      const cancelled =
        controller.signal.aborted ||
        (error instanceof DOMException && error.name === "AbortError");
      if (cancelled) {
        updateAssistant(markMessageCancelled);
        try {
          await Promise.race([
            agentApi.cancelSessionTurn?.(sessionId) ?? Promise.resolve(null),
            new Promise((resolve) => window.setTimeout(resolve, 800))
          ]);
          const [sessRes, msgRes] = await Promise.all([
            agentApi.listSessions({ limit: 80 }),
            agentApi.getSessionMessages(sessionId)
          ]);
          setSessions(sessRes.items);
          setMessages(healStaleStreamingMessages(msgRes.messages));
        } catch {
          // Keep optimistic cancelled message when backend sync fails after stop
        }
      } else {
        const errMsg = error instanceof Error ? error.message : String(error);
        updateAssistant((m) => ({
          ...m,
          status: "error",
          error: errMsg,
          toolCalls: m.toolCalls.map((tc) =>
            tc.status === "running"
              ? { ...tc, status: "error", resultSummary: tc.resultSummary || "执行中断" }
              : tc
          )
        }));
      }
    } finally {
      abortRef.current = null;
      activeTurnSessionIdRef.current = null;
      sendLockRef.current = false;
      setStreaming(false);
      setStatusText("");
    }
  }

  function handleStop() {
    const controller = abortRef.current;
    if (!controller) {
      return;
    }
    controller.abort();
    const sid = activeTurnSessionIdRef.current ?? activeSessionId;
    setMessages((prev) =>
      prev.map((m) => (m.role === "assistant" && m.status === "streaming" ? markMessageCancelled(m) : m))
    );
    setStreaming(false);
    setStatusText("");
    if (sid) {
      void agentApi.cancelSessionTurn?.(sid)?.catch(() => {});
    }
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
          role="separator"
          tabIndex={0}
          aria-label="调整助手宽度"
          aria-orientation="vertical"
          aria-valuemin={isLeftDocked ? 300 : 380}
          aria-valuemax={isLeftDocked ? 540 : 720}
          aria-valuenow={width}
          onKeyDown={(event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const delta = (event.key === "ArrowRight" ? 20 : -20) * (isLeftDocked ? 1 : -1);
            onResizeWidth(Math.max(isLeftDocked ? 300 : 380, Math.min(isLeftDocked ? 540 : 720, width + delta)));
          }}
        />

        <header className="agent-drawer-header">
          <div className="agent-drawer-title-group">
            <Sparkles size={16} />
            <div>
              <strong>AI 研究助手</strong>
              <small title={effectiveScope.scopeLabel}>
                {effectiveScope.scopeType === "paper" || effectiveScope.scopeType === "topic"
                  ? `${SCOPE_LABELS[effectiveScope.scopeType]} · ${effectiveScope.scopeLabel}`
                  : effectiveScope.scopeLabel || SCOPE_LABELS[effectiveScope.scopeType]}
              </small>
            </div>
          </div>

          <div className="agent-drawer-header-actions">
            <button
              type="button"
              className={`icon-button${sessionsOpen ? " active" : ""}`}
              onClick={() => setSessionsOpen((v) => !v)}
              title="切换会话列表"
              aria-label="会话列表"
              aria-expanded={sessionsOpen}
              disabled={busy}
            >
              <History size={15} />
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={() => void createNewSessionForScope(activeScope)}
              title="在当前作用域新建隔离会话"
              aria-label="新建会话"
              disabled={busy}
            >
              <Plus size={15} />
            </button>
            <div className="agent-settings" ref={settingsRef}>
              <button type="button" ref={settingsButtonRef} className={`icon-button${settingsOpen ? " active" : ""}`}
                data-tour-id="agent-settings" aria-label="助手设置" aria-expanded={settingsOpen} aria-controls="agent-settings-panel"
                onClick={() => setSettingsOpen((value) => !value)} title="助手设置">
                <MoreHorizontal size={15} />
              </button>
              {settingsOpen && (
                <div className="agent-settings-panel" id="agent-settings-panel" aria-label="助手设置面板">
                  <strong>助手设置</strong>
            <label className="agent-approval-select" title="选择写操作与自定义脚本的执行审批模式">
              <Shield size={13} />
              <select
                aria-label="执行审批模式"
                value={effectiveApprovalMode}
                disabled={busy}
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
              onClick={() => { setSkillManagerOpen(true); setSettingsOpen(false); }}
              title="管理自定义 Skill 与代码包"
              aria-label="Skill 管理"
            >
              <SlidersHorizontal size={15} /><span>Skill 管理</span>
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={onToggleDocked}
              title={docked ? "切换为悬浮覆盖模式" : "贴边停靠（与工作区并排不遮挡）"}
              aria-label={docked ? "悬浮模式" : "停靠模式"}
            >
              {docked ? <PinOff size={15} /> : <Pin size={15} />}<span>{docked ? "切换为悬浮" : "停靠到工作区"}</span>
            </button>
                  <p>自动执行模式会直接修改资料。自定义脚本仍需先在 Skill 管理中审核并信任。</p>
                </div>
              )}
            </div>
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
          <div className="agent-scope-banner" data-testid="agent-scope-banner" role="status">
            <span>
              工作区已切换至 <strong>{activeScope.scopeLabel}</strong>，发送已暂停。
            </span>
            <div className="agent-scope-banner-actions">
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  const matched = sessions.find((s) => matchesScope(s, activeScope));
                  if (matched) {
                    void selectSession(matched.id);
                  } else {
                    void createNewSessionForScope(activeScope);
                  }
                }}
              >
                切换到当前上下文
              </button>
              <button type="button" disabled={busy} onClick={() => void createNewSessionForScope(activeScope)}>
                新建对话
              </button>
            </div>
          </div>
        )}

        {sessionsOpen && (
          <div className="agent-sessions-panel" data-testid="agent-sessions-panel">
            <label className="agent-session-search">
              <Search size={14} />
              <input aria-label="搜索会话" placeholder="搜索标题或上下文" value={sessionQuery} onChange={(event) => setSessionQuery(event.target.value)} />
            </label>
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
                <p className="agent-sessions-empty">{sessionQuery.trim() ? "没有匹配的会话，试试其他关键词。" : "还没有会话，点击 + 或直接提问开始。"}</p>
              ) : (
                visibleSessions.map((sess) => (
                  <div
                    key={sess.id}
                    className={`agent-session-row${sess.id === activeSessionId ? " active" : ""}`}
                  >
                    {renamingId === sess.id ? (
                      <form className="agent-session-rename" onSubmit={(event) => { event.preventDefault(); void handleRenameSession(sess.id); }}>
                        <input autoFocus aria-label="会话名称" value={renameTitle} maxLength={120}
                          onChange={(event) => setRenameTitle(event.target.value)}
                          onKeyDown={(event) => { if (event.key === "Escape") setRenamingId(null); }} />
                        <button type="submit" className="icon-button" disabled={busy || !renameTitle.trim()} aria-label="保存会话名称"><Check size={13} /></button>
                        <button type="button" className="icon-button" onClick={() => setRenamingId(null)} aria-label="取消重命名"><X size={13} /></button>
                      </form>
                    ) : <button
                      type="button"
                      disabled={busy}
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
                    </button>}
                    <button type="button" className="icon-button" disabled={busy} aria-label={`重命名会话 ${sess.title}`}
                      onClick={() => { setRenamingId(sess.id); setRenameTitle(sess.title); }}><Pencil size={13} /></button>
                    <button
                      type="button"
                      disabled={busy}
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
          <div className="agent-error-box agent-drawer-error" role="alert">
            <AlertTriangle size={14} />
            <span>{drawerError}</span>
          </div>
        )}

        <div className="agent-drawer-body" ref={bodyRef} aria-busy={loading || sessionLoading}
          onScroll={() => {
            const body = bodyRef.current;
            if (body) followBottomRef.current = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
          }}>
          {loading || sessionLoading ? (
            <div className="agent-empty-state">
              <Loader2 size={20} className="spin" />
              <span>正在加载对话会话...</span>
            </div>
          ) : messages.length === 0 ? (
            <AgentEmptyState
              scopeType={effectiveScope.scopeType}
              tasks={buildStarterTasks({
                scopeType: effectiveScope.scopeType,
                pageNumber: attachPage ? readerContext?.pageNumber : null,
                hasSelection: Boolean(readerContext && attachedSelection),
                libraryFocus: includedFilters.find((item) => item.key === "libraryQuery")?.value
              })}
              skills={quickSkills}
              disabled={busy || scopeMismatch}
              onPickTask={({ prompt }) => {
                setInput(prompt);
                inputRef.current?.focus();
              }}
              onRunSkill={(skill) => void handleSend(`请执行「${skill.name}」`, skill.id)}
            />
          ) : (
            <AgentMessageList
              messages={messages}
              statusText={statusText}
              activeStreaming={streaming}
              actionBusyId={actionBusyId}
              onCitationClick={onCitationClick}
              onConfirmAction={(id) => void handleConfirmAction(id)}
              onRejectAction={(id) => void handleRejectAction(id)}
              onOpenPapertable={(pt) => onOpenPapertable?.(pt.sessionId, pt.id)}
              onSelectSuggestion={busy || scopeMismatch ? undefined : (prompt) => { setInput(prompt); inputRef.current?.focus(); }}
            />
          )}
          {messages.length > 0 && <div ref={messagesEndRef} />}
        </div>

        <footer className="agent-composer">
          {!scopeMismatch && (
            <div className="agent-context-chips" role="group" aria-label="本轮上下文">
              {readerContext?.activeReportKind && <span className="agent-chip">{readerContext.activeReportKind === "pre_read" ? "预读报告" : "精读报告"}</span>}
              {selectedSkillId && (
                <span className="agent-chip skill-chip"><Sparkles size={11} />
                  <span>{skills.find((s) => s.id === selectedSkillId)?.name || selectedSkillId}</span>
                  <button type="button" disabled={busy} onClick={() => setSelectedSkillId(null)} aria-label="取消 Skill"><X size={11} /></button>
                </span>
              )}
              {readerContext && attachPage && Boolean(readerContext.pageNumber) && (
                <span className="agent-chip">第 {readerContext.pageNumber} 页
                  <button type="button" disabled={busy} onClick={() => setAttachPage(false)} aria-label="取消附加页码"><X size={11} /></button>
                </span>
              )}
              {readerContext && attachedSelection && (
                <details className="agent-selection-preview">
                  <summary>已附划词（{attachedSelection.length} 字）</summary>
                  <blockquote>{attachedSelection}</blockquote>
                  <button type="button" disabled={busy} onClick={() => setAttachedSelection("")} aria-label="移除划词上下文">移除划词</button>
                </details>
              )}
              {includedFilters.map((filter) => (
                <span className="agent-chip" key={filter.key} title={`${filter.label} · ${filter.value}`}>
                  <span>{filter.label} · {filter.value}</span>
                  <button type="button" disabled={busy} aria-label={`移除${filter.label}上下文`}
                    onClick={() => setExcludedFilters((prev) => [...prev, `${filter.key}:${filter.value}`])}><X size={11} /></button>
                </span>
              ))}
              {((readerContext && !attachPage) || includedFilters.length < libraryFilters.length) && (
                <button type="button" className="agent-restore-context" disabled={busy}
                  onClick={() => { setAttachPage(true); setExcludedFilters([]); }}>
                  恢复附件
                </button>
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
                  disabled={busy || scopeMismatch}
                >
                  {skill.slash || skill.name}
                </button>
              ))}
            </div>
          )}

          <div className="agent-composer-card" data-tour-id="agent-composer">
            <div className="agent-composer-box">
              <textarea
                ref={inputRef}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                  e.target.style.height = "auto";
                  e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void handleSend();
                  }
                }}
                placeholder={scopeMismatch ? "切换到当前上下文后继续提问" : "输入问题，或输入 / 选择 Skill"}
                rows={2}
                aria-label="向 AI 助手提问"
                aria-describedby="agent-composer-hint"
                disabled={busy}
              />
            </div>
            <div className="agent-composer-bottom">
              <div className="agent-composer-tools">
                <AgentModelPicker
                  value={modelSelection}
                  catalog={modelsCatalog}
                  disabled={busy}
                  onChange={(next) => void handleModelSelectionChange(next)}
                />
                <AgentThinkingToggle
                  enabled={thinkingEnabled}
                  disabled={busy}
                  onToggle={handleToggleThinking}
                />
              </div>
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
                  disabled={!input.trim() || busy || scopeMismatch}
                  title="发送 (Enter)"
                  aria-label="发送消息"
                >
                  <Send size={13} />
                </button>
              )}
            </div>
          </div>
          <div className="agent-composer-hint" id="agent-composer-hint">
            <span className="agent-shortcuts">
              <span><kbd>Enter</kbd> 发送</span>
              <span className="agent-newline-hint"><kbd>Shift + Enter</kbd> 换行</span>
            </span>
            <span className="agent-approval-status" data-mode={effectiveApprovalMode}>
              <Shield size={12} aria-hidden="true" />
              {effectiveApprovalMode === "confirm" ? "写入前确认" : effectiveApprovalMode === "auto_write" ? "自动写入已开启" : "完全自动已开启"}
            </span>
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
