export type Author = {
  name: string;
  role?: string;
};

export type PaperFile = {
  id: number;
  paper_id: number;
  path: string;
  original_name?: string;
  mime_type?: string;
  file_hash?: string;
  page_count?: number;
  source: string;
  parse_status: string;
  parsed_text?: string;
};

export type Annotation = {
  id: number;
  paper_id: number;
  file_id?: number;
  text: string;
  translation?: string;
  note?: string;
  page_number?: number;
  color: string;
  source: string;
  created_at: string;
  updated_at: string;
  position?: unknown;
  merged?: boolean;
};

export type AnnotationPayload = {
  fileId?: number | null;
  text: string;
  translation?: string | null;
  note?: string | null;
  pageNumber?: number | null;
  color?: string;
  position?: unknown | null;
};

export type AnnotationUpdate = Partial<AnnotationPayload>;

export type ReadingReport = {
  id: number;
  paper_id: number;
  kind: string;
  content: string;
  provider?: string;
  model?: string;
  status: "draft" | "final";
  finalized_at?: string;
  updated_at: string;
};

export type ReadingReportVersion = {
  id: number;
  report_id?: number;
  paper_id: number;
  kind: string;
  content: string;
  provider?: string;
  model?: string;
  status: "draft" | "final";
  finalized_at?: string;
  reason: string;
  created_at: string;
};

export type ReportPromptPreview = {
  paperId: number;
  kind: "pre_read" | "reading_report" | string;
  systemPrompt: string;
  userPrompt: string;
  stats: {
    systemChars: number;
    userChars: number;
    totalChars: number;
    files: number;
    parsedFiles: number;
    annotations: number;
    hasAbstract: boolean;
  };
  checks: Array<{
    key: string;
    status: "ok" | "warning" | "danger" | "muted" | string;
    title: string;
    detail: string;
  }>;
};

export type PaperQuestionAnswer = {
  paperId: number;
  question: string;
  answer: string;
  provider: string;
  model: string;
  stats: {
    promptChars: number;
    files: number;
    parsedFiles: number;
    sections?: number;
    annotations: number;
    semanticEvidence?: number;
    semanticWarning?: boolean;
    hasAbstract: boolean;
  };
  semanticEvidence?: KnowledgeChunkItem[];
  semanticWarning?: string | null;
};

export type PaperContextSearchItem = {
  type: "metadata" | "text" | "section" | "annotation" | "report" | string;
  title: string;
  snippet: string;
  score: number;
  fileId?: number;
  fileName?: string;
  sectionId?: number;
  annotationId?: number;
  reportKind?: string;
  pageNumber?: number;
  source?: string;
};

export type PaperContextSearchResult = {
  paperId: number;
  query: string;
  scope: string;
  total: number;
  results: PaperContextSearchItem[];
};

export type PaperSection = {
  id: number;
  paperId: number;
  fileId?: number | null;
  fileName?: string | null;
  title: string;
  level: number;
  order: number;
  pageStart?: number | null;
  pageEnd?: number | null;
  text: string;
  source: string;
  createdAt: string;
  updatedAt: string;
};

export type PaperSectionsResult = {
  paperId: number;
  total: number;
  created?: number;
  knowledge?: AutoKnowledgeResult | null;
  sections: PaperSection[];
};

export type LibrarySearchItem = {
  paperId: number;
  paperTitle?: string;
  type: "metadata" | "text" | "annotation" | "report" | string;
  title: string;
  snippet: string;
  score: number;
  fileId?: number;
  fileName?: string;
  sectionId?: number;
  annotationId?: number;
  reportKind?: string;
  pageNumber?: number;
  source?: string;
  updatedAt?: string;
  index?: "fts" | "like" | string;
};

export type LibrarySearchIndexStatus = {
  available: boolean;
  rebuilt?: boolean;
  documents: number;
  sourceSignature?: string;
  indexedSignature?: string | null;
  stale?: boolean;
  mode?: "fts" | "like" | string;
  message?: string;
};

export type LibrarySearchResult = {
  query: string;
  scope: string;
  total: number;
  counts: Record<string, number>;
  index?: LibrarySearchIndexStatus;
  results: LibrarySearchItem[];
};

export type KnowledgeChunkStatus = {
  chunks: number;
  papers: number;
  byType: Record<string, number>;
  sourceSignature?: string;
  indexedSignature?: string | null;
  stale: boolean;
  rebuilt?: boolean;
  paperId?: number;
  paperChunks?: number;
};

