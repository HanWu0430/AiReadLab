// Web smoke 用的最小 mock 数据与 API stub。
// 目标：不依赖真实后端/网络，在 jsdom 中渲染完整 App 并走通主要工作台路径。
import { vi } from "vitest";
import type { Paper, PaperFacets, LibraryHealth, ResearchTopic, DiscoveryProfile, Settings } from "../types";

export const demoPaper: Paper = {
  id: 1,
  title: "Agentic RAG for Literature Review",
  authors: [{ name: "Ada Lovelace", role: "author" }],
  year: "2026",
  doi: "10.9999/demo.agentic-rag",
  arxiv_id: "2606.01001v1",
  venue: "DemoConf 2026",
  abstract: "Demo paper for smoke testing.",
  source: "demo-fixture",
  read_status: "reading",
  tags: ["RAG"],
  collections: ["Demo"],
  created_at: "2026-07-07T00:00:00Z",
  updated_at: "2026-07-07T00:00:00Z",
  annotation_count: 1,
  file_count: 1,
  available_file_count: 1,
  remote_file_count: 0,
  missing_file_count: 0,
  files: [
    {
      id: 10,
      paper_id: 1,
      path: "/tmp/demo.pdf",
      original_name: "demo.pdf",
      source: "demo-fixture",
      parse_status: "parsed",
      page_count: 5,
      parsed_text: "[Page 1]\nAbstract\nDemo agentic RAG content."
    }
  ],
  annotations: [
    {
      id: 100,
      paper_id: 1,
      file_id: 10,
      text: "material sufficiency gate",
      translation: "材料充分性门控",
      note: "demo",
      page_number: 4,
      color: "#22c55e",
      source: "demo-fixture",
      created_at: "2026-07-07T00:00:00Z",
      updated_at: "2026-07-07T00:00:00Z"
    }
  ]
} as Paper;

const facets: PaperFacets = {
  sources: [{ value: "demo-fixture", count: 1 }],
  readStatuses: [{ value: "reading", count: 1 }],
  years: [{ value: "2026", count: 1 }],
  tags: [{ value: "RAG", count: 1 }],
  collections: [{ value: "Demo", count: 1 }]
} as PaperFacets;

const libraryHealth: LibraryHealth = {
  generatedAt: "2026-07-07T00:00:00Z",
  counts: {
    totalPapers: 1,
    totalFiles: 1,
    availableFiles: 1,
    remoteFiles: 0,
    missingFiles: 0,
    papersWithFiles: 1,
    papersWithAvailableFiles: 1,
    papersWithRemoteFiles: 0,
    papersWithMissingFiles: 0,
    papersWithoutFiles: 0
  },
  samples: { remoteFiles: [], missingFiles: [], withoutFiles: [] }
} as LibraryHealth;

const chunkStatus = {
  chunks: 5,
  papers: 1,
  byType: { metadata: 1, text: 1, section: 1, annotation: 1, report: 1 },
  stale: false
};

const embeddingStatus = {
  configured: false,
  provider: "disabled",
  model: "",
  dimension: 0,
  batchSize: 32,
  apiKeySet: false,
  chunks: 5,
  papers: 1,
  embedded: 0,
  pending: 5,
  failed: 0,
  staleEmbeddings: 0,
  stale: true,
  byType: {}
};

const researchTopic: ResearchTopic = {
  id: 1,
  name: "Demo 主题",
  description: "smoke",
  query: "material sufficiency",
  color: "#287a68",
  summary: "## 概览\ndemo",
  paperCount: 1,
  papersWithFiles: 1,
  annotatedPapers: 1,
  knowledge: chunkStatus,
  createdAt: "2026-07-07T00:00:00Z",
  updatedAt: "2026-07-07T00:00:00Z",
  papers: [{ ...demoPaper, topicNote: "" }]
} as ResearchTopic;

const discoveryProfile: DiscoveryProfile = {
  id: 1,
  name: "Demo arXiv cs.CL",
  query: "agentic rag",
  source: "arxiv",
  arxivCategory: "cs.CL",
  yearFrom: 2024,
  yearTo: 2026,
  onlyOpenAccess: true,
  onlyWithPdf: true,
  sort: "submitted-desc",
  lastRefreshedAt: "2026-07-07T00:00:00Z",
  createdAt: "2026-07-07T00:00:00Z",
  updatedAt: "2026-07-07T00:00:00Z"
} as DiscoveryProfile;

