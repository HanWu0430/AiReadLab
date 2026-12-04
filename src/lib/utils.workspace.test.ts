import { describe, expect, it } from "vitest";
import { DISCOVERY_TAB, LIBRARY_TAB, UI_FONT_SCALE, emptySettings } from "../constants";
import type { DiscoveryCandidate } from "../types";
import type { WorkspaceTab } from "../ui-types";
import {
  chooseInitialWorkspaceTab,
  clearKnowledgeQaHistoryStorage,
  clearQaHistoryStorage,
  discoveryCandidateKey,
  filterAndSortDiscoveryCandidates,
  applyUiPreferences,
  onboardingStepIndexForId,
  onboardingStepsForMode,
  paperTabId,
  readKnowledgeQaHistory,
  readOnboardingReaderPending,
  readOnboardingStatus,
  readQaHistory,
  readWorkspaceSessionState,
  restoreWorkspaceTabs,
  safeExportName,
  selectedDiscoveryCandidates,
  writeKnowledgeQaHistory,
  writeOnboardingReaderPending,
  writeOnboardingStatus,
  writeQaHistory,
  writeWorkspaceSessionState
} from "./utils";

function knowledgeAnswer(question = "q") {
  return {
    question,
    answer: "answer",
    provider: "local",
    model: "mock",
    evidence: [],
    stats: { promptChars: 10, evidence: 1, sourceType: "all" }
  };
}

function paperAnswer(paperId: number, question = "q") {
  return {
    paperId,
    question,
    answer: "answer",
    provider: "local",
    model: "mock",
    stats: { promptChars: 10, files: 1, parsedFiles: 1, annotations: 0, hasAbstract: true }
  };
}

function candidate(overrides: Partial<DiscoveryCandidate>): DiscoveryCandidate {
  return {
    source: "arxiv",
    title: "Untitled",
    authors: [],
    ...overrides
  };
}

describe("workspace session helpers", () => {
  it("returns an empty session for missing, malformed, or non-object state", () => {
    expect(readWorkspaceSessionState()).toEqual({});

    window.localStorage.setItem("paper-agent.workspaceSession", "not-json");
    expect(readWorkspaceSessionState()).toEqual({});

    window.localStorage.setItem("paper-agent.workspaceSession", JSON.stringify(["bad"]));
    expect(readWorkspaceSessionState()).toEqual({});
  });

  it("filters invalid tabs and caps restored session tabs at 12", () => {
    window.localStorage.setItem(
      "paper-agent.workspaceSession",
      JSON.stringify({
        activeTabId: "paper-14",
        tabs: [
          { paperId: 0, title: "zero" },
          { paperId: 1, title: 1 },
          ...Array.from({ length: 14 }, (_, index) => ({ paperId: index + 2, title: `Paper ${index + 2}` }))
        ]
      })
    );

    const state = readWorkspaceSessionState();
    expect(state.activeTabId).toBe("paper-14");
    expect(state.tabs).toHaveLength(12);
    expect(state.tabs?.[0]).toEqual({ paperId: 2, title: "Paper 2" });
    expect(state.tabs?.[11]).toEqual({ paperId: 13, title: "Paper 13" });
  });

  it("restores fixed workspace tabs, dedupes papers, and supplies fallback titles", () => {
    const tabs = restoreWorkspaceTabs({
      tabs: [
        { paperId: 7, title: "First" },
        { paperId: 7, title: "Duplicate" },
        { paperId: 8, title: "" }
      ]
    });

    expect(tabs.slice(0, 2)).toEqual([LIBRARY_TAB, DISCOVERY_TAB]);
    expect(tabs.slice(2)).toEqual([
      { kind: "paper", id: "paper-7", paperId: 7, title: "First" },
      { kind: "paper", id: "paper-8", paperId: 8, title: "未命名论文" }
    ]);
    expect(paperTabId(7)).toBe("paper-7");
  });

  it("chooses a saved active tab only when it exists", () => {
    const tabs = restoreWorkspaceTabs({ tabs: [{ paperId: 3, title: "Three" }] });

    expect(chooseInitialWorkspaceTab(tabs, "paper-3")).toBe("paper-3");
    expect(chooseInitialWorkspaceTab(tabs, "paper-999")).toBe(LIBRARY_TAB.id);
    expect(chooseInitialWorkspaceTab(tabs)).toBe(LIBRARY_TAB.id);
  });

  it("writes only paper tabs and keeps the last 12 papers", () => {
    const paperTabs: WorkspaceTab[] = Array.from({ length: 14 }, (_, index) => ({
      kind: "paper" as const,
      id: paperTabId(index + 1),
      paperId: index + 1,
      title: `Paper ${index + 1}`
    }));

    writeWorkspaceSessionState([LIBRARY_TAB, DISCOVERY_TAB, ...paperTabs], "paper-14");
    const saved = JSON.parse(window.localStorage.getItem("paper-agent.workspaceSession") ?? "{}");

    expect(saved.activeTabId).toBe("paper-14");
    expect(saved.tabs).toHaveLength(12);
    expect(saved.tabs[0]).toEqual({ paperId: 3, title: "Paper 3" });
    expect(saved.tabs[11]).toEqual({ paperId: 14, title: "Paper 14" });
  });
});