export type KnowledgeChunkItem = {
  id: number;
  paperId: number;
  paperTitle: string;
  sourceType: "metadata" | "text" | "section" | "annotation" | "report" | string;
  sourceId: number;
  chunkIndex: number;
  fileId?: number | null;
  fileName?: string | null;
  pageNumber?: number | null;
  pageEnd?: number | null;
  sectionTitle?: string | null;
  title: string;
  content: string;
  snippet?: string;
  score?: number;
  keywordScore?: number;
  semanticScore?: number;
  hybridScore?: number;
  rerankScore?: number;
  contentHash: string;
  metadata: Record<string, unknown>;
  sourceUpdatedAt?: string | null;
  createdAt: string;
  updatedAt: string;
};

export type KnowledgeChunkListResult = {
  query?: string;
  total: number;
  limit: number;
  status: KnowledgeChunkStatus;
  embedding?: KnowledgeEmbeddingStatus;
  semanticWarning?: string | null;
  rerank?: {
    enabled: boolean;
    applied: boolean;
    model?: string;
    candidateCount?: number;
    warning?: string | null;
  };
  items: KnowledgeChunkItem[];
};

export type KnowledgeEmbeddingStatus = {
  configured: boolean;
  configurationError?: string | null;
  provider: "openai_compatible" | "ollama" | "local" | "disabled" | string;
  model: string;
  dimension: number;
  baseUrl?: string;
  path?: string;
  batchSize: number;
  apiKeySet: boolean;
  rerankerEnabled?: boolean;
  rerankerConfigured?: boolean;
  rerankerModel?: string;
  chunks: number;
  papers: number;
  embedded: number;
  pending: number;
  failed: number;
  staleEmbeddings: number;
  stale: boolean;
  byType: Record<string, number>;
  failedSamples?: Array<{
    chunkId: number;
    paperId: number;
    paperTitle: string;
    title?: string | null;
    sourceType?: string | null;
    error: string;
    updatedAt?: string | null;
  }>;
};

export type PaperKnowledgeStatus = {
  paperId: number;
  chunk: KnowledgeChunkStatus;
  embedding: KnowledgeEmbeddingStatus;
  ready: boolean;
  canIndex: boolean;
  semanticReady: boolean;
};

export type KnowledgeEmbeddingRebuildResult = {
  generated: number;
  failed: number;
  skipped: number;
  remaining?: number;
  totalCandidates?: number;
  requested: number;
  limit: number;
  paperId?: number | null;
  force: boolean;
  errors: string[];
  status: KnowledgeEmbeddingStatus;
};

export type KnowledgeQuestionAnswer = {
  question: string;
  answer: string;
  provider: string;
  model: string;
  evidence: KnowledgeChunkItem[];
  citations?: Array<{
    index: number;
    key?: string | null;
    chunkId?: number | null;
    paperId?: number | null;
    paperTitle: string;
    sourceType?: string | null;
    sourceLabel?: string | null;
    title?: string | null;
    pageNumber?: number | null;
    fileName?: string | null;
    hybridScore?: number | null;
    semanticScore?: number | null;
    keywordScore?: number | null;
  }>;
  semanticWarning?: string | null;
  materialStatus?: {
    level: "grounded" | "limited" | "insufficient" | string;
    message: string;
    paperCount: number;
    sourceTypes: string[];
    semanticWarning?: string | null;
  };
  stats: {
    promptChars: number;
    evidence: number;
    sourceType: string;
    papers?: number;
    sourceTypes?: string[];
  };
};

export type ResearchTopicQuestionAnswer = KnowledgeQuestionAnswer & {
  topicId: number;
  topicName?: string;
};

export type ResearchTopicPaper = Paper & {
  topicNote?: string;
  topicAddedAt?: string;
  topicUpdatedAt?: string;
};

export type ResearchTopic = {
  id: number;
  name: string;
  description: string;
  query: string;
  color: string;
  summary: string;
  summaryProvider?: string | null;
  summaryModel?: string | null;
  summaryUpdatedAt?: string | null;
  paperCount: number;
  papersWithFiles: number;
  annotatedPapers: number;
  knowledge: KnowledgeChunkStatus;
  createdAt: string;
  updatedAt: string;
  papers?: ResearchTopicPaper[];
};

