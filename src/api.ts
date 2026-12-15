import type {
  Annotation,
  AnnotationPayload,
  AnnotationUpdate,
  BatchMetadataEnrichmentResult,
  BatchPaperUpdateResult,
  DiscoveryBatchImportResult,
  DiscoveryCandidate,
  DiscoveryCandidateBatchUpdatePayload,
  DiscoveryCandidatePoolItem,
  DiscoveryCandidateUpdatePayload,
  DiscoveryClearCandidatesResult,
  DiscoveryPdfCheckResult,
  DiscoveryProfile,
  DiscoveryProfilePayload,
  DiscoveryRefreshAllResult,
  DiscoveryRefreshResult,
  DiscoverySearchResult,
  EmbeddingTestResult,
  LibraryHealth,
  KnowledgeChunkListResult,
  KnowledgeChunkStatus,
  KnowledgeDataSummary,
  KnowledgeEmbeddingRebuildResult,
  KnowledgeEmbeddingStatus,
  KnowledgeQuestionAnswer,
  LibrarySearchResult,
  LLMModelListResult,
  LLMTestResult,
  MetadataCandidateResult,
  LinkImportResult,
  MetadataEnrichmentResult,
  MendeleyOAuthStatus,
  Paper,
  PaperContextSearchResult,
  PaperFacets,
  PaperKnowledgeStatus,
  PaperQuestionAnswer,
  PaperSectionsResult,
  PaperTitleInferenceResult,
  PaperUpdate,
  ResearchTopic,
  ResearchTopicBatchPapersResult,
  ResearchTopicPayload,
  ResearchTopicPaperPayload,
  ResearchTopicQuestionAnswer,
  ReportPromptPreview,
  ReadingReportVersion,
  RemoteFileDownloadResult,
  RerankerTestResult,
  ReportTemplateSettings,
  ReportTemplateValidation,
  Settings,
  SyncDiagnostics,
  SyncHistoryItem,
  SyncResult,
  WorkspaceMode
} from "./types";

export const API_BASE = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8765";