describe("UI preference helpers", () => {
  it("supports the expanded font scale set and exposes the active scale to CSS", () => {
    expect(Object.keys(UI_FONT_SCALE)).toEqual(["xsmall", "small", "normal", "medium", "large", "xlarge", "xxlarge"]);

    applyUiPreferences({
      ...emptySettings,
      uiFontFamily: "reading",
      uiFontScale: "xxlarge",
      uiDensity: "comfortable",
      uiTheme: "indigo"
    });

    const root = document.documentElement;
    expect(root.dataset.uiFont).toBe("reading");
    expect(root.dataset.uiFontScale).toBe("xxlarge");
    expect(root.dataset.uiDensity).toBe("comfortable");
    expect(root.dataset.uiTheme).toBe("indigo");
    expect(root.style.getPropertyValue("--ui-font-scale")).toBe(UI_FONT_SCALE.xxlarge);
  });
});

describe("QA and onboarding storage helpers", () => {
  it("filters, caps, writes, and clears paper QA history", () => {
    const valid = Array.from({ length: 10 }, (_, index) => ({
      id: `qa-${index}`,
      paperId: 42,
      createdAt: `2026-01-${String(index + 1).padStart(2, "0")}`,
      question: `Question ${index}`,
      useSemanticEvidence: index % 2 === 0,
      answer: paperAnswer(42, `Question ${index}`)
    }));

    writeQaHistory(42, valid);
    expect(readQaHistory(42)).toHaveLength(8);

    window.localStorage.setItem(
      "paper-agent.qaHistory.42",
      JSON.stringify([{ bad: true }, valid[0], { id: "bad", paperId: "42", question: "bad" }])
    );
    expect(readQaHistory(42)).toEqual([valid[0]]);

    clearQaHistoryStorage(42);
    expect(readQaHistory(42)).toEqual([]);
  });

  it("filters, caps, writes, and clears knowledge QA history", () => {
    const valid = Array.from({ length: 12 }, (_, index) => ({
      id: `knowledge-${index}`,
      createdAt: `2026-02-${String(index + 1).padStart(2, "0")}`,
      question: `Question ${index}`,
      sourceType: index % 2 === 0 ? "all" : "text",
      answer: knowledgeAnswer(`Question ${index}`)
    }));

    writeKnowledgeQaHistory(valid);
    expect(readKnowledgeQaHistory()).toHaveLength(10);

    window.localStorage.setItem("paper-agent.knowledgeQaHistory", JSON.stringify([{ bad: true }, valid[0]]));
    expect(readKnowledgeQaHistory()).toEqual([valid[0]]);

    clearKnowledgeQaHistoryStorage();
    expect(readKnowledgeQaHistory()).toEqual([]);
  });

  it("round-trips onboarding status and rejects invalid state", () => {
    window.localStorage.setItem("paper-agent.onboarding.v1.status", JSON.stringify({ version: 0, state: "completed" }));
    expect(readOnboardingStatus()).toBeNull();

    window.localStorage.setItem("paper-agent.onboarding.v1.status", JSON.stringify({ version: 1, state: "unknown" }));
    expect(readOnboardingStatus()).toBeNull();

    writeOnboardingStatus({ version: 1, state: "completed", mode: "brief", completedAt: "2026-07-07T00:00:00Z" });
    expect(readOnboardingStatus()).toEqual({
      version: 1,
      state: "completed",
      mode: "brief",
      completedAt: "2026-07-07T00:00:00Z",
      skippedAt: undefined
    });
  });

  it("round-trips and clears pending reader onboarding", () => {
    window.localStorage.setItem("paper-agent.onboarding.v1.readerPending", JSON.stringify({ mode: "bad", stepId: "x" }));
    expect(readOnboardingReaderPending()).toBeNull();

    writeOnboardingReaderPending({ mode: "detailed", stepId: "detailed-reader-toolbar", createdAt: "2026-07-07T00:00:00Z" });
    expect(readOnboardingReaderPending()).toEqual({ mode: "detailed", stepId: "detailed-reader-toolbar", createdAt: "2026-07-07T00:00:00Z" });

    writeOnboardingReaderPending(null);
    expect(readOnboardingReaderPending()).toBeNull();
  });

  it("returns mode-specific onboarding steps and safe fallback indices", () => {
    expect(onboardingStepsForMode(null)).toEqual([]);
    expect(onboardingStepsForMode("brief")[0]?.id).toBe("brief-sidebar");
    expect(onboardingStepsForMode("detailed")[0]?.id).toBe("detailed-workspace");
    expect(onboardingStepIndexForId("brief", "brief-settings")).toBeGreaterThan(0);
    expect(onboardingStepsForMode("brief")[onboardingStepIndexForId("brief", "missing")]?.requiresPaper).toBe(true);
  });

  it("filters knowledge-only onboarding steps and rewrites shared copy in reading mode", () => {
    const detailed = onboardingStepsForMode("detailed", false);
    const ids = detailed.map((step) => step.id);

    expect(ids).toContain("detailed-agent");
    expect(ids).not.toContain("detailed-settings-embedding");
    expect(onboardingStepsForMode("detailed", true).map((step) => step.id)).toContain("detailed-settings-embedding");
    expect(onboardingStepsForMode("brief", false).find((step) => step.id === "brief-settings")?.body).not.toContain("Embedding");
  });
});