export type ResearchTopicPayload = {
  name?: string | null;
  description?: string | null;
  query?: string | null;
  color?: string | null;
};

export type ResearchTopicPaperPayload = {
  paperId: number;
  note?: string | null;
};

export type ResearchTopicBatchPapersResult = {
  added: number;
  missing: number[];
  topic: ResearchTopic;
};

export type DiscoveryCandidate = {
  source: "arxiv" | "openalex" | "semantic_scholar" | "crossref" | string;
  externalId?: string;
  title: string;
  authors: Author[];
  year?: string;
  doi?: string;
  arxiv_id?: string;
  venue?: string;
  comment?: string;
  abstract?: string;
  url?: string;
  pdfUrl?: string;
  pdfUrls?: string[];
  pdfCheck?: DiscoveryPdfCheckResult | null;
  citationCount?: number;
  isOpenAccess?: boolean;
  submittedAt?: string;
  updatedAt?: string;
  categories?: string[];
  existingPaperId?: number;
  existingPaperTitle?: string;
};

export type DiscoverySearchResult = {
  query: string;
  source: string;
  arxivCategory?: string;
  total: number;
  results: DiscoveryCandidate[];
  errors?: Array<{ source: string; message: string }>;
};

export type DiscoveryProfileCounts = {
  total: number;
  new: number;
  saved: number;
  ignored: number;
  imported: number;
};

export type DiscoveryProfile = {
  id: number;
  name: string;
  query: string;
  source: string;
  arxivCategory?: string | null;
  yearFrom?: number | null;
  yearTo?: number | null;
  onlyOpenAccess: boolean;
  onlyWithPdf: boolean;
  sort: "submitted-desc" | "relevance" | "year-desc" | "citations-desc" | string;
  lastRefreshedAt?: string | null;
  createdAt: string;
  updatedAt: string;
  counts?: DiscoveryProfileCounts;
};

export type DiscoveryProfilePayload = {
  name?: string;
  query: string;
  source: string;
  arxivCategory?: string | null;
  yearFrom?: number | null;
  yearTo?: number | null;
  onlyOpenAccess: boolean;
  onlyWithPdf: boolean;
  sort: string;
  clearUnkept?: boolean;
  seedCandidates?: DiscoveryCandidate[];
};

export type DiscoveryCandidateStatus = "new" | "saved" | "ignored" | "imported" | string;

export type DiscoveryPdfCheckStatus = "available" | "missing" | "unauthorized" | "not_found" | "timeout" | "non_pdf" | "error" | "unknown" | string;

export type DiscoveryPdfCheckResult = {
  status: DiscoveryPdfCheckStatus;
  ok: boolean;
  url?: string | null;
  httpStatus?: number | null;
  contentType?: string | null;
  contentLength?: number | null;
  message: string;
  checkedAt?: string | null;
};

export type DiscoveryCandidatePoolItem = DiscoveryCandidate & {
  id: number;
  profileId: number;
  candidateKey: string;
  status: DiscoveryCandidateStatus;
  note: string;
  paperId?: number | null;
  firstSeenAt: string;
  lastSeenAt: string;
  createdAt: string;
  recordUpdatedAt: string;
};

export type DiscoveryRefreshResult = {
  profileId: number;
  profile?: DiscoveryProfile;
  total: number;
  newCount: number;
  seenCount: number;
  updatedCount: number;
  candidates: DiscoveryCandidatePoolItem[];
  errors?: Array<{ source: string; message: string }>;
  refreshedAt: string;
};

export type DiscoveryRefreshAllResult = {
  refreshedProfiles: number;
  failedProfiles: number;
  newCount: number;
  seenCount: number;
  updatedCount: number;
  profiles: DiscoveryProfile[];
  errors?: Array<{ profileId?: number; profileName?: string; source?: string; message: string }>;
  refreshedAt: string;
};

export type DiscoveryClearCandidatesResult = {
  profileId: number;
  mode: "unkept" | "ignored" | "all" | string;
  deleted: number;
  profile: DiscoveryProfile;
};

export type DiscoveryCandidateUpdatePayload = {
  status?: DiscoveryCandidateStatus | null;
  note?: string | null;
};

export type DiscoveryCandidateBatchUpdatePayload = {
  candidateIds: number[];
  status: DiscoveryCandidateStatus;
};