export type PaperListFilters = {
  query?: string;
  source?: string;
  readStatus?: string;
  tag?: string;
  collection?: string;
  year?: string;
  hasFile?: string;
};

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      headers: options.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
      ...options
    });
  } catch (error) {
    if ((error instanceof DOMException || error instanceof Error) && error.name === "AbortError") {
      throw error;
    }
    throw new Error(`无法连接本地后端（${API_BASE}）。请确认本地后端已启动，或检查该地址对应端口是否被占用。原始错误：${error instanceof Error ? error.message : String(error)}`);
  }
  if (!response.ok) {
    let message = response.statusText;
    try {
      const data = await response.json();
      message = data.detail ?? message;
    } catch {
      message = await response.text();
    }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string; dataDir: string }>("/health"),
  listPapers: (filters: PaperListFilters = {}) => {
    const params = new URLSearchParams();
    if (filters.query) params.set("query", filters.query);
    if (filters.source) params.set("source", filters.source);
    if (filters.readStatus) params.set("readStatus", filters.readStatus);
    if (filters.tag) params.set("tag", filters.tag);
    if (filters.collection) params.set("collection", filters.collection);
    if (filters.year) params.set("year", filters.year);
    if (filters.hasFile) params.set("hasFile", filters.hasFile);
    const suffix = params.toString();
    return request<Paper[]>(`/papers${suffix ? `?${suffix}` : ""}`);
  },
    getPaperFacets: () => request<PaperFacets>("/papers/facets"),
    getLibraryHealth: () => request<LibraryHealth>("/library-health"),
    getLibraryIndexStatus: () => request<LibrarySearchResult["index"]>("/library/index/status"),
    rebuildLibraryIndex: () => request<LibrarySearchResult["index"]>("/library/index/rebuild", { method: "POST" }),
    getKnowledgeChunkStatus: () => request<KnowledgeChunkStatus>("/knowledge/chunks/status"),
    getKnowledgeEmbeddingStatus: () => request<KnowledgeEmbeddingStatus>("/knowledge/embeddings/status"),
    getKnowledgeDataSummary: () => request<KnowledgeDataSummary>("/knowledge/data-summary"),
    clearKnowledgeIndex: () => request<{ cleared: boolean; deleted: KnowledgeDataSummary; summary: KnowledgeDataSummary }>("/knowledge/index", { method: "DELETE" }),
    getPaperKnowledgeStatus: (paperId: number) => request<PaperKnowledgeStatus>(`/papers/${paperId}/knowledge-status`),
    listKnowledgeChunks: (filters: { paperId?: number | null; sourceType?: string; query?: string; limit?: number } = {}) => {
      const params = new URLSearchParams();
      if (filters.paperId) params.set("paperId", String(filters.paperId));
      if (filters.sourceType && filters.sourceType !== "all") params.set("sourceType", filters.sourceType);
      if (filters.query) params.set("query", filters.query);
      if (filters.limit) params.set("limit", String(filters.limit));
      const suffix = params.toString();
      return request<KnowledgeChunkListResult>(`/knowledge/chunks${suffix ? `?${suffix}` : ""}`);
    },
    searchKnowledgeChunks: (query: string, sourceType = "all", limit = 20, paperId?: number | null) =>
      request<KnowledgeChunkListResult>("/knowledge/chunks/search", { method: "POST", body: JSON.stringify({ query, sourceType, limit, paperId }) }),
    semanticSearchKnowledgeChunks: (query: string, sourceType = "all", limit = 20, paperId?: number | null) =>
      request<KnowledgeChunkListResult>("/knowledge/embeddings/search", { method: "POST", body: JSON.stringify({ query, sourceType, limit, paperId }) }),
    hybridSearchKnowledgeChunks: (query: string, sourceType = "all", limit = 20, paperId?: number | null) =>
      request<KnowledgeChunkListResult>("/knowledge/hybrid-search", { method: "POST", body: JSON.stringify({ query, sourceType, limit, paperId }) }),
    askKnowledgeBase: (question: string, sourceType = "all", limit = 8) =>
      request<KnowledgeQuestionAnswer>("/knowledge/ask", { method: "POST", body: JSON.stringify({ question, sourceType, limit }) }),
    rebuildKnowledgeChunks: () => request<KnowledgeChunkStatus>("/knowledge/chunks/rebuild", { method: "POST" }),
    rebuildPaperKnowledgeChunks: (paperId: number) =>
      request<KnowledgeChunkStatus>("/knowledge/chunks/rebuild-paper", { method: "POST", body: JSON.stringify({ paperId }) }),
    rebuildKnowledgeEmbeddings: (payload: { paperId?: number | null; limit?: number; force?: boolean } = {}, signal?: AbortSignal) =>
      request<KnowledgeEmbeddingRebuildResult>("/knowledge/embeddings/rebuild", { method: "POST", body: JSON.stringify(payload), signal }),
    searchLibrary: (query: string, scope = "all", limit = 30) =>
      request<LibrarySearchResult>("/library/search", { method: "POST", body: JSON.stringify({ query, scope, limit }) }),
    listResearchTopics: () => request<ResearchTopic[]>("/research-topics"),
    createResearchTopic: (payload: ResearchTopicPayload) =>
      request<ResearchTopic>("/research-topics", { method: "POST", body: JSON.stringify(payload) }),
    getResearchTopic: (topicId: number) => request<ResearchTopic>(`/research-topics/${topicId}`),
    updateResearchTopic: (topicId: number, payload: ResearchTopicPayload) =>
      request<ResearchTopic>(`/research-topics/${topicId}`, { method: "PATCH", body: JSON.stringify(payload) }),
    deleteResearchTopic: (topicId: number) => request<{ deleted: boolean; id: number }>(`/research-topics/${topicId}`, { method: "DELETE" }),
    addResearchTopicPaper: (topicId: number, payload: ResearchTopicPaperPayload) =>
      request<ResearchTopic>(`/research-topics/${topicId}/papers`, { method: "POST", body: JSON.stringify(payload) }),
    addResearchTopicPapersBatch: (topicId: number, paperIds: number[], note?: string | null) =>
      request<ResearchTopicBatchPapersResult>(`/research-topics/${topicId}/papers/batch`, { method: "POST", body: JSON.stringify({ paperIds, note }) }),
    updateResearchTopicPaperNote: (topicId: number, paperId: number, note?: string | null) =>
      request<ResearchTopic>(`/research-topics/${topicId}/papers/${paperId}`, { method: "PATCH", body: JSON.stringify({ note }) }),
    removeResearchTopicPaper: (topicId: number, paperId: number) =>
      request<{ deleted: boolean; topicId: number; paperId: number }>(`/research-topics/${topicId}/papers/${paperId}`, { method: "DELETE" }),
    saveResearchTopicSummary: (topicId: number, content: string) =>
      request<ResearchTopic>(`/research-topics/${topicId}/summary`, { method: "PUT", body: JSON.stringify({ content }) }),
    generateResearchTopicSummary: (topicId: number) =>
      request<ResearchTopic>(`/research-topics/${topicId}/summary/generate`, { method: "POST" }),
    askResearchTopic: (topicId: number, question: string, sourceType = "all", limit = 8) =>
      request<ResearchTopicQuestionAnswer>(`/research-topics/${topicId}/ask`, { method: "POST", body: JSON.stringify({ question, sourceType, limit }) }),
    searchResearchTopicKnowledge: (topicId: number, query: string, sourceType = "all", limit = 20) =>
      request<KnowledgeChunkListResult>(`/research-topics/${topicId}/knowledge/search`, { method: "POST", body: JSON.stringify({ query, sourceType, limit }) }),
    semanticSearchResearchTopicKnowledge: (topicId: number, query: string, sourceType = "all", limit = 20) =>
      request<KnowledgeChunkListResult>(`/research-topics/${topicId}/knowledge/semantic-search`, { method: "POST", body: JSON.stringify({ query, sourceType, limit }) }),
    hybridSearchResearchTopicKnowledge: (topicId: number, query: string, sourceType = "all", limit = 20) =>
      request<KnowledgeChunkListResult>(`/research-topics/${topicId}/knowledge/hybrid-search`, { method: "POST", body: JSON.stringify({ query, sourceType, limit }) }),
  searchDiscovery: (query: string, source = "auto", limit = 10, yearFrom?: number, yearTo?: number, arxivCategory?: string, sort = "submitted-desc") =>
    request<DiscoverySearchResult>("/discovery/search", { method: "POST", body: JSON.stringify({ query, source, limit, yearFrom, yearTo, arxivCategory, sort }) }),
  listDiscoveryProfiles: () => request<DiscoveryProfile[]>("/discovery/profiles"),
  createDiscoveryProfile: (profile: DiscoveryProfilePayload) =>
    request<DiscoveryProfile>("/discovery/profiles", { method: "POST", body: JSON.stringify(profile) }),
  updateDiscoveryProfile: (profileId: number, profile: DiscoveryProfilePayload) =>
    request<DiscoveryProfile>(`/discovery/profiles/${profileId}`, { method: "PATCH", body: JSON.stringify(profile) }),
  deleteDiscoveryProfile: (profileId: number) => request<{ deleted: boolean; id: number }>(`/discovery/profiles/${profileId}`, { method: "DELETE" }),
  refreshDiscoveryProfile: (profileId: number) => request<DiscoveryRefreshResult>(`/discovery/profiles/${profileId}/refresh`, { method: "POST" }),
  refreshAllDiscoveryProfiles: () => request<DiscoveryRefreshAllResult>("/discovery/profiles/refresh-all", { method: "POST" }),
  clearDiscoveryProfileCandidates: (profileId: number, mode: "unkept" | "ignored" | "all" = "unkept") =>
    request<DiscoveryClearCandidatesResult>(`/discovery/profiles/${profileId}/clear-candidates`, {
      method: "POST",
      body: JSON.stringify({ mode })
    }),
  listDiscoveryCandidates: (filters: {
    profileId?: number | null;
    status?: string;
    query?: string;
    hideIgnored?: boolean;
    onlyOpenAccess?: boolean;
    onlyWithPdf?: boolean;
    sort?: string;
    limit?: number;
  } = {}) => {
    const params = new URLSearchParams();
    if (filters.profileId) params.set("profileId", String(filters.profileId));
    if (filters.status) params.set("status", filters.status);
    if (filters.query) params.set("query", filters.query);
    if (filters.hideIgnored) params.set("hideIgnored", "true");
    if (filters.onlyOpenAccess) params.set("onlyOpenAccess", "true");
    if (filters.onlyWithPdf) params.set("onlyWithPdf", "true");
    if (filters.sort) params.set("sort", filters.sort);
    if (filters.limit) params.set("limit", String(filters.limit));
    const suffix = params.toString();
    return request<DiscoveryCandidatePoolItem[]>(`/discovery/candidates${suffix ? `?${suffix}` : ""}`);
  },
  updateDiscoveryCandidate: (candidateId: number, payload: DiscoveryCandidateUpdatePayload) =>
    request<DiscoveryCandidatePoolItem>(`/discovery/candidates/${candidateId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  batchUpdateDiscoveryCandidates: (payload: DiscoveryCandidateBatchUpdatePayload) =>
    request<{ updated: number; status: string; candidates: DiscoveryCandidatePoolItem[] }>("/discovery/candidates/batch", { method: "PATCH", body: JSON.stringify(payload) }),
  importDiscoveryCandidate: (candidate: DiscoveryCandidate, downloadPdf = false, candidateId?: number | null, buildKnowledge = false) =>
    request<LinkImportResult>("/discovery/import", { method: "POST", body: JSON.stringify({ candidate, downloadPdf, candidateId, buildKnowledge }) }),
  importDiscoveryCandidatesBatch: (candidates: DiscoveryCandidate[], downloadPdf = false, candidateIds?: number[], buildKnowledge = false) =>
    request<DiscoveryBatchImportResult>("/discovery/import/batch", { method: "POST", body: JSON.stringify({ candidates, downloadPdf, candidateIds, buildKnowledge }) }),
  checkDiscoveryPdf: (candidate: DiscoveryCandidate, candidateId?: number | null) =>
    request<{ result: DiscoveryPdfCheckResult; candidate?: DiscoveryCandidatePoolItem | null }>("/discovery/pdf-check", {
      method: "POST",
      body: JSON.stringify({ candidate, candidateId })
    }),
  checkDiscoveryCandidatePdf: (candidateId: number) =>
    request<{ result: DiscoveryPdfCheckResult; candidate: DiscoveryCandidatePoolItem }>(`/discovery/candidates/${candidateId}/pdf-check`, { method: "POST" }),
  getPaper: (id: number) => request<Paper>(`/papers/${id}`),
  deletePaper: (id: number) =>
    request<{ deleted: boolean; id: number; title: string; fileRecords: number; removedFiles: number; skippedFiles: number }>(`/papers/${id}`, { method: "DELETE" }),
  updatePaper: (id: number, payload: PaperUpdate) => request<Paper>(`/papers/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  inferPaperTitle: (id: number, apply = false) =>
    request<PaperTitleInferenceResult>(`/papers/${id}/infer-title?apply=${apply ? "true" : "false"}`, { method: "POST" }),
  batchUpdatePapers: (payload: { paperIds: number[]; readStatus?: string; addTags?: string[]; addCollections?: string[] }) =>
    request<BatchPaperUpdateResult>("/papers/batch", { method: "PATCH", body: JSON.stringify(payload) }),
  previewMetadata: (id: number, source = "auto") =>
    request<MetadataCandidateResult>(`/papers/${id}/metadata-candidate`, { method: "POST", body: JSON.stringify({ source }) }),
  enrichMetadata: (id: number, source = "auto", force = false) =>
    request<MetadataEnrichmentResult>(`/papers/${id}/enrich-metadata`, { method: "POST", body: JSON.stringify({ source, force }) }),
  enrichMetadataBatch: (paperIds: number[], source = "auto", force = false, limit = 20) =>
    request<BatchMetadataEnrichmentResult>("/papers/enrich-metadata/batch", { method: "POST", body: JSON.stringify({ paperIds, source, force, limit }) }),
  detectZotero: (path?: string) => request<{ path: string; exists: boolean; readable: boolean; paperCount: number; annotationCount: number; message: string }>("/zotero/detect", { method: "POST", body: JSON.stringify({ path }) }),
  importZotero: (path?: string) => request<SyncResult>("/zotero/import", { method: "POST", body: JSON.stringify({ path }) }),
  detectMendeley: (path?: string) =>
    request<{ path: string; exists: boolean; readable: boolean; databaseCount: number; paperCount: number; fileCount: number; message: string }>("/mendeley/detect", {
      method: "POST",
      body: JSON.stringify({ path })
    }),
  importMendeleyLocal: (path?: string) =>
    request<SyncResult>("/mendeley/import-local", {
      method: "POST",
      body: JSON.stringify({ path })
    }),
  getMendeleyOAuthStatus: () => request<MendeleyOAuthStatus>("/mendeley/oauth/status"),
  connectMendeleyOAuth: () => request<{ authorizationUrl: string; redirectUri: string }>("/mendeley/oauth/connect", { method: "POST" }),
  disconnectMendeleyOAuth: () => request<{ connected: boolean }>("/mendeley/oauth/disconnect", { method: "POST" }),
  syncMendeleyApi: (downloadFiles = false) =>
    request<SyncResult>("/mendeley/sync", {
      method: "POST",
      body: JSON.stringify({ downloadFiles })
    }),
  getSyncHistory: (limit = 10) => request<SyncHistoryItem[]>(`/sync-history?limit=${limit}`),
  getSyncDiagnostics: () => request<SyncDiagnostics>("/sync-diagnostics"),
  importPdf: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Paper>("/papers/import/pdf", { method: "POST", body: form });
  },
  attachPdf: (paperId: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Paper>(`/papers/${paperId}/files`, { method: "POST", body: form });
  },
  downloadArxivPdf: (paperId: number) =>
    request<LinkImportResult>(`/papers/${paperId}/download-arxiv-pdf`, { method: "POST" }),
  downloadMendeleyFile: (paperId: number, fileId: number) =>
    request<RemoteFileDownloadResult>(`/papers/${paperId}/files/${fileId}/download-mendeley`, { method: "POST" }),
  importMetadata: (format: string, content: string) =>
    request<{ imported: number }>("/papers/import/metadata", {
      method: "POST",
      body: JSON.stringify({ format, content })
    }),
  importLink: (value: string) =>
    request<LinkImportResult>("/papers/import/link", {
      method: "POST",
      body: JSON.stringify({ value })
    }),
  parsePaper: (paperId: number) => request<Paper & { parsedFiles?: number }>(`/papers/${paperId}/parse`, { method: "POST" }),
  listPaperSections: (paperId: number) => request<PaperSectionsResult>(`/papers/${paperId}/sections`),
  parsePaperSections: (paperId: number) => request<PaperSectionsResult>(`/papers/${paperId}/sections/parse`, { method: "POST" }),
  saveAnnotation: (paperId: number, payload: AnnotationPayload) =>
    request<Annotation>(`/papers/${paperId}/annotations`, { method: "POST", body: JSON.stringify(payload) }),
  updateAnnotation: (paperId: number, annotationId: number, payload: AnnotationUpdate) =>
    request<Annotation>(`/papers/${paperId}/annotations/${annotationId}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteAnnotation: (paperId: number, annotationId: number) =>
    request<{ deleted: boolean; id: number }>(`/papers/${paperId}/annotations/${annotationId}`, { method: "DELETE" }),
  translateSelection: (paperId: number, text: string, targetLanguage?: string) =>
    request<{ translation: string; provider: string; model: string }>(`/papers/${paperId}/translate-selection`, {
      method: "POST",
      body: JSON.stringify({ text, targetLanguage })
    }),
  translateSelectionStream: async (
    paperId: number,
    text: string,
    targetLanguage: string | undefined,
    onDelta: (delta: string) => void,
    signal?: AbortSignal
  ): Promise<{ translation: string; provider: string; model: string }> => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE}/papers/${paperId}/translate-selection/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, targetLanguage }),
        signal
      });
    } catch (error) {
      throw new Error(`无法连接本地后端（${API_BASE}）。请确认本地后端已启动，或检查该地址对应端口是否被占用。原始错误：${error instanceof Error ? error.message : String(error)}`);
    }
    if (!response.ok || !response.body) {
      let message = response.statusText;
      try {
        const data = await response.json();
        message = data.detail ?? message;
      } catch {
        message = await response.text();
      }
      throw new Error(message);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let translation = "";
    let provider = "";
    let model = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop() ?? "";
      for (const event of events) {
        const line = event.split("\n").find((entry) => entry.startsWith("data:"));
        if (!line) {
          continue;
        }
        let data: { delta?: string; done?: boolean; provider?: string; model?: string; error?: string };
        try {
          data = JSON.parse(line.slice(5).trim());
        } catch {
          continue;
        }
        if (data.error) {
          throw new Error(data.error);
        }
        if (data.delta) {
          translation += data.delta;
          onDelta(data.delta);
        }
        if (data.done) {
          provider = data.provider ?? "";
          model = data.model ?? "";
        }
      }
    }
    return { translation, provider, model };
  },
  askPaper: (paperId: number, question: string, useSemanticEvidence = false) =>
    request<PaperQuestionAnswer>(`/papers/${paperId}/ask`, {
      method: "POST",
      body: JSON.stringify({ question, useSemanticEvidence })
    }),
  searchPaperContext: (paperId: number, query: string, scope = "all", limit = 8) =>
    request<PaperContextSearchResult>(`/papers/${paperId}/context-search`, {
      method: "POST",
      body: JSON.stringify({ query, scope, limit })
    }),
  generatePreRead: (paperId: number) => request<Paper>(`/papers/${paperId}/pre-read`, { method: "POST" }),
  generateReport: (paperId: number) => request<Paper>(`/papers/${paperId}/report`, { method: "POST" }),
  saveReport: (paperId: number, kind: string, content: string) =>
    request<Paper>(`/papers/${paperId}/report/${kind}`, { method: "PUT", body: JSON.stringify({ content }) }),
  finalizeReport: (paperId: number, kind: string) => request<Paper>(`/papers/${paperId}/report/${kind}/finalize`, { method: "POST" }),
  previewReportPrompt: (paperId: number, kind: string) => request<ReportPromptPreview>(`/papers/${paperId}/report/${kind}/prompt-preview`),
  listReportVersions: (paperId: number, kind: string) => request<ReadingReportVersion[]>(`/papers/${paperId}/report/${kind}/versions`),
  restoreReportVersion: (paperId: number, kind: string, versionId: number) =>
    request<Paper>(`/papers/${paperId}/report/${kind}/versions/${versionId}/restore`, { method: "POST" }),
  getSettings: () => request<Settings>("/settings"),
  saveWorkspaceMode: (workspaceMode: WorkspaceMode) =>
    request<{ workspaceMode: WorkspaceMode }>("/settings/workspace", { method: "PUT", body: JSON.stringify({ workspaceMode }) }),
  saveSettings: (settings: Settings) => request<Settings>("/settings/llm", { method: "POST", body: JSON.stringify(settings) }),
  testLLMSettings: (settings: Settings) => request<LLMTestResult>("/settings/llm/test", { method: "POST", body: JSON.stringify(settings) }),
  testEmbeddingSettings: (settings: Settings) => request<EmbeddingTestResult>("/settings/embedding/test", { method: "POST", body: JSON.stringify(settings) }),
  testRerankerSettings: (settings: Settings) => request<RerankerTestResult>("/settings/reranker/test", { method: "POST", body: JSON.stringify(settings) }),
  listLLMModels: (settings: Settings) => request<LLMModelListResult>("/settings/llm/models", { method: "POST", body: JSON.stringify(settings) }),
  getReportTemplates: () => request<ReportTemplateSettings>("/settings/report-templates"),
  validateReportTemplates: (templates: ReportTemplateSettings) =>
    request<ReportTemplateValidation>("/settings/report-templates/validate", { method: "POST", body: JSON.stringify(templates) }),
  saveReportTemplates: (templates: ReportTemplateSettings) =>
    request<ReportTemplateSettings>("/settings/report-templates", { method: "PUT", body: JSON.stringify(templates) }),
  resetReportTemplates: () => request<ReportTemplateSettings>("/settings/report-templates/reset", { method: "POST" }),
  fileUrl: (fileId: number) => `${API_BASE}/files/${fileId}`,
  reportUrl: (paperId: number, kind: string) => `${API_BASE}/papers/${paperId}/report/${kind}.md`,
  paperArchiveUrl: (paperId: number) => `${API_BASE}/papers/${paperId}/export/full.md`,
  bibtexUrl: () => `${API_BASE}/export/bibtex`,
  risUrl: () => `${API_BASE}/export/ris`,
  cslJsonUrl: () => `${API_BASE}/export/csl-json`
};
