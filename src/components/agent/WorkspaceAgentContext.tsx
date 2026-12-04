import type { AgentScopeType } from "../../types";

export type LiveReaderContext = {
  paperId: number;
  paperTitle: string;
  fileId?: number | null;
  pageNumber?: number | null;
  selectedText?: string;
  activeReportKind?: "pre_read" | "reading_report";
};

export type LiveLibraryContext = {
  collectionFilter?: string;
  tagFilter?: string;
  query?: string;
};

export type ActiveWorkspaceScope = {
  scopeType: AgentScopeType;
  scopeId?: number | null;
  scopeLabel: string;
};

export type AgentAskRequest = {
  id: number;
  prompt?: string;
  selectedText?: string;
  paperId?: number;
  paperTitle?: string;
  fileId?: number | null;
  pageNumber?: number | null;
  skillId?: string | null;
};

export type AgentReportSyncEvent = {
  id: number;
  paperId: number;
  kind: "pre_read" | "reading_report";
  mode: "append" | "replace";
  content: string;
};