export type DiscoveryBatchImportItem = {
  status: "created" | "existing" | "failed" | string;
  paperId?: number;
  title: string;
  source?: string;
  error?: string;
  appliedFields: string[];
  downloadedFile?: DiscoveryDownloadedFile | null;
  knowledge?: AutoKnowledgeResult | null;
  knowledgeQueued?: boolean;
};

export type DiscoveryBatchImportResult = {
  total: number;
  created: number;
  existing: number;
  failed: number;
  items: DiscoveryBatchImportItem[];
};

export type Paper = {
  id: number;
  title: string;
  authors: Author[];
  year?: string;
  doi?: string;
  arxiv_id?: string;
  venue?: string;
  abstract?: string;
  source: string;
  zotero_key?: string;
  read_status: string;
  tags: string[];
  collections: string[];
  files?: PaperFile[];
  sections?: PaperSection[];
  annotations?: Annotation[];
  reports?: Record<string, ReadingReport>;
  annotation_count?: number;
  file_count?: number;
  available_file_count?: number;
  remote_file_count?: number;
  missing_file_count?: number;
  knowledge?: AutoKnowledgeResult | null;
};

export type PaperUpdate = {
  title?: string;
  authors?: Author[];
  year?: string;
  doi?: string;
  arxivId?: string;
  venue?: string;
  abstract?: string;
  readStatus?: string;
  tags?: string[];
  collections?: string[];
};

export type PaperTitleInferenceResult = {
  paperId: number;
  title: string;
  previousTitle?: string;
  source: string;
  fileId?: number | null;
  originalName?: string | null;
  applied: boolean;
  paper?: Paper | null;
};

export type MetadataEnrichmentResult = {
  paper: Paper;
  source?: string;
  matchedBy?: string;
  confidence?: number;
  appliedFields: string[];
};

export type DiscoveryDownloadedFile = {
  id: number;
  sourceFileId?: number;
  originalName?: string;
  status: "downloaded" | "existing" | string;
  pageCount?: number | null;
  sectionsCreated?: number;
  parseQueued?: boolean;
};

export type AutoKnowledgeResult = {
  paperId: number;
  enabled?: boolean;
  sections: number;
  chunks: number;
  status?: KnowledgeChunkStatus | null;
};

export type MetadataCandidateDiff = {
  field: string;
  current: unknown;
  candidate: unknown;
  wouldApply: boolean;
  changed: boolean;
};

export type MetadataCandidateResult = {
  paperId: number;
  candidate: Record<string, unknown>;
  diff: MetadataCandidateDiff[];
};

export type LinkImportResult = MetadataEnrichmentResult & {
  created: boolean;
  downloadedFile?: DiscoveryDownloadedFile | null;
  knowledge?: AutoKnowledgeResult | null;
  knowledgeQueued?: boolean;
};

export type RemoteFileDownloadResult = {
  paper: Paper;
  downloadedFile: DiscoveryDownloadedFile;
  knowledge?: AutoKnowledgeResult | null;
};

export type BatchMetadataEnrichmentItem = {
  paperId: number;
  title?: string;
  status: "updated" | "skipped" | "failed" | string;
  source?: string;
  matchedBy?: string;
  confidence?: number;
  appliedFields: string[];
  error?: string;
};

export type BatchMetadataEnrichmentResult = {
  total: number;
  updated: number;
  skipped: number;
  failed: number;
  items: BatchMetadataEnrichmentItem[];
};

export type BatchPaperUpdateResult = {
  requested: number;
  updated: number;
  missing: number[];
  readStatus?: string | null;
  addedTags: string[];
  addedCollections: string[];
};

export type FacetOption = {
  value: string;
  count: number;
};

export type PaperFacets = {
  sources: FacetOption[];
  readStatuses: FacetOption[];
  years: FacetOption[];
  tags: FacetOption[];
  collections: FacetOption[];
};

export type LibraryHealth = {
  generatedAt: string;
  counts: {
    totalPapers: number;
    totalFiles: number;
    availableFiles: number;
    remoteFiles: number;
    missingFiles: number;
    papersWithFiles: number;
    papersWithAvailableFiles: number;
    papersWithRemoteFiles: number;
    papersWithMissingFiles: number;
    papersWithoutFiles: number;
  };
  samples: {
    remoteFiles: Paper[];
    missingFiles: Paper[];
    withoutFiles: Paper[];
  };
};

