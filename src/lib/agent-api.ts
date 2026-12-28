import { API_BASE } from "../api";
import type {
  AgentActionProposal,
  AgentApprovalMode,
  AgentEphemeralContext,
  AgentMessage,
  AgentScopeType,
  AgentSession,
  AgentSessionApprovalMode,
  AgentSettings,
  AgentSkill,
  AgentSkillFilesResult,
  AgentSkillListResult,
  AgentSkillValidationResult,
  AgentSseEvent,
  AgentThinkingMode,
  AgentToolMode,
  LLMProviderListResult,
  LLMProviderProfile,
  LLMProviderTestResult,
  LLMRoutingConfig,
  ModelTier,
  PaperTable,
  PaperTableBatchImportResult,
  PaperTableColumnPreset,
  PaperTableImportRowResult,
  PapertableColumnStreamEvent,
  ProviderModelItem,
  SelectableModelsCatalog
} from "../types";

async function agentRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      headers: options.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
      ...options
    });
  } catch (error) {
    throw new Error(
      `无法连接本地后端（${API_BASE}）。请确认本地后端已启动。原始错误：${error instanceof Error ? error.message : String(error)}`
    );
  }
  if (!response.ok) {
    let message = response.statusText;
    try {
      const data = await response.json();
      message = data.detail ?? message;
    } catch {
      message = await response.text();
    }
    throw new Error(message || `请求失败 (${response.status})`);
  }
  return response.json() as Promise<T>;
}

async function consumeSseStream<TEvent>(
  url: string,
  bodyPayload: unknown,
  onEvent: (event: TEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bodyPayload),
      signal
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    if (signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }
    throw new Error(
      `无法连接本地后端（${API_BASE}）。原始错误：${error instanceof Error ? error.message : String(error)}`
    );
  }

  if (!response.ok || !response.body) {
    let message = response.statusText;
    try {
      const data = await response.json();
      message = data.detail ?? message;
    } catch {
      message = await response.text();
    }
    throw new Error(message || `流式请求失败 (${response.status})`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const onAbort = () => {
    void reader.cancel().catch(() => {});
  };
  if (signal) {
    if (signal.aborted) {
      onAbort();
      throw new DOMException("Aborted", "AbortError");
    }
    signal.addEventListener("abort", onAbort, { once: true });
  }

  const dispatchBlock = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (!dataLines.length) {
      return;
    }
    try {
      const parsed = JSON.parse(dataLines.join("\n"));
      onEvent({ event: eventName, data: parsed } as TEvent);
    } catch {
      // Ignore malformed SSE frame
    }
  };

  try {
    for (;;) {
      if (signal?.aborted) {
        throw new DOMException("Aborted", "AbortError");
      }
      const { done, value } = await reader.read();
      if (signal?.aborted) {
        throw new DOMException("Aborted", "AbortError");
      }
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        if (block.trim()) {
          dispatchBlock(block);
        }
      }
    }
    if (buffer.trim()) {
      dispatchBlock(buffer);
    }
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    if (signal?.aborted) {
      throw new DOMException("Aborted", "AbortError");
    }
    const rawMsg = error instanceof Error ? error.message : String(error);
    throw new Error(
      `流式响应连接中断（${API_BASE}）。若模型正在思考或后端刚刚重启，请重试。原始错误：${rawMsg || "network error"}`
    );
  } finally {
    signal?.removeEventListener("abort", onAbort);
  }
}

export type CreateAgentSessionPayload = {
  title?: string;
  scopeType: AgentScopeType;
  scopeId?: number | null;
  pinnedSkillId?: string | null;
  approvalMode?: AgentSessionApprovalMode;
  modelOverride?: string;
};

export type UpdateAgentSessionPayload = {
  title?: string;
  pinnedSkillId?: string | null;
  clearPinnedSkill?: boolean;
  approvalMode?: AgentSessionApprovalMode;
  modelOverride?: string;
  pinned?: boolean;
  archived?: boolean;
  scopeType?: AgentScopeType;
  scopeId?: number | null;
};

export type SaveProviderPayload = {
  id?: string;
  name?: string;
  preset?: string;
  protocol?: "openai_compatible" | "ollama";
  baseUrl?: string;
  apiKey?: string;
  clearApiKey?: boolean;
  apiMode?: "chat_completions" | "responses";
  apiPath?: string;
  authHeaderName?: string;
  authHeaderPrefix?: string;
  extraHeaders?: string;
  extraBody?: string;
  defaultModel?: string;
  models?: Array<string | ProviderModelItem>;
  enabled?: boolean;
  sortOrder?: number;
};