// 覆盖 App 初始化及主要交互会触达的 api 方法。
export function makeApiMock() {
  return {
    listPapers: vi.fn(async () => [demoPaper]),
    getPaperFacets: vi.fn(async () => facets),
    getLibraryHealth: vi.fn(async () => libraryHealth),
    getKnowledgeChunkStatus: vi.fn(async () => chunkStatus),
    getKnowledgeEmbeddingStatus: vi.fn(async () => embeddingStatus),
    getPaper: vi.fn(async () => demoPaper),
    listDiscoveryProfiles: vi.fn(async () => [discoveryProfile]),
    listDiscoveryCandidates: vi.fn(async () => []),
    listResearchTopics: vi.fn(async () => [researchTopic]),
    getResearchTopic: vi.fn(async () => researchTopic),
    listKnowledgeChunks: vi.fn(async () => ({
      total: 0,
      limit: 40,
      status: chunkStatus,
      items: []
    })),
    getSettings: vi.fn(async (): Promise<Settings> => ({ provider: "openai_compatible", model: "gpt-4.1-mini", workspaceMode: "knowledge" })),
    saveSettings: vi.fn(async (settings) => settings),
    testRerankerSettings: vi.fn(async () => ({ ok: true, model: "Qwen3-Reranker-0.6B", elapsedMs: 12, topScore: 0.99, bottomScore: 0.01, rankingPassed: true, message: "Reranker 连接测试通过。" })),
    saveWorkspaceMode: vi.fn(async (workspaceMode) => ({ workspaceMode })),
    getKnowledgeDataSummary: vi.fn(async () => ({ chunks: 5, vectors: 0, failedVectors: 0, coveredPapers: 1 })),
    clearKnowledgeIndex: vi.fn(async () => ({
      cleared: true,
      deleted: { chunks: 5, vectors: 0, failedVectors: 0, coveredPapers: 1 },
      summary: { chunks: 0, vectors: 0, failedVectors: 0, coveredPapers: 0 }
    })),
    getMendeleyOAuthStatus: vi.fn(async () => ({ connected: false, hasClientId: false, hasClientSecret: false, redirectUri: "http://127.0.0.1:8765/mendeley/oauth/callback" })),
    getSyncHistory: vi.fn(async () => []),
    getSyncDiagnostics: vi.fn(async () => ({
      generatedAt: "2026-07-07T00:00:00Z",
      dataDir: "/tmp/paper-agent",
      backend: { status: "ok", message: "ok" },
      mendeleyOAuth: { connected: false, hasClientId: false, hasClientSecret: false, redirectUri: "http://127.0.0.1:8765/mendeley/oauth/callback" },
      latestSync: null,
      latestMendeleySync: null,
      libraryCounts: { papers: 1, files: 1, annotations: 1, collections: 1, mendeleyApiPapers: 0, mendeleyApiFiles: 0, mendeleyApiAnnotations: 0 },
      fileHealth: libraryHealth,
      checks: []
    })),
    getReportTemplates: vi.fn(async () => ({
      preReadSystem: "",
      preReadTemplate: "",
      readingReportSystem: "",
      readingReportTemplate: ""
    })),
    validateReportTemplates: vi.fn(async () => ({ ok: true, summary: { ok: 1, warning: 0, danger: 0 }, checks: [] })),
    saveReportTemplates: vi.fn(async (templates) => templates),
    listPaperSections: vi.fn(async () => ({ paperId: 1, total: 0, sections: [] })),
    getPaperKnowledgeStatus: vi.fn(async () => ({
      paperId: 1,
      ready: true,
      canIndex: true,
      semanticReady: false,
      chunk: { chunks: 5, papers: 1, byType: {}, stale: false },
      embedding: { configured: false, pending: 5, failed: 0, chunks: 5, papers: 1, embedded: 0, staleEmbeddings: 0, stale: true, provider: "disabled", model: "", dimension: 0, batchSize: 32, apiKeySet: false, byType: {} }
    })),
    listReportVersions: vi.fn(async () => []),
    bibtexUrl: () => "http://127.0.0.1:8765/export/bibtex",
    risUrl: () => "http://127.0.0.1:8765/export/ris",
    cslJsonUrl: () => "http://127.0.0.1:8765/export/csl-json",
    fileUrl: (fileId: number) => `http://127.0.0.1:8765/files/${fileId}`,
    reportUrl: () => "http://127.0.0.1:8765/report.md",
    paperArchiveUrl: () => "http://127.0.0.1:8765/full.md"
  };
}