export type SyncResult = {
  papers: number;
  createdPapers?: number;
  updatedPapers?: number;
  files?: number;
  createdFiles?: number;
  updatedFiles?: number;
  annotations?: number;
  createdAnnotations?: number;
  updatedAnnotations?: number;
  collections?: number;
  createdCollections?: number;
  updatedCollections?: number;
  tags?: number;
  downloadedFiles?: number;
  failedDownloads?: number;
  warnings?: string[];
  errorCode?: string;
  path?: string;
};

export type SyncHistoryItem = {
  id: number;
  source: string;
  action: string;
  status: string;
  summary: SyncResult;
  message?: string | null;
  created_at: string;
};

export type WorkspaceMode = "reading" | "knowledge";

export type Settings = {
  provider: "openai_compatible" | "ollama";
  llmPreset?: string;
  baseUrl?: string;
  apiKey?: string;
  apiKeySet?: boolean;
  model?: string;
  apiMode?: "chat_completions" | "responses";
  apiPath?: string;
  authHeaderName?: string;
  authHeaderPrefix?: string;
  extraHeaders?: string;
  extraBody?: string;
  ollamaUrl?: string;
  ollamaModel?: string;
  defaultLanguage?: string;
  zoteroPath?: string;
  mendeleyPath?: string;
  mendeleyClientId?: string;
  mendeleyClientIdSet?: boolean;
  mendeleyClientSecret?: string;
  mendeleyClientSecretSet?: boolean;
  mendeleyRedirectUri?: string;
  uiFontFamily?: "system" | "modern" | "serif" | "reading";
  uiFontScale?: "xsmall" | "small" | "normal" | "medium" | "large" | "xlarge" | "xxlarge";
  uiDensity?: "compact" | "cozy" | "comfortable";
  uiTheme?: "jade" | "graphite" | "indigo" | "warm";
  embeddingProvider?: "openai_compatible" | "ollama" | "local" | "disabled";
  embeddingBaseUrl?: string;
  embeddingApiKey?: string;
  embeddingApiKeySet?: boolean;
  embeddingModel?: string;
  embeddingDimension?: number;
  embeddingPath?: string;
  embeddingBatchSize?: number;
  embeddingQueryInstruction?: string;
  embeddingAutoIndex?: "off" | "local_only" | "always";
  rerankerEnabled?: boolean;
  rerankerBaseUrl?: string;
  rerankerApiKey?: string;
  rerankerApiKeySet?: boolean;
  rerankerModel?: string;
  rerankerPath?: string;
  rerankerTopN?: number;
  workspaceMode?: WorkspaceMode | null;
  secretsBackend?: "keyring" | "database";
};

export type KnowledgeDataSummary = {
  chunks: number;
  vectors: number;
  failedVectors: number;
  coveredPapers: number;
};

export type LLMTestResult = {
  ok: boolean;
  provider?: string;
  model?: string;
  elapsedMs: number;
  message: string;
  sample?: string;
};

export type EmbeddingTestResult = {
  ok: boolean;
  provider?: string;
  model?: string;
  dimension?: number;
  configuredDimension?: number;
  dimensionMatched?: boolean | null;
  elapsedMs: number;
  message: string;
};

export type RerankerTestResult = {
  ok: boolean;
  model?: string;
  elapsedMs: number;
  topScore?: number | null;
  bottomScore?: number | null;
  rankingPassed?: boolean;
  message: string;
};

export type LLMModelListResult = {
  ok: boolean;
  provider?: string;
  elapsedMs: number;
  message: string;
  models: Array<{
    id: string;
    ownedBy?: string | null;
    created?: string | number | null;
  }>;
};

export type ReportTemplateSettings = {
  preReadSystem: string;
  preReadTemplate: string;
  readingReportSystem: string;
  readingReportTemplate: string;
};

export type ReportTemplateValidation = {
  ok: boolean;
  summary: {
    ok: number;
    warning: number;
    danger: number;
  };
  checks: Array<{
    key: string;
    target: keyof ReportTemplateSettings | string;
    status: "ok" | "warning" | "danger" | string;
    title: string;
    detail: string;
  }>;
};

export type MendeleyOAuthStatus = {
  connected: boolean;
  hasClientId: boolean;
  hasClientSecret: boolean;
  redirectUri: string;
  expiresAt?: string;
};

