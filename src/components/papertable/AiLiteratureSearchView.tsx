import {
  AlertTriangle,
  Cpu,
  History,
  Loader2,
  Plus,
  Send,
  Sparkles,
  Square,
  Trash2
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { agentApi } from "../../lib/agent-api";
import type {
  AgentActionProposal,
  AgentMessage,
  AgentSession,
  PaperTable,
  PaperTableCellUpdate,
  PaperTableRow,
  PaperTableSummary,
  SelectableModelsCatalog
} from "../../types";
import { AgentMessageList } from "../agent/AgentMessageList";
import { AddColumnsDialog, type AddColumnDraft } from "./AddColumnsDialog";
import { CitationPopover } from "./CitationPopover";
import { PaperDetailSlideOver } from "./PaperDetailSlideOver";
import { PapertableCanvas } from "./PapertableCanvas";

const AI_DISCOVERY_SESSION_KEY = "paper-agent.aiDiscoverySessionId";

const STARTER_PROMPTS = [
  "帮我找 2026 年组合图像检索（Compositional Image Retrieval）相关的 20 篇论文",
  "检索近两年 Agentic RAG 与学术文献综述相关的 15 篇代表论文",
  "查找 2025-2026 年多模态大模型长文档推理高相关论文"
];

type AiLiteratureSearchViewProps = {
  pendingPapertableOpen?: { id: number; sessionId: string; tableId: string } | null;
  onLibraryChanged: (focusPaperId?: number) => Promise<void>;
  onOpenPaper: (paperId: number, title?: string) => Promise<void>;
  setMessage: (msg: string) => void;
};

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

export function AiLiteratureSearchView({
  pendingPapertableOpen,
  onLibraryChanged,
  onOpenPaper,
  setMessage
}: AiLiteratureSearchViewProps) {
  const [sessions, setSessions] = useState<AgentSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(AI_DISCOVERY_SESSION_KEY);
    } catch {
      return null;
    }
  });
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [tables, setTables] = useState<PaperTable[]>([]);
  const [openTabIds, setOpenTabIds] = useState<string[]>([]);
  const [activeCanvasTab, setActiveCanvasTab] = useState<"all_files" | string>("all_files");
  const [expandedCanvas, setExpandedCanvas] = useState(false);

  const [modelsCatalog, setModelsCatalog] = useState<SelectableModelsCatalog | null>(null);
  const [modelSelection, setModelSelection] = useState<string>("auto");
  const [sessionsMenuOpen, setSessionsMenuOpen] = useState(false);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [loading, setLoading] = useState(true);
  const [errorText, setErrorText] = useState("");
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);

  const [detailRow, setDetailRow] = useState<PaperTableRow | null>(null);
  const [citeRow, setCiteRow] = useState<PaperTableRow | null>(null);
  const [addColsOpen, setAddColsOpen] = useState(false);
  const [extractingCols, setExtractingCols] = useState(false);
  const [busyRowId, setBusyRowId] = useState<string | null>(null);
  const [batchBusy, setBatchBusy] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const activeTurnSessionIdRef = useRef<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const handledOpenIdRef = useRef<number | null>(null);
  const initializedRef = useRef(false);

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) ?? null,
    [sessions, activeSessionId]
  );

  useEffect(() => {
    try {
      if (activeSessionId) {
        localStorage.setItem(AI_DISCOVERY_SESSION_KEY, activeSessionId);
      } else {
        localStorage.removeItem(AI_DISCOVERY_SESSION_KEY);
      }
    } catch {
      // Ignore storage errors
    }
  }, [activeSessionId]);

  useEffect(() => {
    if (pendingPapertableOpen && pendingPapertableOpen.id !== handledOpenIdRef.current) {
      handledOpenIdRef.current = pendingPapertableOpen.id;
      initializedRef.current = true;
      void openSpecificSessionAndTable(pendingPapertableOpen.sessionId, pendingPapertableOpen.tableId);
      return;
    }
    if (!initializedRef.current) {
      initializedRef.current = true;
      void initializeView();
    }
  }, [pendingPapertableOpen]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, streaming]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!sessionsMenuOpen) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target as HTMLElement;
      if (!target.closest(".pt-session-dropdown")) {
        setSessionsMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [sessionsMenuOpen]);

  async function loadSessionData(sessionId: string, preferredTableId?: string) {
    setActiveSessionId(sessionId);
    setErrorText("");
    const [msgRes, tableRes] = await Promise.all([
      agentApi.getSessionMessages(sessionId),
      agentApi.listSessionPapertables(sessionId)
    ]);
    setMessages(healStaleStreamingMessages(msgRes.messages));
    setModelSelection(msgRes.session.modelOverride || "auto");
    setSessions((prev) => prev.map((s) => (s.id === msgRes.session.id ? msgRes.session : s)));

    const loadedTables = tableRes.items;
    setTables(loadedTables);
    if (preferredTableId && loadedTables.some((t) => t.id === preferredTableId)) {
      setOpenTabIds((prev) => Array.from(new Set([...prev, preferredTableId])));
      setActiveCanvasTab(preferredTableId);
    } else if (loadedTables.length > 0) {
      const latestId = loadedTables[0].id;
      setOpenTabIds([latestId]);
      setActiveCanvasTab(latestId);
    } else {
      setOpenTabIds([]);
      setActiveCanvasTab("all_files");
    }
  }

  async function initializeView() {
    setLoading(true);
    setErrorText("");
    try {
      const [sessRes, catalogRes] = await Promise.all([
        agentApi.listSessions({ scopeType: "global", limit: 40 }),
        agentApi.listSelectableModels().catch(() => null)
      ]);
      setSessions(sessRes.items);
      if (catalogRes) {
        setModelsCatalog(catalogRes);
      }
      const savedId = activeSessionId;
      const target =
        (savedId && sessRes.items.find((s) => s.id === savedId)?.id) ||
        sessRes.items[0]?.id ||
        null;
      if (target) {
        await loadSessionData(target);
      } else {
        setActiveSessionId(null);
        setMessages([]);
        setTables([]);
        setOpenTabIds([]);
        setActiveCanvasTab("all_files");
      }
    } catch (error) {
      setErrorText(error instanceof Error ? error.message : String(error));
    } finally {
      setLoading(false);
    }
  }

  async function openSpecificSessionAndTable(sessionId: string, tableId: string) {
    setLoading(true);
    setErrorText("");
    try {
      const [sessRes, catalogRes] = await Promise.all([
        agentApi.listSessions({ limit: 80 }),
        modelsCatalog ? Promise.resolve(null) : agentApi.listSelectableModels().catch(() => null)
      ]);
      setSessions(sessRes.items);
      if (catalogRes) {
        setModelsCatalog(catalogRes);
      }
      await loadSessionData(sessionId, tableId);
    } catch (error) {
      setErrorText(error instanceof Error ? error.message : String(error));
    } finally {
      setLoading(false);
    }
  }

  async function createNewSearchSession(): Promise<AgentSession | null> {
    setErrorText("");
    try {
      const created = await agentApi.createSession({
        scopeType: "global",
        title: "AI 文献检索",
        modelOverride: modelSelection
      });
      setSessions((prev) => [created, ...prev]);
      setActiveSessionId(created.id);
      setMessages([]);
      setTables([]);
      setOpenTabIds([]);
      setActiveCanvasTab("all_files");
      setDetailRow(null);
      setSessionsMenuOpen(false);
      return created;
    } catch (error) {
      setErrorText(error instanceof Error ? error.message : String(error));
      return null;
    }
  }

  async function handleDeleteSession(sessionId: string) {
    try {
      await agentApi.deleteSession(sessionId);
      const remaining = sessions.filter((s) => s.id !== sessionId);
      setSessions(remaining);
      if (activeSessionId === sessionId) {
        if (remaining[0]) {
          await loadSessionData(remaining[0].id);
        } else {
          setActiveSessionId(null);
          setMessages([]);
          setTables([]);
          setOpenTabIds([]);
          setActiveCanvasTab("all_files");
        }
      }
    } catch (error) {
      setErrorText(error instanceof Error ? error.message : String(error));
    }
  }

  async function handleModelSelectionChange(nextSelection: string) {
    setModelSelection(nextSelection);
    if (activeSession) {
      try {
        const updated = await agentApi.updateSession(activeSession.id, { modelOverride: nextSelection });
        setSessions((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      } catch (error) {
        setErrorText(error instanceof Error ? error.message : String(error));
      }
    }
  }

  function upsertTableState(nextTable: PaperTable) {
    setTables((prev) => {
      const exists = prev.some((item) => item.id === nextTable.id);
      return exists
        ? prev.map((item) => (item.id === nextTable.id ? nextTable : item))
        : [nextTable, ...prev];
    });
    setDetailRow((prevDetail) => {
      if (!prevDetail) return null;
      const refreshed = nextTable.rows.find((r) => r.rowId === prevDetail.rowId);
      return refreshed ?? prevDetail;
    });
  }

  function applyCellDeltaState(tableId: string, updates: PaperTableCellUpdate[]) {
    const byRow = new Map(updates.map((u) => [u.rowId, u.cells]));
    setTables((prev) =>
      prev.map((tbl) => {
        if (tbl.id !== tableId) return tbl;
        return {
          ...tbl,
          rows: tbl.rows.map((r) => {
            const cells = byRow.get(r.rowId);
            if (!cells) return r;
            return { ...r, customCells: { ...(r.customCells ?? {}), ...cells } };
          })
        };
      })
    );
    setDetailRow((prevDetail) => {
      if (!prevDetail) return null;
      const cells = byRow.get(prevDetail.rowId);
      if (!cells) return prevDetail;
      return { ...prevDetail, customCells: { ...(prevDetail.customCells ?? {}), ...cells } };
    });
  }

  async function handleSend(overrideText?: string) {
    const text = (overrideText ?? input).trim();
    if (!text || streaming) return;
    setErrorText("");

    let sessionId = activeSessionId;
    if (!sessionId) {
      const created = await createNewSearchSession();
      if (!created) return;
      sessionId = created.id;
    }

    const tempTurnId = `local-${Date.now()}`;
    const nowIso = new Date().toISOString();
    const userMsg: AgentMessage = {
      id: `user-${tempTurnId}`,
      sessionId,
      turnId: tempTurnId,
      role: "user",
      content: text,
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
      citations: [],
      papertables: [],
      suggestions: [],
      status: "streaming",
      toolCalls: [],
      actions: [],
      createdAt: nowIso
    };

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    if (!overrideText) {
      setInput("");
    }
    setStreaming(true);
    setStatusText("正在规划文献检索策略...");

    const controller = new AbortController();
    abortRef.current = controller;
    activeTurnSessionIdRef.current = sessionId;

    const updateAssistant = (updater: (msg: AgentMessage) => AgentMessage) => {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === asstMsgId || (m.turnId === tempTurnId && m.role === "assistant") ? updater(m) : m
        )
      );
    };

    try {
      await agentApi.streamTurn(
        sessionId,
        {
          input: text,
          modelSelection,
          ephemeralContext: {
            activeTab: "discovery",
            activePapertableId: activeTableForDrawer?.id ?? undefined
          }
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
          } else if (evt.event === "status") {
            setStatusText(evt.data.text);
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
          } else if (evt.event === "papertable_created") {
            const pt = evt.data;
            upsertTableState(pt);
            setOpenTabIds((prev) => (prev.includes(pt.id) ? prev : [...prev, pt.id]));
            setActiveCanvasTab(pt.id);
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
            upsertTableState(pt);
            setOpenTabIds((prev) => (prev.includes(pt.id) ? prev : [...prev, pt.id]));
            setActiveCanvasTab(pt.id);
          } else if (evt.event === "papertable_cell_delta") {
            applyCellDeltaState(evt.data.tableId, evt.data.updates);
          } else if (evt.event === "suggestions") {
            updateAssistant((m) => ({ ...m, suggestions: evt.data.items }));
          } else if (evt.event === "action_proposal") {
            updateAssistant((m) => ({ ...m, actions: [...m.actions, evt.data] }));
          } else if (evt.event === "action_executed") {
            updateAssistant((m) => ({ ...m, actions: [...m.actions, evt.data] }));
            void handleActionApplied(evt.data);
          } else if (evt.event === "delta") {
            updateAssistant((m) => ({ ...m, content: m.content + evt.data.text }));
          } else if (evt.event === "turn_done") {
            updateAssistant((m) => ({
              ...m,
              status: evt.data.status || "completed",
              provider: evt.data.provider,
              model: evt.data.model
            }));
          } else if (evt.event === "error") {
            updateAssistant((m) => ({ ...m, status: "error", error: evt.data.message }));
          }
        },
        controller.signal
      );
      if (controller.signal.aborted) {
        throw new DOMException("Aborted", "AbortError");
      }

      const [sessRes, msgRes, tableRes] = await Promise.all([
        agentApi.listSessions({ scopeType: "global", limit: 40 }),
        agentApi.getSessionMessages(sessionId),
        agentApi.listSessionPapertables(sessionId)
      ]);
      setSessions(sessRes.items);
      setMessages(healStaleStreamingMessages(msgRes.messages));
      setTables(tableRes.items);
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
          const [sessRes, msgRes, tableRes] = await Promise.all([
            agentApi.listSessions({ scopeType: "global", limit: 40 }),
            agentApi.getSessionMessages(sessionId),
            agentApi.listSessionPapertables(sessionId)
          ]);
          setSessions(sessRes.items);
          setMessages(healStaleStreamingMessages(msgRes.messages));
          setTables(tableRes.items);
        } catch {
          // Keep optimistic cancelled message when sync fails after stop
        }
      } else {
        const msg = error instanceof Error ? error.message : String(error);
        updateAssistant((m) => ({
          ...m,
          status: "error",
          error: msg,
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

  async function handleActionApplied(action: AgentActionProposal) {
    if (action.status !== "applied") return;
    await onLibraryChanged();
    if (activeSessionId) {
      const tableRes = await agentApi.listSessionPapertables(activeSessionId);
      setTables(tableRes.items);
    }
  }

  async function handleConfirmAction(proposalId: string) {
    setActionBusyId(proposalId);
    try {
      const updated = await agentApi.confirmAction(proposalId);
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          actions: m.actions.map((a) => (a.id === proposalId ? updated : a))
        }))
      );
      await handleActionApplied(updated);
    } catch (error) {
      setErrorText(error instanceof Error ? error.message : String(error));
    } finally {
      setActionBusyId(null);
    }
  }

  async function handleRejectAction(proposalId: string) {
    setActionBusyId(proposalId);
    try {
      const updated = await agentApi.rejectAction(proposalId);
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          actions: m.actions.map((a) => (a.id === proposalId ? updated : a))
        }))
      );
    } catch (error) {
      setErrorText(error instanceof Error ? error.message : String(error));
    } finally {
      setActionBusyId(null);
    }
  }

  function handleOpenPapertableSummary(summary: PaperTableSummary) {
    setOpenTabIds((prev) => (prev.includes(summary.id) ? prev : [...prev, summary.id]));
    setActiveCanvasTab(summary.id);
  }

  async function handleDeleteTable(tableId: string) {
    try {
      await agentApi.deletePapertable(tableId);
      setTables((prev) => prev.filter((t) => t.id !== tableId));
      setOpenTabIds((prev) => prev.filter((id) => id !== tableId));
      if (activeCanvasTab === tableId) {
        setActiveCanvasTab("all_files");
      }
      setMessage("已删除文献表。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  async function handleRemoveRow(tableId: string, rowId: string) {
    setBusyRowId(rowId);
    try {
      const updated = await agentApi.deletePapertableRow(tableId, rowId);
      setTables((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      if (detailRow?.rowId === rowId) {
        setDetailRow(null);
      }
      setMessage("已从文献表移除该文献。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusyRowId(null);
    }
  }

  async function handleImportRow(tableId: string, row: PaperTableRow, downloadPdf: boolean) {
    setBusyRowId(row.rowId);
    try {
      const res = await agentApi.importPapertableRow(tableId, row.rowId, {
        downloadPdf,
        buildKnowledge: true
      });
      setTables((prev) => prev.map((t) => (t.id === res.papertable.id ? res.papertable : t)));
      const refreshedRow = res.papertable.rows.find((r) => r.rowId === row.rowId);
      if (detailRow?.rowId === row.rowId && refreshedRow) {
        setDetailRow(refreshedRow);
      }
      await onLibraryChanged(res.importResult.paper.id);
      const pdfSuffix =
        res.importResult.downloadedFile?.status === "downloaded"
          ? "并下载 PDF"
          : res.importResult.downloadedFile?.status === "existing"
            ? "（PDF 已存在）"
            : "";
      setMessage(
        `${res.importResult.created ? `已保存到本地文献库${pdfSuffix}` : `本地库已有该文献${pdfSuffix}`}：${res.importResult.paper.title}`
      );
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusyRowId(null);
    }
  }

  async function handleImportBatch(tableId: string, rowIds: string[], downloadPdf: boolean) {
    setBatchBusy(true);
    try {
      const res = await agentApi.importPapertableBatch(tableId, {
        rowIds,
        downloadPdf,
        buildKnowledge: true
      });
      setTables((prev) => prev.map((t) => (t.id === res.papertable.id ? res.papertable : t)));
      await onLibraryChanged();
      setMessage(
        `批量入库完成：新建 ${res.batchResult.created} 篇，已存在 ${res.batchResult.existing} 篇，失败 ${res.batchResult.failed} 篇`
      );
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBatchBusy(false);
    }
  }

  async function handleStreamAddColumns(columns: AddColumnDraft[]) {
    if (!activeTableForDrawer || extractingCols) return;
    setAddColsOpen(false);
    setExtractingCols(true);
    try {
      await agentApi.streamAddPapertableColumns(
        activeTableForDrawer.id,
        { columns },
        (evt) => {
          if (evt.event === "papertable_updated") {
            upsertTableState(evt.data);
          } else if (evt.event === "papertable_cell_delta") {
            applyCellDeltaState(evt.data.tableId, evt.data.updates);
          } else if (evt.event === "error") {
            setMessage(evt.data.message);
          }
        }
      );
      setMessage(`已为 ${activeTableForDrawer.name} 提取完成 ${columns.length} 个分析列。`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setExtractingCols(false);
    }
  }

  async function handleRemoveColumn(tableId: string, columnKey: string) {
    try {
      const updated = await agentApi.deletePapertableColumn(tableId, columnKey);
      upsertTableState(updated);
      setMessage("已移除分析列。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    }
  }

  const activeTableForDrawer = useMemo(() => {
    if (activeCanvasTab !== "all_files") {
      return tables.find((t) => t.id === activeCanvasTab) ?? tables[0] ?? null;
    }
    return tables[0] ?? null;
  }, [activeCanvasTab, tables]);

  return (
    <div
      className={`pt-split-workbench${expandedCanvas ? " canvas-expanded" : ""}`}
      data-testid="ai-literature-workbench"
    >
      {!expandedCanvas && (
        <section className="pt-chat-pane" aria-label="AI 文献检索对话">
          <header className="pt-chat-header">
            <div className="pt-chat-title">
              <Sparkles size={15} />
              <strong>{activeSession?.title || "AI 文献检索助手"}</strong>
            </div>
            <div className="pt-chat-header-actions">
              <div className="pt-session-dropdown">
                <button
                  type="button"
                  className={`pt-outline-btn compact${sessionsMenuOpen ? " active" : ""}`}
                  onClick={() => setSessionsMenuOpen((v) => !v)}
                  title="切换历史检索会话"
                >
                  <History size={13} />
                  <span>历史 ({sessions.length})</span>
                </button>
                {sessionsMenuOpen && (
                  <div className="pt-session-menu">
                    {sessions.length === 0 ? (
                      <p className="pt-session-menu-empty">暂无历史检索会话</p>
                    ) : (
                      sessions.map((sess) => (
                        <div
                          key={sess.id}
                          className={`pt-session-menu-item${sess.id === activeSessionId ? " active" : ""}`}
                        >
                          <button
                            type="button"
                            className="pt-session-menu-select"
                            onClick={() => {
                              setSessionsMenuOpen(false);
                              void loadSessionData(sess.id);
                            }}
                          >
                            <strong>{sess.title}</strong>
                            <small>{sess.messageCount} 条消息</small>
                          </button>
                          <button
                            type="button"
                            className="pt-icon-btn danger"
                            aria-label={`删除会话 ${sess.title}`}
                            onClick={() => void handleDeleteSession(sess.id)}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>

              <button
                type="button"
                className="pt-outline-btn compact"
                onClick={() => void createNewSearchSession()}
                disabled={streaming}
              >
                <Plus size={13} />
                <span>新对话</span>
              </button>
            </div>
          </header>

          {errorText && (
            <div className="agent-error-box pt-chat-error">
              <AlertTriangle size={14} />
              <span>{errorText}</span>
            </div>
          )}

          <div className="pt-chat-messages">
            {loading && messages.length === 0 ? (
              <div className="agent-empty-state">
                <Loader2 size={20} className="spin" />
                <span>正在加载 AI 文献检索会话...</span>
              </div>
            ) : messages.length === 0 ? (
              <div className="pt-chat-empty">
                <div className="pt-chat-empty-icon">
                  <Sparkles size={22} />
                </div>
                <h3>通过对话搜索、去重与评分文献</h3>
                <p>
                  描述你关注的主题、年份区间和数量，AI 会自动扩展英文学术检索词、检索 arXiv / OpenAlex / Semantic Scholar，
                  并在右侧生成结构化 <code>.papertable</code> 文献表。
                </p>
                <div className="pt-starter-list">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      className="pt-starter-chip"
                      onClick={() => void handleSend(prompt)}
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <AgentMessageList
                messages={messages}
                statusText={statusText}
                activeStreaming={streaming}
                actionBusyId={actionBusyId}
                onCitationClick={() => {}}
                onConfirmAction={(id) => void handleConfirmAction(id)}
                onRejectAction={(id) => void handleRejectAction(id)}
                onOpenPapertable={handleOpenPapertableSummary}
                onSelectSuggestion={(prompt) => void handleSend(prompt)}
              />
            )}
            <div ref={messagesEndRef} />
          </div>

          <footer className="pt-chat-composer" data-tour-id="discovery-ai">
            <div className="agent-composer-card">
              <div className="agent-composer-box">
                <textarea
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      void handleSend();
                    }
                  }}
                  placeholder="描述想找的研究方向、年份和篇数（如：找 2026 年组合图像检索相关的 20 篇论文）"
                  rows={2}
                  disabled={streaming}
                />
              </div>
              <div className="agent-composer-bottom">
                <label className="agent-model-picker" title="选择模型或路由档位">
                  <Cpu size={13} />
                  <select
                    aria-label="选择文献检索模型"
                    value={modelSelection}
                    onChange={(e) => void handleModelSelectionChange(e.target.value)}
                    disabled={streaming}
                  >
                    <optgroup label="智能路由与档位">
                      <option value="auto">Auto（自动路由）</option>
                      <option value="tier:fast">极速档 (fast)</option>
                      <option value="tier:balanced">主力档 (balanced)</option>
                      <option value="tier:reasoning">强推理档 (reasoning)</option>
                    </optgroup>
                    {modelsCatalog?.providers.map((prov) => (
                      <optgroup key={prov.providerId} label={prov.providerName}>
                        {prov.models.map((m) => (
                          <option
                            key={`${prov.providerId}:${m.id}`}
                            value={`provider:${prov.providerId}:${m.id}`}
                          >
                            {m.label}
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
                    <Square size={12} />
                  </button>
                ) : (
                  <button
                    type="button"
                    className="agent-send-btn primary-action"
                    disabled={!input.trim()}
                    onClick={() => void handleSend()}
                    title="发送 (Enter)"
                    aria-label="发送检索请求"
                  >
                    <Send size={13} />
                  </button>
                )}
              </div>
            </div>
          </footer>
        </section>
      )}

      <div className="pt-canvas-pane">
        <PapertableCanvas
          tables={tables}
          activeTab={activeCanvasTab}
          openTabIds={openTabIds}
          expandedCanvas={expandedCanvas}
          busyRowId={busyRowId}
          batchBusy={batchBusy}
          extractingColumns={extractingCols}
          onSelectTab={(tab) => setActiveCanvasTab(tab)}
          onOpenTable={(id) => {
            setOpenTabIds((prev) => (prev.includes(id) ? prev : [...prev, id]));
            setActiveCanvasTab(id);
          }}
          onCloseTab={(id) => {
            const nextOpen = openTabIds.filter((tid) => tid !== id);
            setOpenTabIds(nextOpen);
            if (activeCanvasTab === id) {
              setActiveCanvasTab(nextOpen[nextOpen.length - 1] ?? "all_files");
            }
          }}
          onDeleteTable={handleDeleteTable}
          onRemoveRow={handleRemoveRow}
          onImportRow={handleImportRow}
          onImportBatch={handleImportBatch}
          onOpenLocalPaper={onOpenPaper}
          onSelectRowDetail={(row) => setDetailRow(row)}
          onOpenCite={(row) => setCiteRow(row)}
          onOpenAddColumns={() => setAddColsOpen(true)}
          onRemoveColumn={handleRemoveColumn}
          onToggleExpandCanvas={() => setExpandedCanvas((prev) => !prev)}
          setMessage={setMessage}
        />

        <PaperDetailSlideOver
          row={detailRow}
          columns={activeTableForDrawer?.columns}
          busy={Boolean(busyRowId)}
          onClose={() => setDetailRow(null)}
          onImportRow={async (row, downloadPdf) => {
            if (!activeTableForDrawer) return;
            await handleImportRow(activeTableForDrawer.id, row, downloadPdf);
          }}
          onOpenLocalPaper={onOpenPaper}
          onOpenCite={(row) => setCiteRow(row)}
        />
      </div>

      <AddColumnsDialog
        open={addColsOpen}
        existingColumns={activeTableForDrawer?.columns ?? []}
        extracting={extractingCols}
        onClose={() => setAddColsOpen(false)}
        onSubmit={handleStreamAddColumns}
      />

      <CitationPopover row={citeRow} onClose={() => setCiteRow(null)} />
    </div>
  );
}