export type SaveRoutingPayload = {
  defaultTier?: ModelTier;
  autoRoutingEnabled?: boolean;
  slots?: Partial<Record<ModelTier, { providerId: string; model: string }>>;
  translation?: { providerId: string; model: string };
  fallbacks?: Array<{ providerId: string; model: string }>;
};

export type SaveAgentSkillPayload = {
  rawMarkdown?: string;
  id?: string;
  name?: string;
  description?: string;
  version?: string;
  author?: string;
  scopes?: AgentScopeType[];
  requiresKnowledgeMode?: boolean;
  slash?: string;
  quickAction?: boolean;
  toolGroups?: string[];
  allowedTools?: string[];
  maxSteps?: number;
  body?: string;
  enabled?: boolean;
};

export const agentApi = {
  getSettings: () => agentRequest<AgentSettings>("/agent/settings"),
  saveSettings: (patch: {
    approvalMode?: AgentApprovalMode;
    toolMode?: AgentToolMode;
    maxSteps?: number;
    skillPythonPath?: string;
  }) => agentRequest<AgentSettings>("/agent/settings", { method: "PUT", body: JSON.stringify(patch) }),

  listSessions: (params: { scopeType?: AgentScopeType; scopeId?: number | null; includeArchived?: boolean; limit?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.scopeType) query.set("scopeType", params.scopeType);
    if (params.scopeId !== undefined && params.scopeId !== null) query.set("scopeId", String(params.scopeId));
    if (params.includeArchived) query.set("includeArchived", "true");
    if (params.limit) query.set("limit", String(params.limit));
    const qs = query.toString();
    return agentRequest<{ items: AgentSession[]; total: number }>(`/agent/sessions${qs ? `?${qs}` : ""}`);
  },

  createSession: (payload: CreateAgentSessionPayload) =>
    agentRequest<AgentSession>("/agent/sessions", { method: "POST", body: JSON.stringify(payload) }),

  updateSession: (sessionId: string, payload: UpdateAgentSessionPayload) =>
    agentRequest<AgentSession>(`/agent/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),

  deleteSession: (sessionId: string) =>
    agentRequest<{ deleted: boolean; id: string }>(`/agent/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE"
    }),

  getSessionMessages: (sessionId: string) =>
    agentRequest<{ session: AgentSession; messages: AgentMessage[] }>(
      `/agent/sessions/${encodeURIComponent(sessionId)}/messages`
    ),

  streamTurn: async (
    sessionId: string,
    payload: {
      input: string;
      skillId?: string | null;
      approvalMode?: AgentSessionApprovalMode | null;
      modelSelection?: string | null;
      thinkingMode?: AgentThinkingMode;
      ephemeralContext?: AgentEphemeralContext;
    },
    onEvent: (event: AgentSseEvent) => void,
    signal?: AbortSignal
  ): Promise<void> =>
    consumeSseStream<AgentSseEvent>(
      `${API_BASE}/agent/sessions/${encodeURIComponent(sessionId)}/turns/stream`,
      payload,
      onEvent,
      signal
    ),

  cancelSessionTurn: (sessionId: string) =>
    agentRequest<{ cancelled: boolean; sessionId: string; cancelledTurns: number }>(
      `/agent/sessions/${encodeURIComponent(sessionId)}/cancel`,
      { method: "POST" }
    ),

  confirmAction: (proposalId: string) =>
    agentRequest<AgentActionProposal>(`/agent/actions/${encodeURIComponent(proposalId)}/confirm`, {
      method: "POST"
    }),

  rejectAction: (proposalId: string) =>
    agentRequest<AgentActionProposal>(`/agent/actions/${encodeURIComponent(proposalId)}/reject`, {
      method: "POST"
    }),

  listSkills: (params: { scope?: AgentScopeType; includeDisabled?: boolean } = {}) => {
    const query = new URLSearchParams();
    if (params.scope) query.set("scope", params.scope);
    if (params.includeDisabled !== undefined) query.set("includeDisabled", String(params.includeDisabled));
    const qs = query.toString();
    return agentRequest<AgentSkillListResult>(`/agent/skills${qs ? `?${qs}` : ""}`);
  },

  createSkill: (payload: SaveAgentSkillPayload) =>
    agentRequest<AgentSkill>("/agent/skills", { method: "POST", body: JSON.stringify(payload) }),

  updateSkill: (skillId: string, payload: SaveAgentSkillPayload) =>
    agentRequest<AgentSkill>(`/agent/skills/${encodeURIComponent(skillId)}`, {
      method: "PUT",
      body: JSON.stringify(payload)
    }),

  toggleSkill: (skillId: string, enabled: boolean) =>
    agentRequest<AgentSkill>(`/agent/skills/${encodeURIComponent(skillId)}/toggle`, {
      method: "PATCH",
      body: JSON.stringify({ enabled })
    }),

  deleteSkill: (skillId: string) =>
    agentRequest<{ deleted: boolean; id: string }>(`/agent/skills/${encodeURIComponent(skillId)}`, {
      method: "DELETE"
    }),

  resetSkill: (skillId: string) =>
    agentRequest<AgentSkill>(`/agent/skills/${encodeURIComponent(skillId)}/reset`, {
      method: "POST"
    }),

  validateSkill: (rawMarkdown: string) =>
    agentRequest<AgentSkillValidationResult>("/agent/skills/validate", {
      method: "POST",
      body: JSON.stringify({ rawMarkdown })
    }),

  importSkill: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return agentRequest<AgentSkill>("/agent/skills/import", { method: "POST", body: form });
  },

  listSkillFiles: (skillId: string) =>
    agentRequest<AgentSkillFilesResult>(`/agent/skills/${encodeURIComponent(skillId)}/files`),

  trustSkill: (skillId: string, acceptedDisclaimer: boolean, disclaimerVersion = "v1") =>
    agentRequest<AgentSkill>(`/agent/skills/${encodeURIComponent(skillId)}/trust`, {
      method: "POST",
      body: JSON.stringify({ acceptedDisclaimer, disclaimerVersion })
    }),

  revokeSkillTrust: (skillId: string) =>
    agentRequest<AgentSkill>(`/agent/skills/${encodeURIComponent(skillId)}/trust`, {
      method: "DELETE"
    }),

  reloadSkills: () =>
    agentRequest<{ reloaded: boolean; total: number; skillsDir: string; items: AgentSkill[] }>("/agent/skills/reload", {
      method: "POST"
    }),

  exportSkillUrl: (skillId: string) => `${API_BASE}/agent/skills/${encodeURIComponent(skillId)}/export.md`,

  // Multi-provider pool & model routing
  listProviders: () => agentRequest<LLMProviderListResult>("/agent/providers"),
  createProvider: (payload: SaveProviderPayload) =>
    agentRequest<LLMProviderProfile>("/agent/providers", { method: "POST", body: JSON.stringify(payload) }),
  updateProvider: (providerId: string, payload: SaveProviderPayload) =>
    agentRequest<LLMProviderProfile>(`/agent/providers/${encodeURIComponent(providerId)}`, {
      method: "PUT",
      body: JSON.stringify(payload)
    }),
  deleteProvider: (providerId: string) =>
    agentRequest<{ deleted: boolean; id: string }>(`/agent/providers/${encodeURIComponent(providerId)}`, {
      method: "DELETE"
    }),
  testProvider: (providerId: string, model?: string) =>
    agentRequest<LLMProviderTestResult>(`/agent/providers/${encodeURIComponent(providerId)}/test`, {
      method: "POST",
      body: JSON.stringify(model ? { model } : {})
    }),
  testAllProviders: () =>
    agentRequest<{ items: LLMProviderTestResult[]; total: number }>("/agent/providers/test-all", { method: "POST" }),
  fetchProviderModels: (providerId: string) =>
    agentRequest<{
      providerId: string;
      ok: boolean;
      elapsedMs: number;
      models: Array<{ id: string; ownedBy?: string | null }>;
      message: string;
    }>(`/agent/providers/${encodeURIComponent(providerId)}/models`, { method: "POST" }),
  getRouting: () => agentRequest<LLMRoutingConfig>("/agent/routing"),
  saveRouting: (payload: SaveRoutingPayload) =>
    agentRequest<LLMRoutingConfig>("/agent/routing", { method: "PUT", body: JSON.stringify(payload) }),
  listSelectableModels: () => agentRequest<SelectableModelsCatalog>("/agent/models"),
  exportProviders: () =>
    agentRequest<{
      version: number;
      providers: SaveProviderPayload[];
      routing: LLMRoutingConfig;
      embedding?: Record<string, unknown>;
      reranker?: Record<string, unknown>;
      defaultLanguage?: string;
    }>("/agent/providers/export", { method: "POST" }),
  importProviders: (payload: {
    providers: SaveProviderPayload[];
    routing?: SaveRoutingPayload;
    embedding?: Record<string, unknown>;
    reranker?: Record<string, unknown>;
    defaultLanguage?: string;
  }) =>
    agentRequest<{
      imported: number;
      items: LLMProviderProfile[];
      routing: LLMRoutingConfig;
      retrievalImported?: boolean;
      embedding?: Record<string, unknown>;
      reranker?: Record<string, unknown>;
    }>("/agent/providers/import", { method: "POST", body: JSON.stringify(payload) }),

  // Literature Search Papertables
  listSessionPapertables: (sessionId: string) =>
    agentRequest<{ items: PaperTable[]; total: number }>(
      `/agent/sessions/${encodeURIComponent(sessionId)}/papertables`
    ),
  getPapertable: (tableId: string) =>
    agentRequest<PaperTable>(`/agent/papertables/${encodeURIComponent(tableId)}`),
  updatePapertable: (tableId: string, payload: { name?: string; title?: string }) =>
    agentRequest<PaperTable>(`/agent/papertables/${encodeURIComponent(tableId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  deletePapertable: (tableId: string) =>
    agentRequest<{ deleted: boolean; id: string }>(`/agent/papertables/${encodeURIComponent(tableId)}`, {
      method: "DELETE"
    }),
  deletePapertableRow: (tableId: string, rowId: string) =>
    agentRequest<PaperTable>(
      `/agent/papertables/${encodeURIComponent(tableId)}/rows/${encodeURIComponent(rowId)}`,
      { method: "DELETE" }
    ),
  importPapertableRow: (
    tableId: string,
    rowId: string,
    options: { downloadPdf?: boolean; buildKnowledge?: boolean } = {}
  ) =>
    agentRequest<PaperTableImportRowResult>(
      `/agent/papertables/${encodeURIComponent(tableId)}/rows/${encodeURIComponent(rowId)}/import`,
      {
        method: "POST",
        body: JSON.stringify({
          downloadPdf: Boolean(options.downloadPdf),
          buildKnowledge: options.buildKnowledge ?? true
        })
      }
    ),
  importPapertableBatch: (
    tableId: string,
    payload: { rowIds: string[]; downloadPdf?: boolean; buildKnowledge?: boolean }
  ) =>
    agentRequest<PaperTableBatchImportResult>(
      `/agent/papertables/${encodeURIComponent(tableId)}/import-batch`,
      {
        method: "POST",
        body: JSON.stringify({
          rowIds: payload.rowIds,
          downloadPdf: Boolean(payload.downloadPdf),
          buildKnowledge: payload.buildKnowledge ?? true
        })
      }
    ),
  listPapertableColumnPresets: () =>
    agentRequest<{ items: PaperTableColumnPreset[] }>("/agent/papertables/columns/presets"),
  streamAddPapertableColumns: (
    tableId: string,
    payload: {
      columns: Array<{ key?: string; label: string; description?: string }>;
      overwrite?: boolean;
    },
    onEvent: (event: PapertableColumnStreamEvent) => void,
    signal?: AbortSignal
  ) =>
    consumeSseStream<PapertableColumnStreamEvent>(
      `${API_BASE}/agent/papertables/${encodeURIComponent(tableId)}/columns/stream`,
      payload,
      onEvent,
      signal
    ),
  deletePapertableColumn: (tableId: string, columnKey: string) =>
    agentRequest<PaperTable>(
      `/agent/papertables/${encodeURIComponent(tableId)}/columns/${encodeURIComponent(columnKey)}`,
      { method: "DELETE" }
    ),
  filterPapertable: (tableId: string, payload: Record<string, unknown>) =>
    agentRequest<{
      ok: boolean;
      papertable: PaperTable;
      createdNew: boolean;
      beforeCount: number;
      afterCount: number;
      removedCount: number;
      message: string;
    }>(`/agent/papertables/${encodeURIComponent(tableId)}/filter`, {
      method: "POST",
      body: JSON.stringify(payload)
    })
};