export type SyncDiagnosticCheck = {
  key: string;
  label: string;
  status: "ok" | "warning" | "error" | string;
  detail: string;
};

export type SyncDiagnostics = {
  generatedAt: string;
  dataDir: string;
  backend: {
    status: string;
    message: string;
  };
  mendeleyOAuth: MendeleyOAuthStatus;
  latestSync?: SyncHistoryItem | null;
  latestMendeleySync?: SyncHistoryItem | null;
  libraryCounts: {
    papers: number;
    files: number;
    annotations: number;
    collections: number;
    mendeleyApiPapers: number;
    mendeleyApiFiles: number;
    mendeleyApiAnnotations: number;
  };
  fileHealth?: LibraryHealth;
  checks: SyncDiagnosticCheck[];
};

// ===== Agent 统一助手类型 =====

export type AgentScopeType = "paper" | "topic" | "library" | "global";
export type AgentApprovalMode = "confirm" | "auto_write" | "full_auto";
export type AgentSessionApprovalMode = "inherit" | AgentApprovalMode;
export type AgentToolMode = "auto" | "native" | "prompt";
export type AgentThinkingMode = "auto" | "on" | "off";

export type AgentSettings = {
  approvalMode: AgentApprovalMode;
  toolMode: AgentToolMode;
  maxSteps: number;
  skillPythonPath: string;
  skillsDir?: string;
  knownToolGroups?: string[];
  disclaimer?: string;
  disclaimerVersion?: string;
};

export type AgentSession = {
  id: string;
  title: string;
  scopeType: AgentScopeType;
  scopeId?: number | null;
  scopeLabel: string;
  scopeOrphaned?: boolean;
  pinnedSkillId?: string | null;
  approvalMode: AgentSessionApprovalMode;
  effectiveApprovalMode: AgentApprovalMode;
  modelOverride?: string;
  memorySummary?: string;
  pinned: boolean;
  archived: boolean;
  messageCount: number;
  pendingActionCount: number;
  lastMessageAt?: string | null;
  createdAt: string;
  updatedAt: string;
};

export type AgentToolCall = {
  id?: number;
  callId: string;
  toolName: string;
  label?: string;
  arguments: Record<string, unknown>;
  resultSummary?: string;
  status: "running" | "success" | "error" | string;
  durationMs?: number | null;
  createdAt?: string;
};

export type AgentCitation = {
  index?: number;
  paperId?: number | null;
  paperTitle?: string | null;
  sourceType?: string | null;
  chunkId?: number | null;
  fileId?: number | null;
  fileName?: string | null;
  pageNumber?: number | null;
  sectionId?: number | null;
  annotationId?: number | null;
  reportKind?: string | null;
  title?: string | null;
  snippet?: string | null;
};

export type AgentActionProposal = {
  id: string;
  sessionId: string;
  messageId?: number | null;
  turnId: string;
  actionType: "save_annotation" | "edit_report_draft" | "update_paper_meta" | "import_discovery_candidate" | "skill_script" | string;
  title: string;
  summary: string;
  payload: Record<string, unknown>;
  executionMode: "confirmed" | "auto" | string;
  status: "pending" | "applied" | "rejected" | "failed" | string;
  result?: Record<string, unknown>;
  error?: string | null;
  createdAt: string;
  resolvedAt?: string | null;
};

export type AgentEphemeralContext = {
  paperId?: number | null;
  fileId?: number | null;
  pageNumber?: number | null;
  selectedText?: string | null;
  topicId?: number | null;
  collectionFilter?: string | null;
  tagFilter?: string | null;
  libraryQuery?: string | null;
  activeReportKind?: string | null;
  activeReportDraftPreview?: string | null;
  activeTab?: string | null;
  activePapertableId?: string | null;
};

export type PaperTableColumn = {
  key: string;
  label: string;
  kind: "builtin" | "custom" | string;
  description?: string;
  width?: number;
};

export type PaperTableColumnPreset = {
  key: string;
  label: string;
  description: string;
};

export type PaperTableCellUpdate = {
  rowId: string;
  cells: Record<string, PaperTableCustomCell>;
};

export type PaperTableRelevance = {
  score: number;
  tag: "Highly Relevant" | "Moderately Relevant" | "Tangential" | string;
  reasoning: string;
};