describe("discovery and export helpers", () => {
  it("builds stable candidate keys and selects candidates by key", () => {
    const first = candidate({ source: "arxiv", arxiv_id: "2401.00001", title: "A" });
    const second = candidate({ source: "crossref", doi: "10.1000/demo", title: "B" });

    expect(discoveryCandidateKey(first)).toBe("arxiv:2401.00001");
    expect(selectedDiscoveryCandidates([first, second], [discoveryCandidateKey(second)])).toEqual([second]);
  });

  it("filters candidates and sorts by year, citations, or submitted date", () => {
    const candidates = [
      candidate({ title: "old", year: "2020", citationCount: 5, isOpenAccess: true, pdfUrl: "old.pdf", submittedAt: "2020-01-01" }),
      candidate({ title: "new", year: "2024", citationCount: 3, isOpenAccess: true, pdfUrl: "new.pdf", submittedAt: "2024-01-01" }),
      candidate({ title: "cited", year: "2023", citationCount: 99, isOpenAccess: false, pdfUrl: "cited.pdf", submittedAt: "2023-01-01" }),
      candidate({ title: "no-pdf", year: "2025", citationCount: 1, isOpenAccess: true, existingPaperId: 10, submittedAt: "2025-01-01" })
    ];

    expect(filterAndSortDiscoveryCandidates(candidates, { sort: "year-desc", onlyOpenAccess: true, onlyWithPdf: true, hideExisting: true }).map((item) => item.title)).toEqual([
      "new",
      "old"
    ]);
    expect(filterAndSortDiscoveryCandidates(candidates, { sort: "citations-desc", onlyOpenAccess: false, onlyWithPdf: false, hideExisting: false })[0]?.title).toBe("cited");
    expect(filterAndSortDiscoveryCandidates(candidates, { sort: "submitted-desc", onlyOpenAccess: false, onlyWithPdf: false, hideExisting: false })[0]?.title).toBe("no-pdf");
  });

  it("sanitizes export names", () => {
    expect(safeExportName("A / B: C? D")).toBe("A---B--C--D");
    expect(safeExportName("")).toBe("paper");
    expect(safeExportName("x".repeat(100))).toHaveLength(80);
  });
});