export type PaperTableCustomCell = {
  value: string;
  status: "pending" | "ready" | "error" | string;
};

export type PaperTableRow = {
  rowId: string;
  title: string;
  authors: Author[];
  year?: number | null;
  source: string;
  docType: "Preprint" | "Conference" | "Journal" | "Article" | string;
  isOpenAccess: boolean;
  venue?: string | null;
  comment?: string | null;
  doi?: string | null;
  arxivId?: string | null;
  url?: string | null;
  pdfUrl?: string | null;
  pdfUrls?: string[];
  citationCount?: number | null;
  abstract?: string | null;
  submittedAt?: string | null;
  categories?: string[];
  localPaperId?: number | null;
  localPaperTitle?: string | null;
  relevance: PaperTableRelevance;
  customCells?: Record<string, PaperTableCustomCell>;
};

export type PaperTableFunnel = {
  rawTotal: number;
  rawBySource: Record<string, number>;
  dedupedTotal: number;
  finalCount: number;
  relevanceCounts: Record<string, number>;
  withPdfCount: number;
};

export type PaperTableQueryMeta = {
  userIntent?: string;
  expandedQueries?: string[];
  source?: string;
  arxivCategory?: string | null;
  yearFrom?: number | null;
  yearTo?: number | null;
  targetCount?: number;
  funnel?: PaperTableFunnel;
  errors?: Array<{ source: string; message: string }>;
  caveats?: string[];
};

export type PaperTableSummary = {
  id: string;
  sessionId: string;
  messageId?: number | null;
  turnId?: string | null;
  name: string;
  title: string;
  rowCount: number;
  queryMeta?: PaperTableQueryMeta;
  createdAt: string;
  updatedAt: string;
};

export type PaperTable = PaperTableSummary & {
  columns: PaperTableColumn[];
  rows: PaperTableRow[];
  suggestions: string[];
};

export type PaperTableImportRowResult = {
  importResult: LinkImportResult;
  papertable: PaperTable;
};

export type PaperTableBatchImportResult = {
  batchResult: DiscoveryBatchImportResult;
  papertable: PaperTable;
};

export type AgentMessage = {
  id: number | string;
  sessionId: string;
  turnId: string;
  role: "user" | "assistant" | "tool";
  content: string;
  reasoning?: string;
  activeSkillId?: string | null;
  activeSkillName?: string | null;
  context?: AgentEphemeralContext;
  citations: AgentCitation[];
  suggestions?: string[];
  papertables?: PaperTableSummary[];
  provider?: string | null;
  model?: string | null;
  status: "streaming" | "completed" | "cancelled" | "error" | string;
  error?: string | null;
  toolCalls: AgentToolCall[];
  actions: AgentActionProposal[];
  createdAt: string;
};

export type AgentCustomToolSpec = {
  name: string;
  description: string;
  runtime: "python" | "sh" | "node" | "executable" | string;
  entry: string;
  parameters: Record<string, unknown>;
  timeoutSec: number;
  riskLevel: string;
};

export type AgentSkill = {
  id: string;
  name: string;
  description: string;
  version: string;
  author: string;
  scopes: AgentScopeType[];
  requiresKnowledgeMode: boolean;
  slash?: string | null;
  quickAction: boolean;
  toolGroups: string[];
  allowedTools: string[];
  maxSteps: number;
  modelTier?: "fast" | "balanced" | "reasoning" | null;
  customTools: AgentCustomToolSpec[];
  source: "builtin" | "user" | "user_override" | string;
  enabled: boolean;
  hasCode: boolean;
  codeFiles: string[];
  contentSha256?: string | null;
  trustStatus: "not_required" | "untrusted" | "trusted" | "modified" | string;
  trustedAt?: string | null;
  validationErrors: string[];
  validationWarnings: string[];
  eligibleInCurrentMode?: boolean;
  filePath?: string | null;
  body?: string;
  rawMarkdown?: string;
};

export type AgentSkillListResult = {
  items: AgentSkill[];
  total: number;
  skillsDir: string;
  knownToolGroups: string[];
  disclaimer: string;
  disclaimerVersion: string;
};

export type AgentSkillFilesResult = {
  skillId: string;
  hasCode: boolean;
  trustStatus: string;
  contentSha256?: string | null;
  disclaimer: string;
  disclaimerVersion: string;
  files: Array<{
    path: string;
    size: number;
    isCode: boolean;
    isText: boolean;
    content: string;
  }>;
};

export type AgentSkillValidationResult = {
  ok: boolean;
  errors: string[];
  warnings: string[];
  skill: AgentSkill;
};

export type AgentSseEvent =
  | { event: "turn_start"; data: { sessionId: string; turnId: string; userMessageId: number; assistantMessageId: number; approvalMode: AgentApprovalMode } }
  | { event: "model_selected"; data: { providerId: string; providerName: string; model: string; tier: string; reason: string; isFallback: boolean } }
  | { event: "status"; data: { phase: string; text: string; step?: number } }
  | { event: "skill_activated"; data: { skillId: string; name: string; slash?: string | null } }
  | { event: "tool_call_start"; data: { callId: string; toolName: string; label?: string; arguments: Record<string, unknown> } }
  | { event: "tool_call_end"; data: { callId: string; toolName: string; label?: string; status: string; summary: string; durationMs?: number } }
  | { event: "citation"; data: AgentCitation }
  | { event: "action_proposal"; data: AgentActionProposal }
  | { event: "action_executed"; data: AgentActionProposal }
  | { event: "papertable_created"; data: PaperTable }
  | { event: "papertable_updated"; data: PaperTable }
  | { event: "papertable_cell_delta"; data: { tableId: string; updates: PaperTableCellUpdate[] } }
  | { event: "suggestions"; data: { items: string[] } }
  | { event: "reasoning_delta"; data: { text: string; step?: number } }
  | { event: "delta"; data: { text: string } }
  | { event: "turn_done"; data: { sessionId: string; turnId: string; assistantMessageId: number; status: string; provider?: string; model?: string; steps?: number; usedFallback?: boolean; citationCount?: number; papertableCount?: number } }
  | { event: "error"; data: { message: string; recoverable?: boolean } };

export type PapertableColumnStreamEvent =
  | { event: "papertable_updated"; data: PaperTable }
  | { event: "papertable_cell_delta"; data: { tableId: string; updates: PaperTableCellUpdate[] } }
  | { event: "done"; data: { tableId: string } }
  | { event: "error"; data: { message: string } };

// ===== Multi-Provider Pool & Model Routing =====

export type ModelTier = "fast" | "balanced" | "reasoning";

export type ProviderModelItem = {
  id: string;
  label: string;
  tiers: ModelTier[];
  enabled: boolean;
};

export type LLMProviderProfile = {
  id: string;
  name: string;
  preset: string;
  protocol: "openai_compatible" | "ollama";
  baseUrl: string;
  apiMode: "chat_completions" | "responses";
  apiPath: string;
  authHeaderName: string;
  authHeaderPrefix: string;
  extraHeaders: string;
  extraBody: string;
  defaultModel: string;
  models: ProviderModelItem[];
  enabled: boolean;
  sortOrder: number;
  apiKeySet: boolean;
  lastStatus?: "ok" | "error" | null;
  lastLatencyMs?: number | null;
  lastCheckedAt?: string | null;
  lastError?: string | null;
  createdAt: string;
  updatedAt: string;
};

export type LLMProviderPreset = {
  id: string;
  name: string;
  protocol: "openai_compatible" | "ollama";
  baseUrl: string;
  apiMode: "chat_completions" | "responses";
  suggestedModels: string[];
};

export type ModelSlotBinding = {
  providerId: string;
  model: string;
};

export type LLMRoutingConfig = {
  defaultTier: ModelTier;
  autoRoutingEnabled: boolean;
  slots: Record<ModelTier, ModelSlotBinding>;
  translation?: ModelSlotBinding;
  fallbacks: ModelSlotBinding[];
};

export type LLMProviderListResult = {
  items: LLMProviderProfile[];
  total: number;
  routing: LLMRoutingConfig;
  presets: LLMProviderPreset[];
};

export type LLMProviderTestResult = {
  providerId: string;
  providerName: string;
  ok: boolean;
  protocol?: string;
  model?: string;
  elapsedMs: number;
  sample?: string;
  message: string;
};

export type SelectableModelsCatalog = {
  routing: LLMRoutingConfig;
  providers: Array<{
    providerId: string;
    providerName: string;
    protocol: "openai_compatible" | "ollama";
    lastStatus?: "ok" | "error" | null;
    lastLatencyMs?: number | null;
    models: ProviderModelItem[];
  }>;
};
